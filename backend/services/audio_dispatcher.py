"""
=====================================================================
FILE: backend/services/audio_dispatcher.py
OWNER: Thành viên 3 (Scene Description, Voice & Audio Pipeline)

ARCHITECTURE CONSTRAINT:
    - Phát toàn bộ TTS và Audio Cues qua loa/tai nghe kết nối với PC
      (KHÔNG phát âm thanh trên ESP32).

INPUT CONTRACT:
    - AudioQueueItem với mức ưu tiên:
      P0_EMERGENCY (0) > P1_GUIDANCE (1) > P2_SCENE_INFO (2)

OUTPUT CONTRACT:
    - Hàng đợi ưu tiên PriorityQueue chống chồng chéo giọng nói
    - Phát TTS độ trễ thấp (edge-tts / pyttsx3) + tiếng bíp định hướng
    - Gọi callback on_spoken(VoiceCommandEvent) để hiển thị AI reply lên LiveTranscript
=====================================================================
"""

from __future__ import annotations

import itertools
import queue
import threading
import time
from typing import Callable, Optional

from schemas import AudioPriority, AudioQueueItem, VoiceCommandEvent


class AudioDispatcher:
    """Bộ điều phối âm thanh Priority Queue (P0/P1/P2) + TTS + Beep Cues."""

    def __init__(self, on_spoken: Optional[Callable[[VoiceCommandEvent], None]] = None) -> None:
        self._on_spoken = on_spoken
        self._queue: queue.PriorityQueue = queue.PriorityQueue()
        self._counter = itertools.count()
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._last_guidance_ts: float = 0.0
        self._guidance_cooldown_s: float = 1.8

    # =====================================================================
    # [START - THÀNH VIÊN 3 CODE TẠI ĐÂY]
    # Hướng dẫn:
    #   1. Tích hợp pyttsx3 (offline, độ trễ thấp) và/hoặc edge-tts (giọng Việt tự nhiên)
    #      trong _speak_text().
    #   2. Khi có gói P0_EMERGENCY đi vào hàng đợi, ngắt ngay câu đang đọc ở mức P1/P2.
    #   3. Bổ sung _play_beep(beep_direction) phát tiếng bíp stereo (trái/phải/giữa)
    #      bằng sounddevice/winsound để hỗ trợ dẫn đường trực quan hơn.
    # =====================================================================

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._worker_loop, name="AudioDispatcher", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        self._queue.put((AudioPriority.P0_EMERGENCY.value, next(self._counter), None))
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def enqueue(
        self,
        priority: AudioPriority,
        text: Optional[str] = None,
        beep_direction: Optional[str] = None,
    ) -> None:
        now = time.time()
        # Chống spam giọng nói dẫn đường liên tục mỗi frame
        if priority == AudioPriority.P1_GUIDANCE:
            if now - self._last_guidance_ts < self._guidance_cooldown_s:
                return
            self._last_guidance_ts = now

        item = AudioQueueItem(
            priority=priority,
            text=text,
            beep_direction=beep_direction,  # type: ignore[arg-type]
            timestamp=now,
        )
        self._queue.put((priority.value, next(self._counter), item))

    def _play_beep(self, direction: str) -> None:
        # Baseline không chặn luồng; TV3 gắn âm thanh stereo thực tại đây
        _ = direction

    def _speak_text(self, text: str) -> None:
        # Baseline log & đẩy sang LiveTranscript; TV3 gắn pyttsx3 / edge-tts tại đây
        if self._on_spoken:
            self._on_spoken(
                VoiceCommandEvent(
                    speaker="ai",
                    transcript=text,
                    intent="AI_RESPONSE",
                    confidence=1.0,
                    language="vi",
                )
            )

    def _worker_loop(self) -> None:
        while self._running:
            try:
                _, _, item = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue

            if item is None:
                break

            if item.beep_direction:
                self._play_beep(item.beep_direction)
            if item.text:
                self._speak_text(item.text)

    # [END - THÀNH VIÊN 3 CODE TẠI ĐÂY]
