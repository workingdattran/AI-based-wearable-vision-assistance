"""
=====================================================================
FILE: backend/config.py
OWNER: SHARED CORE (Chỉ sửa khi cả nhóm thống nhất & mở PR vào main)
DESCRIPTION:
    Tham số hệ thống và cấu hình Live-Tuning dùng chung cho 4 module.
=====================================================================
"""

from __future__ import annotations

import os
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Dict, Any

try:
    from dotenv import load_dotenv

    _ROOT_ENV = Path(__file__).resolve().parent.parent / ".env"
    if _ROOT_ENV.exists():
        load_dotenv(_ROOT_ENV)
except Exception:
    pass


@dataclass
class LiveTuningConfig:
    """Tham số có thể chỉnh live từ Frontend (LiveTuningPanel - TV4)."""
    ema_alpha: float = 0.35          # Hệ số làm mượt EMA (0.05 -> 1.0)
    ema_enabled: bool = True         # Bật/tắt EMA để benchmark (ablate.py)
    deadzone_x: float = 0.08         # Vùng chết ngang chuẩn hóa (0.0 -> 0.3)
    deadzone_y: float = 0.08         # Vùng chết dọc chuẩn hóa (0.0 -> 0.3)
    depth_thresh: float = 0.85       # Ngưỡng tỉ lệ diện tích bbox tay/vật báo đã chạm
    confidence_thresh: float = 0.45  # Ngưỡng confidence tối thiểu của YOLO
    watchdog_timeout_s: float = 2.5  # Watchdog mất tín hiệu camera (TV1)
    groq_timeout_s: float = 3.0      # Timeout gọi Groq LLM trước khi Offline Fallback (TV3)
    flip_x_webcam: bool = True       # Lật ảnh gương khi dùng Webcam laptop (facing="user")

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class AppSettings:
    """Cấu hình tĩnh đọc từ biến môi trường (.env)."""
    HOST: str = os.getenv("BACKEND_HOST", "0.0.0.0")
    PORT: int = int(os.getenv("BACKEND_PORT", "8000"))

    GROQ_API_KEY: str = os.getenv("GROQ_API_KEY", "")
    GROQ_MODEL: str = os.getenv("GROQ_MODEL", "llama-3.1-8b-instant")

    ESP32_STREAM_URL: str = os.getenv("ESP32_STREAM_URL", "http://192.168.4.1:81/stream")
    ESP32_CONTROL_URL: str = os.getenv("ESP32_CONTROL_URL", "http://192.168.4.1/control")

    DEFAULT_CAMERA_SOURCE: str = os.getenv("DEFAULT_CAMERA_SOURCE", "mock")
    WEBCAM_INDEX: int = int(os.getenv("WEBCAM_INDEX", "0"))

    MOCK_MODE: bool = os.getenv("AIRIS_MOCK_MODE", "true").lower() in ("1", "true", "yes")

    # Giới hạn FPS gửi qua WebSocket để tiết kiệm băng thông UI
    WS_TARGET_FPS: int = 15
    JPEG_QUALITY: int = 75


settings = AppSettings()
live_tuning = LiveTuningConfig()
