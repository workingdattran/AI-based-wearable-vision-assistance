"""
Thread-safe LatestFrameBuffer (Capacity = 1, Drop-Oldest).

Eliminates FIFO queue lag drift by always overwriting any unconsumed frame
with the newest incoming FramePacket from CameraService.
"""

from __future__ import annotations

import threading
import time
from typing import Dict, Optional

from backend.schemas import FramePacket


class LatestFrameBuffer:
    """
    Single-slot thread-safe buffer with Drop-Oldest semantics.

    Producers call `put(packet)` without ever blocking.
    Consumers call `get_latest()` for immediate non-blocking reads, or
    `wait_for_new(last_frame_id, timeout)` to sleep until a newer frame arrives.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._latest: Optional[FramePacket] = None
        self._consumed: bool = True
        self._frames_received: int = 0
        self._frames_dropped: int = 0
        self._last_put_monotonic: float = 0.0

    def put(self, packet: FramePacket) -> None:
        """Overwrite the single slot with the newest frame (Drop-Oldest)."""
        with self._cond:
            if self._latest is not None and not self._consumed:
                self._frames_dropped += 1
            self._latest = packet
            self._consumed = False
            self._frames_received += 1
            self._last_put_monotonic = time.monotonic()
            self._cond.notify_all()

    def get_latest(self, mark_consumed: bool = True) -> Optional[FramePacket]:
        """Return the latest FramePacket immediately without blocking."""
        with self._lock:
            if self._latest is None:
                return None
            if mark_consumed:
                self._consumed = True
            return self._latest

    def wait_for_new(
        self, last_frame_id: int, timeout: float = 0.5
    ) -> Optional[FramePacket]:
        """
        Block until a frame with `frame_id > last_frame_id` is available
        or `timeout` seconds elapse.
        """
        deadline = time.monotonic() + timeout
        with self._cond:
            while self._latest is None or self._latest.frame_id <= last_frame_id:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                self._cond.wait(timeout=remaining)
            self._consumed = True
            return self._latest

    def clear(self) -> None:
        """Reset stored frame (e.g., on camera hot-swap)."""
        with self._cond:
            self._latest = None
            self._consumed = True

    def age_seconds(self) -> float:
        """Seconds elapsed since the last frame was inserted."""
        with self._lock:
            if self._last_put_monotonic == 0.0:
                return float("inf")
            return time.monotonic() - self._last_put_monotonic

    def get_stats(self) -> Dict[str, int]:
        with self._lock:
            return {
                "frames_received": self._frames_received,
                "frames_dropped": self._frames_dropped,
                "latest_frame_id": self._latest.frame_id if self._latest else 0,
            }
