"""
AIris Centralized Configuration & Live-Tuning Store.

Holds all hardware, vision, scene-description, voice, and audio settings.
Supports thread-safe live updates from the frontend LiveTuningPanel without
restarting the FastAPI server.
"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass, field, asdict
from typing import Dict, Any, Literal

from dotenv import load_dotenv

load_dotenv()

CameraSource = Literal["esp32_s3", "webcam"]
CameraFacing = Literal["away", "user"]
LanguageCode = Literal["vi", "en"]


@dataclass
class LiveTuningConfig:
    """Parameters adjustable in real time via the PC Dashboard sliders."""

    # Active Guidance (Module 2)
    ema_alpha: float = 0.30              # EMA smoothing factor (0.05 .. 1.0)
    deadzone_ratio: float = 0.08         # 8% of frame width/height hysteresis deadzone
    depth_ratio_threshold: float = 0.25  # Relative area diff threshold for Z-axis cue
    touch_iou_threshold: float = 0.15    # IoU threshold for touch detection
    touch_center_dist_threshold: float = 0.08  # Normalized center distance for touch
    touch_consecutive_frames: int = 3    # Consecutive frames required to confirm touch
    yolo_conf_threshold: float = 0.35    # Minimum YOLO detection confidence

    # Scene Description (Module 3A)
    scene_interval_sec: float = 4.0      # Periodic scene analysis interval (3..5s)
    language: LanguageCode = "vi"        # "vi" or "en"

    # Voice & Audio (Module 3B / 3C)
    vad_aggressiveness: int = 2          # WebRTC VAD level: 0 (least) .. 3 (most)
    vad_silence_ms: int = 750            # Silence duration to finalize utterance
    beep_enabled: bool = True            # Enable proximity audio beep cues


@dataclass
class AirisSettings:
    """Master configuration for the AIris backend."""

    # --- Server ---
    host: str = field(default_factory=lambda: os.getenv("AIRIS_HOST", "0.0.0.0"))
    port: int = field(default_factory=lambda: int(os.getenv("AIRIS_PORT", "8000")))

    # --- Camera & ESP32-S3 CAM (Module 1) ---
    camera_source: CameraSource = field(
        default_factory=lambda: os.getenv("AIRIS_CAMERA_SOURCE", "webcam")  # type: ignore[arg-type]
    )
    esp32_ip: str = field(default_factory=lambda: os.getenv("AIRIS_ESP32_IP", "192.168.1.100"))
    esp32_stream_port: int = field(
        default_factory=lambda: int(os.getenv("AIRIS_ESP32_STREAM_PORT", "81"))
    )
    esp32_control_port: int = field(
        default_factory=lambda: int(os.getenv("AIRIS_ESP32_CONTROL_PORT", "80"))
    )
    webcam_index: int = field(default_factory=lambda: int(os.getenv("AIRIS_WEBCAM_INDEX", "0")))
    webcam_width: int = 640
    webcam_height: int = 480
    webcam_fps: int = 30

    # Watchdog & Auto-Degrade thresholds
    watchdog_timeout_sec: float = 2.5
    reconnect_backoff_sec: float = 1.5
    auto_degrade_fps_threshold: float = 10.0
    auto_degrade_duration_sec: float = 3.0
    esp32_control_timeout_sec: float = 2.0

    # --- Active Guidance Models (Module 2) ---
    yolo_model_primary: str = field(
        default_factory=lambda: os.getenv("AIRIS_YOLO_PRIMARY", "yolo26s.pt")
    )
    yolo_model_fallback: str = field(
        default_factory=lambda: os.getenv("AIRIS_YOLO_FALLBACK", "yolov8s.pt")
    )

    # --- Scene Description Models (Module 3A) ---
    blip_model_name: str = field(
        default_factory=lambda: os.getenv(
            "AIRIS_BLIP_MODEL", "Salesforce/blip-image-captioning-base"
        )
    )
    groq_api_key: str = field(default_factory=lambda: os.getenv("GROQ_API_KEY", ""))
    groq_model: str = field(
        default_factory=lambda: os.getenv("AIRIS_GROQ_MODEL", "llama-3.1-8b-instant")
    )
    groq_timeout_sec: float = 3.0

    # --- Voice & Audio (Module 3B & 3C) ---
    whisper_model_size: str = field(
        default_factory=lambda: os.getenv("AIRIS_WHISPER_MODEL", "base")
    )
    whisper_device: str = field(
        default_factory=lambda: os.getenv("AIRIS_WHISPER_DEVICE", "auto")
    )
    whisper_compute_type: str = field(
        default_factory=lambda: os.getenv("AIRIS_WHISPER_COMPUTE", "int8")
    )
    audio_sample_rate: int = 16000
    audio_frame_ms: int = 30  # Valid WebRTC VAD frame lengths: 10, 20, or 30 ms
    tts_voice_vi: str = "vi-VN-HoaiMyNeural"
    tts_voice_en: str = "en-US-JennyNeural"
    guidance_speech_min_gap_sec: float = 2.2    # Min gap between any two P2 guidance cues
    guidance_speech_cooldown_sec: float = 4.5   # Cooldown before repeating identical P2 text

    # --- Live-Tuning Parameters ---
    tuning: LiveTuningConfig = field(default_factory=LiveTuningConfig)

    # Internal lock for thread-safe live updates
    _lock: threading.RLock = field(default_factory=threading.RLock, init=False, repr=False)

    @property
    def esp32_stream_url(self) -> str:
        return f"http://{self.esp32_ip}:{self.esp32_stream_port}/stream"

    @property
    def esp32_control_url(self) -> str:
        return f"http://{self.esp32_ip}:{self.esp32_control_port}/control"

    @property
    def esp32_status_url(self) -> str:
        return f"http://{self.esp32_ip}:{self.esp32_control_port}/status"

    def default_facing_for(self, source: CameraSource) -> CameraFacing:
        """ESP32-S3 on glasses faces away from user; laptop webcam faces user."""
        return "away" if source == "esp32_s3" else "user"

    def update_tuning(self, updates: Dict[str, Any]) -> LiveTuningConfig:
        """Thread-safely clamp and apply live-tuning updates."""
        with self._lock:
            if "ema_alpha" in updates and updates["ema_alpha"] is not None:
                self.tuning.ema_alpha = max(0.05, min(1.0, float(updates["ema_alpha"])))
            if "deadzone_ratio" in updates and updates["deadzone_ratio"] is not None:
                self.tuning.deadzone_ratio = max(0.01, min(0.30, float(updates["deadzone_ratio"])))
            if "depth_ratio_threshold" in updates and updates["depth_ratio_threshold"] is not None:
                self.tuning.depth_ratio_threshold = max(
                    0.05, min(0.80, float(updates["depth_ratio_threshold"]))
                )
            if "touch_iou_threshold" in updates and updates["touch_iou_threshold"] is not None:
                self.tuning.touch_iou_threshold = max(
                    0.05, min(0.60, float(updates["touch_iou_threshold"]))
                )
            if "touch_center_dist_threshold" in updates and updates["touch_center_dist_threshold"] is not None:
                self.tuning.touch_center_dist_threshold = max(
                    0.02, min(0.25, float(updates["touch_center_dist_threshold"]))
                )
            if "touch_consecutive_frames" in updates and updates["touch_consecutive_frames"] is not None:
                self.tuning.touch_consecutive_frames = max(
                    1, min(10, int(updates["touch_consecutive_frames"]))
                )
            if "yolo_conf_threshold" in updates and updates["yolo_conf_threshold"] is not None:
                self.tuning.yolo_conf_threshold = max(
                    0.10, min(0.90, float(updates["yolo_conf_threshold"]))
                )
            if "scene_interval_sec" in updates and updates["scene_interval_sec"] is not None:
                self.tuning.scene_interval_sec = max(
                    2.0, min(15.0, float(updates["scene_interval_sec"]))
                )
            if "language" in updates and updates["language"] in ("vi", "en"):
                self.tuning.language = updates["language"]
            if "vad_aggressiveness" in updates and updates["vad_aggressiveness"] is not None:
                self.tuning.vad_aggressiveness = max(0, min(3, int(updates["vad_aggressiveness"])))
            if "vad_silence_ms" in updates and updates["vad_silence_ms"] is not None:
                self.tuning.vad_silence_ms = max(300, min(2500, int(updates["vad_silence_ms"])))
            if "beep_enabled" in updates and updates["beep_enabled"] is not None:
                self.tuning.beep_enabled = bool(updates["beep_enabled"])
            return self.get_tuning_snapshot()

    def get_tuning_snapshot(self) -> LiveTuningConfig:
        """Return a shallow copy of current live-tuning parameters."""
        with self._lock:
            return LiveTuningConfig(**asdict(self.tuning))

    def to_public_dict(self) -> Dict[str, Any]:
        """Serialize non-sensitive configuration for API/UI inspection."""
        with self._lock:
            return {
                "camera_source": self.camera_source,
                "esp32_ip": self.esp32_ip,
                "esp32_stream_url": self.esp32_stream_url,
                "webcam_index": self.webcam_index,
                "watchdog_timeout_sec": self.watchdog_timeout_sec,
                "auto_degrade_fps_threshold": self.auto_degrade_fps_threshold,
                "groq_configured": bool(self.groq_api_key),
                "tuning": asdict(self.tuning),
            }


# Global singleton instance imported across services
settings = AirisSettings()
