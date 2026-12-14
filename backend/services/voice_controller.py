"""
=====================================================================
FILE: backend/services/voice_controller.py
OWNER: Thành viên 3 (Scene Description, Voice & Audio Pipeline)

ARCHITECTURE CONSTRAINT:
    - Thu âm HOÀN TOÀN bằng Microphone trên PC (KHÔNG có micro trên ESP32).

INPUT CONTRACT:
    - Luồng audio từ Mic PC (VAD + faster-whisper STT offline)
    - Hoặc text từ Push-to-Talk / UI endpoint (/api/voice/command)

OUTPUT CONTRACT:
    - VoiceCommandEvent (Pydantic model trong backend/schemas.py)
      với intent chuẩn: FIND_OBJECT | DESCRIBE_SCENE | STOP | UNKNOWN
=====================================================================
"""

from __future__ import annotations

import re
from typing import Callable, Dict, Optional

from schemas import VoiceCommandEvent


# Bảng ánh xạ từ khóa Việt/Anh sang nhãn COCO của YOLO
OBJECT_ALIASES: Dict[str, str] = {
    "chai nước": "bottle",
    "chai": "bottle",
    "bottle": "bottle",
    "cốc": "cup",
    "ly": "cup",
    "cup": "cup",
    "điện thoại": "cell phone",
    "phone": "cell phone",
    "kính": "glasses",
    "chìa khóa": "keys",
    "ba lô": "backpack",
    "túi": "handbag",
    "ghế": "chair",
    "laptop": "laptop",
}


class VoiceController:
    """Điều khiển giọng nói rảnh tay: PC Mic + VAD + Whisper STT offline + Intent Parser."""

    def __init__(self, on_command: Optional[Callable[[VoiceCommandEvent], None]] = None) -> None:
        self._on_command = on_command
        self._listening: bool = False
        self._whisper_model = None

    # =====================================================================
    # [START - THÀNH VIÊN 3 CODE TẠI ĐÂY]
    # Hướng dẫn:
    #   1. Tích hợp sounddevice + VAD (WebRTC VAD hoặc energy threshold)
    #      thu âm liên tục từ Microphone trên PC trong thread nền.
    #   2. Chạy faster-whisper offline (tiny/base) để chuyển audio -> text.
    #   3. Đưa text qua parse_intent() để tạo VoiceCommandEvent và gọi
    #      self._on_command(event) nhằm kích hoạt StateMachine + LiveTranscript.
    # =====================================================================

    def start_listening(self) -> None:
        """Bật lắng nghe Mic PC (Mock mode đánh dấu trạng thái sẵn sàng)."""
        self._listening = True

    def stop_listening(self) -> None:
        self._listening = False

    @property
    def is_listening(self) -> bool:
        return self._listening

    def parse_intent(self, transcript: str, language: str = "vi") -> VoiceCommandEvent:
        """Phân tích câu lệnh Việt/Anh sang Intent chuẩn cho StateMachine."""
        text = transcript.strip()
        lower = text.lower()

        # 1. Lệnh dừng / về IDLE
        if any(kw in lower for kw in ("dừng", "thôi", "tắt", "stop", "cancel", "idle")):
            return VoiceCommandEvent(
                speaker="user",
                transcript=text,
                intent="STOP",
                confidence=0.95,
                language=language,
            )

        # 2. Lệnh mô tả bối cảnh (Scene Description Mode)
        if any(
            kw in lower
            for kw in ("mô tả", "trước mặt", "xung quanh", "có gì", "describe", "scene", "what do you see")
        ):
            return VoiceCommandEvent(
                speaker="user",
                transcript=text,
                intent="DESCRIBE_SCENE",
                confidence=0.93,
                language=language,
            )

        # 3. Lệnh tìm vật thể (Active Guidance Mode)
        if any(kw in lower for kw in ("tìm", "lấy", "dẫn đường", "ở đâu", "find", "guide", "locate")):
            target = self._extract_target_object(lower)
            return VoiceCommandEvent(
                speaker="user",
                transcript=text,
                intent="FIND_OBJECT",
                target_object=target,
                confidence=0.92,
                language=language,
            )

        return VoiceCommandEvent(
            speaker="user",
            transcript=text,
            intent="UNKNOWN",
            confidence=0.5,
            language=language,
        )

    def _extract_target_object(self, lower_text: str) -> str:
        for alias, coco_label in OBJECT_ALIASES.items():
            if alias in lower_text:
                return coco_label
        # Nếu không khớp từ điển, lấy từ cuối cùng làm fallback
        tokens = re.findall(r"[a-zA-ZÀ-ỹ]+", lower_text)
        return tokens[-1] if tokens else "bottle"

    def handle_text_command(self, text: str, language: str = "vi") -> VoiceCommandEvent:
        """Nhận text từ Push-to-Talk hoặc ô nhập lệnh trên Dashboard."""
        event = self.parse_intent(text, language=language)
        if self._on_command:
            self._on_command(event)
        return event

    # [END - THÀNH VIÊN 3 CODE TẠI ĐÂY]
