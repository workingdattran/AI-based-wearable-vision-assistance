"""
AIris Core State Machine.

Coordinates:
  - System modes: IDLE | ACTIVE_GUIDANCE | SCENE_DESCRIPTION
  - LatestFrameBuffer (Drop-Oldest, size=1)
  - Separate ThreadPoolExecutor for heavy ML inference (YOLO, MediaPipe, BLIP)
    so the FastAPI asyncio event loop stays responsive for WebSockets & REST.
  - VoiceCommandEvent routing, Watchdog alerts, and WebSocket event broadcasts.
"""

from __future__ import annotations

import asyncio
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Coroutine, Dict, Optional

from backend.config import AirisSettings, settings as global_settings
from backend.core.frame_buffer import LatestFrameBuffer
from backend.schemas import (
    CameraFacing,
    CameraSource,
    CameraStatus,
    GuidanceOutput,
    SceneOutput,
    SystemMode,
    VoiceCommandEvent,
)
from backend.services.active_guidance import (
    ActiveGuidanceService,
    display_name_for_target,
    resolve_target_to_coco,
)
from backend.services.audio_dispatcher import AudioDispatcher
from backend.services.camera_service import CameraService
from backend.services.scene_description import SceneDescriptionService
from backend.services.voice_controller import VoiceController, parse_voice_intent

logger = logging.getLogger("airis.state")

BroadcastFn = Callable[[Dict[str, Any]], Coroutine[Any, Any, None]]


class AirisStateMachine:
    """Central orchestrator connecting Camera, Vision, Scene, Voice, Audio & UI."""

    def __init__(
        self,
        config: AirisSettings = global_settings,
        broadcast_fn: Optional[BroadcastFn] = None,
    ) -> None:
        self.config = config
        self._broadcast_fn = broadcast_fn
        self._loop: Optional[asyncio.AbstractEventLoop] = None

        self.mode: SystemMode = "IDLE"
        self.target: str = "bottle"
        self.handsfree_enabled: bool = True
        self.voice_available: bool = False

        self.frame_buffer = LatestFrameBuffer()
        self.executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="AirisML")

        # Services
        self.audio = AudioDispatcher(
            config=self.config,
            on_spoken=self._on_audio_spoken,
        )
        self.camera = CameraService(
            frame_buffer=self.frame_buffer,
            config=self.config,
            on_watchdog_alert=self._on_camera_watchdog,
            on_status_change=self._on_camera_status,
        )
        self.guidance = ActiveGuidanceService(config=self.config, use_ema=True)
        # Share YOLO object detector with SceneDescriptionService to avoid loading YOLO twice
        self.scene = SceneDescriptionService(
            config=self.config,
            object_detector=self.guidance.detect_all_objects,
            lazy_load_blip=True,
        )
        self.voice = VoiceController(
            config=self.config,
            on_command=self._on_voice_command_threadsafe,
            on_transcript=self._on_raw_transcript_threadsafe,
            is_tts_speaking=self.audio.is_speaking,
            on_stt_done=self._on_stt_done_threadsafe,
            lazy_load_whisper=True,
        )

        # Runtime state
        self._running = False
        self._task: Optional[asyncio.Task[None]] = None
        self._scene_trigger_event = asyncio.Event()
        self._last_scene_run_mono: float = 0.0
        self._last_guidance_frame_id: int = 0
        self._touch_announced_at: float = 0.0
        self._last_guidance_output: Optional[GuidanceOutput] = None
        self._last_scene_output: Optional[SceneOutput] = None

    # ------------------------------------------------------------------
    # Lifecycle (Called by FastAPI lifespan)
    # ------------------------------------------------------------------
    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._running = True

        self.audio.start()
        self.camera.start()

        try:
            self.voice.start()
            self.voice_available = True
        except Exception as exc:
            self.voice_available = False
            logger.warning(
                "PC Microphone / VoiceController unavailable (%s). "
                "System continues with Dashboard & simulated voice commands.",
                exc,
            )

        self._task = asyncio.create_task(self._main_loop(), name="AirisStateMachineLoop")
        logger.info("AirisStateMachine started (mode=%s, yolo=%s)", self.mode, self.guidance.active_model_name)

    async def stop(self) -> None:
        self._running = False
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self.voice.stop()
        self.camera.stop()
        self.audio.stop()
        self.guidance.close()
        self.executor.shutdown(wait=False, cancel_futures=True)
        logger.info("AirisStateMachine stopped.")

    # ------------------------------------------------------------------
    # Public Control Actions (REST / WS / Voice)
    # ------------------------------------------------------------------
    async def set_mode(self, mode: SystemMode, target: Optional[str] = None, announce: bool = True) -> Dict[str, Any]:
        lang = self.config.get_tuning_snapshot().language
        self.mode = mode

        if mode == "ACTIVE_GUIDANCE":
            if target:
                self.target = resolve_target_to_coco(target)
            self.guidance.reset_state(self.target)
            self._touch_announced_at = 0.0
            disp = display_name_for_target(self.target, lang)
            if announce:
                self.audio.play_confirm_cue()
                msg = (
                    f"Bắt đầu dẫn đường tìm {disp}."
                    if lang == "vi"
                    else f"Starting active guidance for {disp}."
                )
                self.audio.speak(msg, priority=1)

        elif mode == "SCENE_DESCRIPTION":
            self._last_scene_run_mono = 0.0
            self._scene_trigger_event.set()
            if announce:
                self.audio.play_confirm_cue()
                msg = (
                    "Chuyển sang chế độ mô tả khung cảnh."
                    if lang == "vi"
                    else "Switched to scene description mode."
                )
                self.audio.speak(msg, priority=1)

        else:  # IDLE
            self._last_guidance_output = None
            if announce:
                self.audio.play_confirm_cue()
                msg = "Đã tạm dừng hệ thống." if lang == "vi" else "System paused."
                self.audio.speak(msg, priority=1)

        state = self.get_state_snapshot()
        await self._emit({"type": "state", "data": state})
        return state

    async def trigger_scene_now(self) -> None:
        """Force an immediate Scene Description cycle."""
        if self.mode != "SCENE_DESCRIPTION":
            await self.set_mode("SCENE_DESCRIPTION", announce=False)
        else:
            self._scene_trigger_event.set()

    async def switch_camera(
        self,
        source: CameraSource,
        esp32_ip: Optional[str] = None,
        camera_facing: Optional[CameraFacing] = None,
        announce: bool = True,
    ) -> CameraStatus:
        status = self.camera.switch_source(
            source=source, esp32_ip=esp32_ip, camera_facing=camera_facing
        )
        if announce:
            lang = self.config.get_tuning_snapshot().language
            self.audio.play_confirm_cue()
            if source == "esp32_s3":
                msg = "Đã chuyển sang camera kính ESP32." if lang == "vi" else "Switched to ESP32 glasses camera."
            else:
                msg = "Đã chuyển sang webcam máy tính." if lang == "vi" else "Switched to laptop webcam."
            self.audio.speak(msg, priority=1)
        await self._emit({"type": "camera_status", "data": status.model_dump()})
        return status

    async def toggle_camera(self) -> CameraStatus:
        next_src: CameraSource = "webcam" if self.camera.get_status().source == "esp32_s3" else "esp32_s3"
        return await self.switch_camera(next_src)

    async def update_tuning(self, updates: Dict[str, Any]) -> Dict[str, Any]:
        self.config.update_tuning(updates)
        pub = self.config.to_public_dict()
        await self._emit({"type": "tuning", "data": pub["tuning"]})
        return pub["tuning"]

    def set_handsfree(self, enabled: bool) -> None:
        self.handsfree_enabled = enabled
        self.voice.set_handsfree_enabled(enabled)

    def start_ptt(self) -> None:
        """Immediately silence guidance speech & beeps while user holds Push-to-Talk."""
        self.audio.set_ptt_muted(True)
        self.voice.start_ptt()

    def stop_ptt(self) -> None:
        """Stop Push-to-Talk capture; unmute immediately if clip was too short."""
        queued = self.voice.stop_ptt()
        if not queued:
            self.audio.set_ptt_muted(False)

    def _on_stt_done_threadsafe(self) -> None:
        self.audio.set_ptt_muted(False)

    async def handle_voice_command(self, cmd: VoiceCommandEvent) -> None:
        """Route a recognized VoiceCommandEvent into the state machine."""
        await self._emit(
            {
                "type": "transcript",
                "data": {
                    "role": "user",
                    "timestamp_ms": cmd.timestamp_ms,
                    "text": cmd.transcript,
                    "intent": cmd.intent,
                    "entity": cmd.entity,
                    "confidence": cmd.confidence,
                },
            }
        )

        lang = self.config.get_tuning_snapshot().language
        if cmd.intent == "START_ACTIVE_GUIDANCE":
            await self.set_mode("ACTIVE_GUIDANCE", target=cmd.entity or self.target, announce=True)
        elif cmd.intent == "SWITCH_SCENE":
            await self.set_mode("SCENE_DESCRIPTION", announce=True)
        elif cmd.intent == "STOP":
            await self.set_mode("IDLE", announce=True)
        elif cmd.intent == "TOGGLE_CAM":
            await self.toggle_camera()
        elif cmd.intent == "CONFIRM_YES":
            self.audio.play_confirm_cue()
            self.audio.speak("Đã xác nhận." if lang == "vi" else "Confirmed.", priority=1)
        elif cmd.intent == "CONFIRM_NO":
            self.audio.play_confirm_cue()
            await self.set_mode("IDLE", announce=False)
            self.audio.speak("Đã hủy lệnh." if lang == "vi" else "Cancelled.", priority=1)

    async def simulate_voice_text(self, text: str) -> Optional[VoiceCommandEvent]:
        """Parse a text command through the exact same Intent Parser as Whisper STT."""
        cmd = parse_voice_intent(text)
        if cmd is not None:
            await self.handle_voice_command(cmd)
        else:
            await self._emit(
                {
                    "type": "transcript",
                    "data": {
                        "role": "user",
                        "timestamp_ms": int(time.time() * 1000),
                        "text": text,
                        "intent": None,
                        "entity": None,
                        "confidence": 0.0,
                    },
                }
            )
        return cmd

    def get_state_snapshot(self) -> Dict[str, Any]:
        return {
            "mode": self.mode,
            "target": self.target,
            "active_yolo_model": self.guidance.active_model_name,
            "handsfree_enabled": self.handsfree_enabled,
            "voice_available": self.voice_available,
            "camera": self.camera.get_status().model_dump(),
            "tuning": self.config.to_public_dict()["tuning"],
            "groq_configured": bool(self.config.groq_api_key),
        }

    # ------------------------------------------------------------------
    # Main Async Inference Orchestration Loop
    # ------------------------------------------------------------------
    async def _main_loop(self) -> None:
        last_status_push = 0.0
        assert self._loop is not None

        while self._running:
            now = time.monotonic()

            # Push periodic camera telemetry (every 1.0s)
            if now - last_status_push >= 1.0:
                last_status_push = now
                await self._emit(
                    {"type": "camera_status", "data": self.camera.get_status().model_dump()}
                )

            if self.mode == "ACTIVE_GUIDANCE":
                packet = self.frame_buffer.get_latest(mark_consumed=True)
                if packet is None or packet.frame_id == self._last_guidance_frame_id:
                    await asyncio.sleep(0.015)
                    continue
                self._last_guidance_frame_id = packet.frame_id

                # Offload YOLO + MediaPipe to ThreadPoolExecutor (never blocks event loop)
                out: GuidanceOutput = await self._loop.run_in_executor(
                    self.executor,
                    self.guidance.process_frame,
                    packet,
                    self.target,
                    True,
                    None,
                )
                self._last_guidance_output = out

                # Proximity audio beep cues (non-blocking)
                if out.object_detected and out.hand_detected and not out.touched:
                    self.audio.play_proximity_beep(out.distance_norm)

                # Speech output
                if out.touched:
                    if now - self._touch_announced_at >= 3.0:
                        self._touch_announced_at = now
                        self.audio.play_touch_chime()
                        self.audio.speak(out.spoken_text, priority=1)
                elif out.spoken_text:
                    self.audio.speak(out.spoken_text, priority=out.priority)

                await self._emit({"type": "guidance", "data": out.model_dump()})
                await asyncio.sleep(0.005)

            elif self.mode == "SCENE_DESCRIPTION":
                interval = self.config.get_tuning_snapshot().scene_interval_sec
                triggered = self._scene_trigger_event.is_set()
                due = (now - self._last_scene_run_mono) >= interval

                if not triggered and not due:
                    await asyncio.sleep(0.1)
                    continue

                self._scene_trigger_event.clear()
                packet = self.frame_buffer.get_latest(mark_consumed=True)
                if packet is None:
                    await asyncio.sleep(0.2)
                    continue

                self._last_scene_run_mono = time.monotonic()
                frame_copy = packet.image_ref.copy()

                scene_out: SceneOutput = await self._loop.run_in_executor(
                    self.executor,
                    self.scene.describe_frame,
                    frame_copy,
                )
                self._last_scene_output = scene_out
                self.audio.speak(
                    scene_out.summary_text,
                    priority=scene_out.priority,
                    force=True,
                )
                await self._emit({"type": "scene", "data": scene_out.model_dump()})

            else:  # IDLE
                await asyncio.sleep(0.15)

    # ------------------------------------------------------------------
    # Thread-safe Callbacks from Background Services -> Async Event Loop
    # ------------------------------------------------------------------
    def _schedule_emit(self, payload: Dict[str, Any]) -> None:
        if self._loop is not None and not self._loop.is_closed():
            asyncio.run_coroutine_threadsafe(self._emit(payload), self._loop)

    async def _emit(self, payload: Dict[str, Any]) -> None:
        if self._broadcast_fn is not None:
            try:
                await self._broadcast_fn(payload)
            except Exception as exc:
                logger.debug("WebSocket broadcast error: %s", exc)

    def _on_audio_spoken(self, text: str, priority: int) -> None:
        self._schedule_emit(
            {
                "type": "transcript",
                "data": {
                    "role": "assistant",
                    "timestamp_ms": int(time.time() * 1000),
                    "text": text,
                    "priority": priority,
                },
            }
        )

    def _on_camera_watchdog(self, msg: str) -> None:
        lang = self.config.get_tuning_snapshot().language
        alert = (
            "Mất tín hiệu camera ESP32, đang kết nối lại."
            if lang == "vi"
            else "Lost ESP32 camera signal. Reconnecting."
        )
        self.audio.speak(alert, priority=0)
        self._schedule_emit(
            {
                "type": "alert",
                "data": {"timestamp_ms": int(time.time() * 1000), "message": msg},
            }
        )

    def _on_camera_status(self, status: CameraStatus) -> None:
        self._schedule_emit({"type": "camera_status", "data": status.model_dump()})

    def _on_raw_transcript_threadsafe(self, transcript: str) -> None:
        # Unmatched transcripts still appear in the UI LiveTranscript
        if parse_voice_intent(transcript) is None:
            self._schedule_emit(
                {
                    "type": "transcript",
                    "data": {
                        "role": "user",
                        "timestamp_ms": int(time.time() * 1000),
                        "text": transcript,
                        "intent": None,
                        "entity": None,
                    },
                }
            )

    def _on_voice_command_threadsafe(self, cmd: VoiceCommandEvent) -> None:
        if self._loop is not None and not self._loop.is_closed():
            asyncio.run_coroutine_threadsafe(self.handle_voice_command(cmd), self._loop)
