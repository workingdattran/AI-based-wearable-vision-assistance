"""
=====================================================================
FILE: backend/schemas.py
OWNER: SHARED CORE (Single Source of Truth - Đồng bộ với frontend/src/types/contracts.ts)
DESCRIPTION:
    Định nghĩa toàn bộ Pydantic Data Contracts giữa 4 thành viên:
    - FramePacket (TV1)
    - GuidanceOutput (TV2)
    - SceneOutput (TV3)
    - VoiceCommandEvent (TV3)
    - SystemStateSnapshot & API Request/Response Models (TV4 & Core)
=====================================================================
"""

from __future__ import annotations

import time
from enum import Enum
from typing import List, Optional, Tuple, Literal
from pydantic import BaseModel, Field


class SystemMode(str, Enum):
    IDLE = "IDLE"
    ACTIVE_GUIDANCE = "ACTIVE_GUIDANCE"
    SCENE_DESCRIPTION = "SCENE_DESCRIPTION"


class CameraSource(str, Enum):
    ESP32 = "esp32"
    WEBCAM = "webcam"
    MOCK = "mock"


class CameraFacing(str, Enum):
    AWAY = "away"  # ESP32-S3 gắn trên kính nhìn ra môi trường
    USER = "user"  # Webcam laptop nhìn vào người dùng (cần đảo trục X)


class AudioPriority(int, Enum):
    P0_EMERGENCY = 0   # Cảnh báo nguy hiểm / mất kết nối khẩn cấp
    P1_GUIDANCE = 1    # Dẫn đường tay 3 chiều thời gian thực
    P2_SCENE_INFO = 2  # Mô tả bối cảnh / phản hồi chung


class FramePacket(BaseModel):
    """Metadata của 1 khung hình (ảnh numpy gốc giữ trong LatestFrameBuffer)."""
    frame_id: int = 0
    timestamp: float = Field(default_factory=time.time)
    width: int = 640
    height: int = 480
    source: CameraSource = CameraSource.MOCK
    camera_facing: CameraFacing = CameraFacing.AWAY
    fps: float = 0.0
    is_stale: bool = False


class GuidanceOutput(BaseModel):
    """Output chuẩn của ActiveGuidanceService (Thành viên 2)."""
    timestamp: float = Field(default_factory=time.time)
    target_label: str = "bottle"
    target_detected: bool = False
    hand_detected: bool = False
    # [x1, y1, x2, y2] theo tọa độ pixel ảnh gốc
    target_bbox: Optional[Tuple[float, float, float, float]] = None
    hand_bbox: Optional[Tuple[float, float, float, float]] = None
    # Danh sách 21 điểm khớp tay chuẩn hóa [0..1, 0..1]
    hand_landmarks: List[Tuple[float, float]] = Field(default_factory=list)
    # Sai lệch chuẩn hóa [-1.0 .. +1.0] sau khi đã xử lý away/user & EMA
    dx: float = 0.0
    dy: float = 0.0
    # Tỉ lệ diện tích bbox tay / vật (Depth Heuristic)
    depth_ratio: float = 0.0
    direction_hint: str = "SEARCHING"
    instruction_text: str = "Đang tìm kiếm vật thể mục tiêu..."
    is_grasped: bool = False
    ema_applied: bool = True
    latency_ms: float = 0.0


class SceneOutput(BaseModel):
    """Output chuẩn của SceneDescriptionService (Thành viên 3)."""
    timestamp: float = Field(default_factory=time.time)
    raw_caption: str = ""
    summary_text: str = ""
    safety_alert: Optional[str] = None
    used_offline_fallback: bool = False
    latency_ms: float = 0.0


class VoiceCommandEvent(BaseModel):
    """Sự kiện lời nói của User hoặc phản hồi AI hiển thị trên LiveTranscript."""
    timestamp: float = Field(default_factory=time.time)
    speaker: Literal["user", "ai", "system"] = "user"
    transcript: str
    intent: str = "UNKNOWN"
    target_object: Optional[str] = None
    confidence: float = 1.0
    language: str = "vi"


class AudioQueueItem(BaseModel):
    """Gói âm thanh đưa vào AudioDispatcher (P0/P1/P2)."""
    priority: AudioPriority = AudioPriority.P1_GUIDANCE
    text: Optional[str] = None
    beep_direction: Optional[Literal["LEFT", "RIGHT", "CENTER", "GRASPED", "ALERT"]] = None
    timestamp: float = Field(default_factory=time.time)


class TuningUpdateRequest(BaseModel):
    ema_alpha: Optional[float] = Field(default=None, ge=0.05, le=1.0)
    ema_enabled: Optional[bool] = None
    deadzone_x: Optional[float] = Field(default=None, ge=0.0, le=0.4)
    deadzone_y: Optional[float] = Field(default=None, ge=0.0, le=0.4)
    depth_thresh: Optional[float] = Field(default=None, ge=0.2, le=2.0)
    confidence_thresh: Optional[float] = Field(default=None, ge=0.1, le=0.95)


class ModeChangeRequest(BaseModel):
    mode: SystemMode
    target_object: Optional[str] = None


class CameraSwitchRequest(BaseModel):
    source: CameraSource
    stream_url: Optional[str] = None
    webcam_index: Optional[int] = None


class VoiceTextRequest(BaseModel):
    text: str
    language: str = "vi"


class SystemStateSnapshot(BaseModel):
    """Trạng thái tổng hợp gửi qua WebSocket mỗi nhịp về Frontend."""
    mode: SystemMode = SystemMode.IDLE
    target_object: str = "bottle"
    camera_source: CameraSource = CameraSource.MOCK
    camera_facing: CameraFacing = CameraFacing.AWAY
    camera_connected: bool = True
    fps: float = 0.0
    voice_listening: bool = False
    mock_mode: bool = True
