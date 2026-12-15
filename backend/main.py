"""
AIris FastAPI Server Entrypoint (REST + WebSocket + Low-Latency MJPEG Feed).

Run from `airis-esp32/`:
  uvicorn backend.main:app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import Any, Dict, Set

import cv2
import numpy as np
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from backend.config import settings
from backend.core.state_machine import AirisStateMachine
from backend.schemas import (
    CameraSwitchRequest,
    LiveTuningUpdate,
    ModeSwitchRequest,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("airis.api")


class _ConnectionManager:
    """Manages active WebSocket clients for the PC Dashboard."""

    def __init__(self) -> None:
        self._clients: Set[WebSocket] = set()

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self._clients.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self._clients.discard(ws)

    async def broadcast(self, payload: Dict[str, Any]) -> None:
        if not self._clients:
            return
        dead: Set[WebSocket] = set()
        for ws in list(self._clients):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.add(ws)
        for ws in dead:
            self._clients.discard(ws)


ws_manager = _ConnectionManager()
state_machine = AirisStateMachine(config=settings, broadcast_fn=ws_manager.broadcast)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await state_machine.start()
    try:
        yield
    finally:
        await state_machine.stop()


app = FastAPI(
    title="AIris Wearable Vision Assistance API",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class _SimulateVoiceRequest(BaseModel):
    text: str


# =============================================================================
# Video Stream (MJPEG for React VideoCanvas)
# =============================================================================
def _placeholder_jpeg(message: str = "Waiting for camera stream...") -> bytes:
    img = np.full((480, 640, 3), 24, dtype=np.uint8)
    cv2.putText(
        img,
        message,
        (110, 245),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.75,
        (148, 163, 184),
        2,
        cv2.LINE_AA,
    )
    ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 75])
    return buf.tobytes() if ok else b""


async def _mjpeg_generator():
    last_id = 0
    placeholder = _placeholder_jpeg()
    while True:
        packet = state_machine.frame_buffer.get_latest(mark_consumed=False)
        if packet is None:
            jpg = placeholder
            await asyncio.sleep(0.15)
        elif packet.frame_id == last_id:
            await asyncio.sleep(0.025)
            continue
        else:
            last_id = packet.frame_id
            ok, buf = cv2.imencode(
                ".jpg", packet.image_ref, [int(cv2.IMWRITE_JPEG_QUALITY), 80]
            )
            if not ok:
                continue
            jpg = buf.tobytes()

        yield (
            b"--frame\r\n"
            b"Content-Type: image/jpeg\r\n\r\n" + jpg + b"\r\n"
        )
        await asyncio.sleep(0.01)


@app.get("/video_feed")
async def video_feed():
    """Live MJPEG stream fed directly from LatestFrameBuffer (zero FIFO lag)."""
    return StreamingResponse(
        _mjpeg_generator(),
        media_type="multipart/x-mixed-replace; boundary=frame",
    )


# =============================================================================
# REST Endpoints
# =============================================================================
@app.get("/api/health")
async def health():
    return {"ok": True, "mode": state_machine.mode, "camera": state_machine.camera.get_status().model_dump()}


@app.get("/api/state")
async def get_state():
    return state_machine.get_state_snapshot()


@app.post("/api/mode")
async def switch_mode(req: ModeSwitchRequest):
    return await state_machine.set_mode(req.mode, target=req.target)


@app.post("/api/scene/now")
async def trigger_scene_now():
    await state_machine.trigger_scene_now()
    return {"ok": True}


@app.post("/api/camera/switch")
async def switch_camera(req: CameraSwitchRequest):
    status = await state_machine.switch_camera(
        source=req.source,
        esp32_ip=req.esp32_ip,
        camera_facing=req.camera_facing,
    )
    return status.model_dump()


@app.post("/api/camera/toggle")
async def toggle_camera():
    status = await state_machine.toggle_camera()
    return status.model_dump()


@app.post("/api/camera/esp32/resolution/{mode}")
async def set_esp32_resolution(mode: str):
    if mode.lower() not in ("qvga", "vga"):
        raise HTTPException(status_code=400, detail="Mode must be 'qvga' or 'vga'")
    ok = state_machine.camera.set_esp32_resolution(mode.lower())
    return {"ok": ok, "mode": mode.lower()}


@app.get("/api/tuning")
async def get_tuning():
    return settings.to_public_dict()["tuning"]


@app.patch("/api/tuning")
async def patch_tuning(req: LiveTuningUpdate):
    updates = req.model_dump(exclude_none=True)
    return await state_machine.update_tuning(updates)


@app.post("/api/voice/ptt/start")
async def ptt_start():
    state_machine.start_ptt()
    return {"ok": True, "ptt": True}


@app.post("/api/voice/ptt/stop")
async def ptt_stop():
    state_machine.stop_ptt()
    return {"ok": True, "ptt": False}


@app.post("/api/voice/handsfree/{enabled}")
async def set_handsfree(enabled: bool):
    state_machine.set_handsfree(enabled)
    await ws_manager.broadcast({"type": "state", "data": state_machine.get_state_snapshot()})
    return {"ok": True, "handsfree_enabled": enabled}


@app.post("/api/voice/simulate")
async def simulate_voice(req: _SimulateVoiceRequest):
    cmd = await state_machine.simulate_voice_text(req.text)
    return {"ok": True, "command": cmd.model_dump() if cmd else None}


# =============================================================================
# WebSocket Telemetry & Bidirectional Control
# =============================================================================
@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws_manager.connect(ws)
    try:
        # Send initial full snapshot on connect
        await ws.send_json({"type": "state", "data": state_machine.get_state_snapshot()})

        while True:
            msg = await ws.receive_json()
            action = msg.get("action")
            data = msg.get("data") or {}

            if action == "set_mode":
                await state_machine.set_mode(data.get("mode", "IDLE"), target=data.get("target"))
            elif action == "trigger_scene":
                await state_machine.trigger_scene_now()
            elif action == "switch_camera":
                await state_machine.switch_camera(
                    source=data.get("source", "webcam"),
                    esp32_ip=data.get("esp32_ip"),
                    camera_facing=data.get("camera_facing"),
                )
            elif action == "toggle_camera":
                await state_machine.toggle_camera()
            elif action == "update_tuning":
                await state_machine.update_tuning(data)
            elif action == "ptt_start":
                state_machine.start_ptt()
            elif action == "ptt_stop":
                state_machine.stop_ptt()
            elif action == "set_handsfree":
                state_machine.set_handsfree(bool(data.get("enabled", True)))
                await ws_manager.broadcast({"type": "state", "data": state_machine.get_state_snapshot()})
            elif action == "simulate_voice":
                await state_machine.simulate_voice_text(str(data.get("text", "")))
    except WebSocketDisconnect:
        ws_manager.disconnect(ws)
    except Exception as exc:
        logger.debug("WebSocket closed with error: %s", exc)
        ws_manager.disconnect(ws)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("backend.main:app", host=settings.host, port=settings.port, reload=False)
