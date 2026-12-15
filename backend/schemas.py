"""
AIris Data Contracts (Pydantic v2 Models).

Defines the strict interfaces shared across:
- Module 1: CameraService (FramePacket, CameraStatus)
- Module 2: ActiveGuidanceService (GuidanceOutput, Direction3D)
- Module 3A: SceneDescriptionService (SceneOutput)
- Module 3B: VoiceController (VoiceCommandEvent)
- Module 4: FastAPI <-> React WebSocket payloads
"""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional, Tuple
from pydantic import BaseModel, ConfigDict, Field


CameraSource = Literal["esp32_s3", "webcam"]
CameraFacing = Literal["away", "user"]
SystemMode = Literal["IDLE", "ACTIVE_GUIDANCE", "SCENE_DESCRIPTION"]
LanguageCode = Literal["vi", "en"]
VoiceIntent = Literal[
    "START_ACTIVE_GUIDANCE",
    "SWITCH_SCENE",
    "STOP",
    "TOGGLE_CAM",
    "CONFIRM_YES",
    "CONFIRM_NO",
]
AudioPriority = Literal[0, 1, 2]  # P0: Hazard (barge-in), P1: Confirm/Touch, P2: Guidance/Scene


# ---------------------------------------------------------------------------
# Module 1: Camera Frame Contract
# ---------------------------------------------------------------------------
class FramePacket(BaseModel):
    """
    Standard packet stored in LatestFrameBuffer (size=1, Drop-Oldest).
    `image_ref` holds the raw OpenCV BGR numpy.ndarray in memory to avoid copies.
    """

    model_config = ConfigDict(arbitrary_types_allowed=True)

    frame_id: int
    timestamp_ms: int
    source: CameraSource
    camera_facing: CameraFacing
    resolution: Tuple[int, int]  # (width, height)
    image_ref: Any = Field(exclude=True)

    def to_metadata_dict(self) -> Dict[str, Any]:
        return {
            "frame_id": self.frame_id,
            "timestamp_ms": self.timestamp_ms,
            "source": self.source,
            "camera_facing": self.camera_facing,
            "resolution": list(self.resolution),
        }


class CameraStatus(BaseModel):
    """Health and telemetry status emitted by CameraService."""

    source: CameraSource
    camera_facing: CameraFacing
    connected: bool
    fps: float
    resolution: Tuple[int, int]
    degraded_qvga: bool = False
    frames_received: int = 0
    frames_dropped: int = 0
    watchdog_tripped: bool = False
    esp32_ip: str = ""
    last_error: Optional[str] = None


# ---------------------------------------------------------------------------
# Module 2: Active Guidance Contract
# ---------------------------------------------------------------------------
class Direction3D(BaseModel):
    x: Literal["left", "right", "center"] = "center"
    y: Literal["up", "down", "center"] = "center"
    z: Literal["forward", "backward", "hold"] = "hold"


class GuidanceOutput(BaseModel):
    """Output contract from ActiveGuidanceService per processed frame."""

    timestamp_ms: int
    target: str
    object_detected: bool
    hand_detected: bool
    bbox_object: Optional[List[float]] = None  # [x1, y1, x2, y2] in pixel coordinates
    bbox_hand: Optional[List[float]] = None    # [x1, y1, x2, y2] in pixel coordinates
    direction_3d: Direction3D = Field(default_factory=Direction3D)
    distance_norm: float = Field(default=1.0, ge=0.0, le=1.0)
    touched: bool = False
    spoken_text: str = ""
    priority: AudioPriority = 2
    # Optional extra overlay telemetry for Frontend VideoCanvas
    hand_landmarks: Optional[List[List[float]]] = None  # [[x_px, y_px], ...] (21 points)
    ema_enabled: bool = True


# ---------------------------------------------------------------------------
# Module 3A: Scene Description Contract
# ---------------------------------------------------------------------------
class SceneOutput(BaseModel):
    """Output contract from SceneDescriptionService."""

    timestamp_ms: int
    raw_caption: str
    has_hazard: bool
    summary_text: str
    used_fallback: bool
    latency_ms: float
    priority: AudioPriority  # 0 if has_hazard else 2
    detected_objects: List[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Module 3B: Voice Command Contract
# ---------------------------------------------------------------------------
class VoiceCommandEvent(BaseModel):
    """Output contract from VoiceController after Whisper STT + Intent Parser."""

    timestamp_ms: int
    transcript: str
    intent: VoiceIntent
    entity: Optional[str] = None
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


# ---------------------------------------------------------------------------
# REST / WebSocket Control Payloads (Module 4)
# ---------------------------------------------------------------------------
class CameraSwitchRequest(BaseModel):
    source: CameraSource
    esp32_ip: Optional[str] = None
    camera_facing: Optional[CameraFacing] = None


class ModeSwitchRequest(BaseModel):
    mode: SystemMode
    target: Optional[str] = None


class LiveTuningUpdate(BaseModel):
    ema_alpha: Optional[float] = Field(default=None, ge=0.05, le=1.0)
    deadzone_ratio: Optional[float] = Field(default=None, ge=0.01, le=0.30)
    depth_ratio_threshold: Optional[float] = Field(default=None, ge=0.05, le=0.80)
    touch_iou_threshold: Optional[float] = Field(default=None, ge=0.05, le=0.60)
    touch_center_dist_threshold: Optional[float] = Field(default=None, ge=0.02, le=0.25)
    touch_consecutive_frames: Optional[int] = Field(default=None, ge=1, le=10)
    yolo_conf_threshold: Optional[float] = Field(default=None, ge=0.10, le=0.90)
    scene_interval_sec: Optional[float] = Field(default=None, ge=2.0, le=15.0)
    language: Optional[LanguageCode] = None
    vad_aggressiveness: Optional[int] = Field(default=None, ge=0, le=3)
    vad_silence_ms: Optional[int] = Field(default=None, ge=300, le=2500)
    beep_enabled: Optional[bool] = None
