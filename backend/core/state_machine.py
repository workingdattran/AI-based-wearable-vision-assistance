"""
=====================================================================
FILE: backend/core/state_machine.py
OWNER: Thành viên 4 (State Machine, Benchmarking & Frontend Integration)

INPUT CONTRACT:
    - ModeChangeRequest / VoiceCommandEvent (intent, target_object)
    - GuidanceOutput (TV2) & SceneOutput (TV3)

OUTPUT CONTRACT:
    - Điều phối chuyển trạng thái hợp lệ giữa:
      IDLE <-> ACTIVE_GUIDANCE <-> SCENE_DESCRIPTION
    - Trả về SystemStateSnapshot đồng bộ lên WebSocket UI.
=====================================================================
"""

from __future__ import annotations

import threading
import time
from typing import Optional

from config import settings
from schemas import (
    CameraFacing,
    CameraSource,
    SystemMode,
    SystemStateSnapshot,
    VoiceCommandEvent,
)


class SystemStateMachine:
    """Finite State Machine điều phối 3 chế độ cốt lõi của AIris."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._mode: SystemMode = SystemMode.IDLE
        self._target_object: str = "bottle"
        self._camera_source: CameraSource = CameraSource(settings.DEFAULT_CAMERA_SOURCE)
        self._camera_facing: CameraFacing = (
            CameraFacing.USER if self._camera_source == CameraSource.WEBCAM else CameraFacing.AWAY
        )
        self._camera_connected: bool = True
        self._fps: float = 0.0
        self._voice_listening: bool = False
        self._last_transition_ts: float = time.time()

    # =====================================================================
    # [START - THÀNH VIÊN 4 CODE TẠI ĐÂY]
    # Hướng dẫn:
    #   1. Bổ sung kiểm tra transition guard (ví dụ: auto-return IDLE sau khi
    #      người dùng chạm vật thể is_grasped=True liên tục 1.5s).
    #   2. Mở rộng ánh xạ VoiceCommandEvent.intent sang chuyển trạng thái
    #      tương ứng (FIND_OBJECT, DESCRIBE_SCENE, STOP, SWITCH_CAMERA).
    # =====================================================================

    def set_mode(self, mode: SystemMode, target_object: Optional[str] = None) -> SystemStateSnapshot:
        with self._lock:
            self._mode = mode
            if target_object:
                self._target_object = target_object.strip().lower()
            self._last_transition_ts = time.time()
            return self._build_snapshot_locked()

    def apply_voice_event(self, event: VoiceCommandEvent) -> SystemStateSnapshot:
        """Chuyển trạng thái hệ thống dựa trên Intent từ VoiceController (TV3)."""
        with self._lock:
            intent = event.intent.upper()
            if intent == "FIND_OBJECT":
                self._mode = SystemMode.ACTIVE_GUIDANCE
                if event.target_object:
                    self._target_object = event.target_object.strip().lower()
            elif intent == "DESCRIBE_SCENE":
                self._mode = SystemMode.SCENE_DESCRIPTION
            elif intent == "STOP":
                self._mode = SystemMode.IDLE
            self._last_transition_ts = time.time()
            return self._build_snapshot_locked()

    def update_camera_status(
        self,
        source: CameraSource,
        facing: CameraFacing,
        connected: bool,
        fps: float,
    ) -> None:
        with self._lock:
            self._camera_source = source
            self._camera_facing = facing
            self._camera_connected = connected
            self._fps = round(fps, 1)

    def set_voice_listening(self, listening: bool) -> None:
        with self._lock:
            self._voice_listening = listening

    @property
    def mode(self) -> SystemMode:
        with self._lock:
            return self._mode

    @property
    def target_object(self) -> str:
        with self._lock:
            return self._target_object

    def snapshot(self) -> SystemStateSnapshot:
        with self._lock:
            return self._build_snapshot_locked()

    def _build_snapshot_locked(self) -> SystemStateSnapshot:
        return SystemStateSnapshot(
            mode=self._mode,
            target_object=self._target_object,
            camera_source=self._camera_source,
            camera_facing=self._camera_facing,
            camera_connected=self._camera_connected,
            fps=self._fps,
            voice_listening=self._voice_listening,
            mock_mode=settings.MOCK_MODE,
        )

    # [END - THÀNH VIÊN 4 CODE TẠI ĐÂY]
