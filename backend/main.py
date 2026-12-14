"""
=====================================================================
FILE: backend/main.py
OWNER: SHARED CORE (FastAPI Server, WebSocket Hub & Module Wiring)
DESCRIPTION:
    Nối sẵn 4 module của 4 thành viên:
      - TV1: CameraService -> LatestFrameBuffer
      - TV2: ActiveGuidanceService (YOLO + MediaPipe + EMA + Depth)
      - TV3: SceneDescriptionService + VoiceController + AudioDispatcher
      - TV4: SystemStateMachine + REST/WebSocket cho React Dashboard
=====================================================================
"""

from __future__ import annotations

import asyncio
import base64
import collections
from contextlib import asynccontextmanager
from typing import Deque, Dict, Any, Optional, Set

import cv2
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from config import live_tuning, settings
from core.frame_buffer import LatestFrameBuffer
from core.state_machine import SystemStateMachine
from schemas import (
    AudioPriority,
    CameraSwitchRequest,
    GuidanceOutput,
    ModeChangeRequest,
    SceneOutput,
    SystemMode,
    TuningUpdateRequest,
    VoiceCommandEvent,
    VoiceTextRequest,
)
from services.active_guidance import ActiveGuidanceService
from services.audio_dispatcher import AudioDispatcher
from services.camera_service import CameraService
from services.scene_description import SceneDescriptionService
from services.voice_controller import VoiceController


# --- Khởi tạo các thành phần lõi ---
frame_buffer = LatestFrameBuffer()
state_machine = SystemStateMachine()
camera_service = CameraService(frame_buffer=frame_buffer)
guidance_service = ActiveGuidanceService()
scene_service = SceneDescriptionService()

transcript_history: Deque[VoiceCommandEvent] = collections.deque(maxlen=40)
latest_scene_output: Optional[SceneOutput] = None
active_websockets: Set[WebSocket] = set()


def _record_transcript(event: VoiceCommandEvent) -> None:
    transcript_history.append(event)


def _on_voice_command(event: VoiceCommandEvent) -> None:
    global latest_scene_output
    _record_transcript(event)
    snapshot = state_machine.apply_voice_event(event)

    if event.intent == "FIND_OBJECT":
        guidance_service.reset_ema()
        audio_dispatcher.enqueue(
            AudioPriority.P1_GUIDANCE,
            text=f"Bắt đầu dẫn đường tìm {snapshot.target_object}.",
        )
    elif event.intent == "DESCRIBE_SCENE":
        buffered = frame_buffer.get(copy=True)
        if buffered is not None:
            img, _ = buffered
            latest_scene_output = scene_service.describe(img)
            prio = (
                AudioPriority.P0_EMERGENCY
                if latest_scene_output.safety_alert
                else AudioPriority.P2_SCENE_INFO
            )
            audio_dispatcher.enqueue(prio, text=latest_scene_output.summary_text)
    elif event.intent == "STOP":
        audio_dispatcher.enqueue(AudioPriority.P2_SCENE_INFO, text="Đã dừng chế độ hiện tại.")


audio_dispatcher = AudioDispatcher(on_spoken=_record_transcript)
voice_controller = VoiceController(on_command=_on_voice_command)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    camera_service.start()
    audio_dispatcher.start()
    _record_transcript(
        VoiceCommandEvent(
            speaker="system",
            transcript="AIris Backend sẵn sàng (Thin-Edge ESP32-S3 / Fat-PC).",
            intent="SYSTEM_READY",
        )
    )
    try:
        yield
    finally:
        voice_controller.stop_listening()
        audio_dispatcher.stop()
        camera_service.stop()


app = FastAPI(
    title="AIris Backend API",
    version="0.1.0",
    description="AI-based Wearable Vision Assistance (ESP32-S3 CAM + PC)",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# =====================================================================
# REST API ENDPOINTS
# =====================================================================

@app.get("/api/health")
def get_health() -> Dict[str, Any]:
    state_machine.update_camera_status(
        source=camera_service.source,
        facing=camera_service.camera_facing,
        connected=camera_service.is_connected,
        fps=camera_service.current_fps,
    )
    return {
        "status": "ok",
        "state": state_machine.snapshot().model_dump(),
        "tuning": live_tuning.to_dict(),
        "dropped_frames": frame_buffer.dropped_count,
    }


@app.post("/api/mode")
def set_mode(req: ModeChangeRequest) -> Dict[str, Any]:
    global latest_scene_output
    snapshot = state_machine.set_mode(req.mode, req.target_object)
    if req.mode == SystemMode.ACTIVE_GUIDANCE:
        guidance_service.reset_ema()
        audio_dispatcher.enqueue(
            AudioPriority.P1_GUIDANCE,
            text=f"Chuyển sang dẫn đường tìm {snapshot.target_object}.",
        )
    elif req.mode == SystemMode.SCENE_DESCRIPTION:
        buffered = frame_buffer.get(copy=True)
        if buffered is not None:
            img, _ = buffered
            latest_scene_output = scene_service.describe(img)
            prio = (
                AudioPriority.P0_EMERGENCY
                if latest_scene_output.safety_alert
                else AudioPriority.P2_SCENE_INFO
            )
            audio_dispatcher.enqueue(prio, text=latest_scene_output.summary_text)
    else:
        audio_dispatcher.enqueue(AudioPriority.P2_SCENE_INFO, text="Hệ thống chuyển sang chế độ chờ.")

    return {
        "state": snapshot.model_dump(),
        "scene": latest_scene_output.model_dump() if latest_scene_output else None,
    }


@app.post("/api/camera/switch")
def switch_camera(req: CameraSwitchRequest) -> Dict[str, Any]:
    camera_service.switch_source(
        source=req.source,
        stream_url=req.stream_url,
        webcam_index=req.webcam_index,
    )
    state_machine.update_camera_status(
        source=camera_service.source,
        facing=camera_service.camera_facing,
        connected=camera_service.is_connected,
        fps=camera_service.current_fps,
    )
    _record_transcript(
        VoiceCommandEvent(
            speaker="system",
            transcript=f"Hot-swap camera -> {camera_service.source.value} (facing={camera_service.camera_facing.value})",
            intent="CAMERA_SWITCH",
        )
    )
    return {"state": state_machine.snapshot().model_dump()}


@app.post("/api/scene/describe")
def trigger_scene_description() -> Dict[str, Any]:
    global latest_scene_output
    buffered = frame_buffer.get(copy=True)
    if buffered is None:
        return {"error": "Chưa có khung hình từ camera."}

    img, _ = buffered
    latest_scene_output = scene_service.describe(img)
    prio = (
        AudioPriority.P0_EMERGENCY
        if latest_scene_output.safety_alert
        else AudioPriority.P2_SCENE_INFO
    )
    audio_dispatcher.enqueue(prio, text=latest_scene_output.summary_text)
    return {"scene": latest_scene_output.model_dump()}


@app.post("/api/voice/command")
def post_voice_command(req: VoiceTextRequest) -> Dict[str, Any]:
    event = voice_controller.handle_text_command(req.text, language=req.language)
    return {
        "event": event.model_dump(),
        "state": state_machine.snapshot().model_dump(),
    }


@app.post("/api/voice/toggle")
def toggle_voice_listening() -> Dict[str, Any]:
    if voice_controller.is_listening:
        voice_controller.stop_listening()
    else:
        voice_controller.start_listening()
    state_machine.set_voice_listening(voice_controller.is_listening)
    return {"state": state_machine.snapshot().model_dump()}


@app.get("/api/tuning")
def get_tuning() -> Dict[str, Any]:
    return live_tuning.to_dict()


@app.patch("/api/tuning")
def update_tuning(req: TuningUpdateRequest) -> Dict[str, Any]:
    updates = req.model_dump(exclude_none=True)
    for key, value in updates.items():
        if hasattr(live_tuning, key):
            setattr(live_tuning, key, value)
    return live_tuning.to_dict()


# =====================================================================
# WEBSOCKET REAL-TIME HUB (/ws/stream)
# =====================================================================

@app.websocket("/ws/stream")
async def websocket_stream(ws: WebSocket) -> None:
    await ws.accept()
    active_websockets.add(ws)
    interval = 1.0 / max(1, settings.WS_TARGET_FPS)

    try:
        while True:
            buffered = frame_buffer.get(copy=True)
            frame_b64: Optional[str] = None
            frame_meta: Optional[Dict[str, Any]] = None
            guidance_out: Optional[GuidanceOutput] = None

            if buffered is not None:
                img, packet = buffered
                state_machine.update_camera_status(
                    source=packet.source,
                    facing=packet.camera_facing,
                    connected=not packet.is_stale,
                    fps=packet.fps,
                )

                if state_machine.mode == SystemMode.ACTIVE_GUIDANCE:
                    guidance_out = guidance_service.process_frame(
                        frame=img,
                        target_label=state_machine.target_object,
                        camera_facing=packet.camera_facing,
                    )
                    beep_dir = "GRASPED" if guidance_out.is_grasped else (
                        "LEFT" if "LEFT" in guidance_out.direction_hint else
                        "RIGHT" if "RIGHT" in guidance_out.direction_hint else "CENTER"
                    )
                    audio_dispatcher.enqueue(
                        AudioPriority.P1_GUIDANCE,
                        text=guidance_out.instruction_text,
                        beep_direction=beep_dir,
                    )

                ok, encoded = cv2.imencode(
                    ".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), settings.JPEG_QUALITY]
                )
                if ok:
                    frame_b64 = base64.b64encode(encoded.tobytes()).decode("ascii")
                frame_meta = packet.model_dump()

            payload = {
                "state": state_machine.snapshot().model_dump(),
                "frame_jpeg_b64": frame_b64,
                "frame_meta": frame_meta,
                "guidance": guidance_out.model_dump() if guidance_out else None,
                "scene": latest_scene_output.model_dump() if latest_scene_output else None,
                "transcripts": [e.model_dump() for e in list(transcript_history)[-15:]],
                "tuning": live_tuning.to_dict(),
            }
            await ws.send_json(payload)
            await asyncio.sleep(interval)
    except WebSocketDisconnect:
        pass
    finally:
        active_websockets.discard(ws)
