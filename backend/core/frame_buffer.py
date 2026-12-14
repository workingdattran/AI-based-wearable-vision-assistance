"""
=====================================================================
FILE: backend/core/frame_buffer.py
OWNER: SHARED CORE (Thread-safe Drop-Oldest Buffer, size=1)
DESCRIPTION:
    Giữ duy nhất khung hình mới nhất từ CameraService (TV1) để các
    consumer (ActiveGuidance TV2, SceneDescription TV3, WebSocket UI)
    luôn xử lý ảnh thời gian thực mà không bị dồn hàng đợi (zero lag).
=====================================================================
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Optional, Tuple

import numpy as np

from schemas import FramePacket


@dataclass
class BufferedFrame:
    image: np.ndarray
    packet: FramePacket


class LatestFrameBuffer:
    """Single-slot thread-safe buffer với chiến lược Drop-Oldest (size=1)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._latest: Optional[BufferedFrame] = None
        self._dropped_count: int = 0
        self._has_unread: bool = False

    def put(self, image: np.ndarray, packet: FramePacket) -> None:
        with self._lock:
            if self._has_unread:
                self._dropped_count += 1
            self._latest = BufferedFrame(image=image, packet=packet)
            self._has_unread = True

    def get(self, copy: bool = True) -> Optional[Tuple[np.ndarray, FramePacket]]:
        with self._lock:
            if self._latest is None:
                return None
            self._has_unread = False
            img = self._latest.image.copy() if copy else self._latest.image
            return img, self._latest.packet

    def age_seconds(self) -> float:
        with self._lock:
            if self._latest is None:
                return float("inf")
            return max(0.0, time.time() - self._latest.packet.timestamp)

    @property
    def dropped_count(self) -> int:
        with self._lock:
            return self._dropped_count
