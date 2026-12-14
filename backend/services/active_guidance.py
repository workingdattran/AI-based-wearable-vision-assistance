"""
=====================================================================
FILE: backend/services/active_guidance.py
OWNER: Thành viên 2 (Active Guidance: YOLO + MediaPipe + EMA + Depth)

INPUT CONTRACT:
    - frame: np.ndarray (BGR image từ LatestFrameBuffer)
    - target_label: str (ví dụ: "bottle", "cup", "phone")
    - camera_facing: CameraFacing ("away" cho ESP32-S3 | "user" cho Webcam)

OUTPUT CONTRACT:
    - GuidanceOutput (Pydantic model trong backend/schemas.py):
      target_bbox, hand_bbox, hand_landmarks (21 điểm), dx, dy,
      depth_ratio, direction_hint, instruction_text, is_grasped, latency_ms.
=====================================================================
"""

from __future__ import annotations

import math
import time
from typing import List, Optional, Tuple

import numpy as np

from config import live_tuning, settings
from schemas import CameraFacing, GuidanceOutput


class ActiveGuidanceService:
    """Dẫn đường 3 chiều (trái/phải, trên/dưới, gần/xa) cho đến khi chạm vật thể."""

    def __init__(self) -> None:
        self._ema_dx: Optional[float] = None
        self._ema_dy: Optional[float] = None
        self._ema_depth: Optional[float] = None
        self._yolo_model = None
        self._mp_hands = None

        # =====================================================================
        # [START - THÀNH VIÊN 2 CODE TẠI ĐÂY]
        # Hướng dẫn:
        #   1. Khi AIRIS_MOCK_MODE=false: load YOLO26s/YOLOv8s (ultralytics) và
        #      MediaPipe Hands (max_num_hands=1, model_complexity=0).
        #   2. Tính tâm vật thể (obj_cx, obj_cy) và tâm bàn tay (hand_cx, hand_cy).
        #   3. Xử lý đảo chiều trục X theo camera_facing:
        #      - camera_facing == "away" (ESP32): dx = (obj_cx - hand_cx) / width
        #      - camera_facing == "user" (Webcam): đảo dấu dx nếu ảnh chưa flip
        #   4. Áp dụng EMA Smoothing (dùng live_tuning.ema_alpha & ema_enabled)
        #      và Depth Heuristic (tỉ lệ diện tích bbox tay / vật thể).
        #   5. Kiểm tra điều kiện chạm vật (is_grasped) bằng IoU / khoảng cách tâm
        #      + depth_ratio >= live_tuning.depth_thresh.
        # =====================================================================
        if not settings.MOCK_MODE:
            self._try_load_models()

    def _try_load_models(self) -> None:
        """Tải model thực khi chạy ngoài Mock Mode (an toàn nếu chưa cài weight)."""
        try:
            from ultralytics import YOLO  # type: ignore
            self._yolo_model = YOLO("yolov8s.pt")
        except Exception:
            self._yolo_model = None

        try:
            import mediapipe as mp  # type: ignore
            self._mp_hands = mp.solutions.hands.Hands(
                static_image_mode=False,
                max_num_hands=1,
                min_detection_confidence=0.5,
                min_tracking_confidence=0.5,
            )
        except Exception:
            self._mp_hands = None

    def reset_ema(self) -> None:
        self._ema_dx = None
        self._ema_dy = None
        self._ema_depth = None

    def _apply_ema(self, raw_dx: float, raw_dy: float, raw_depth: float) -> Tuple[float, float, float]:
        if not live_tuning.ema_enabled:
            return raw_dx, raw_dy, raw_depth

        alpha = live_tuning.ema_alpha
        if self._ema_dx is None:
            self._ema_dx, self._ema_dy, self._ema_depth = raw_dx, raw_dy, raw_depth
        else:
            self._ema_dx = alpha * raw_dx + (1.0 - alpha) * self._ema_dx
            self._ema_dy = alpha * raw_dy + (1.0 - alpha) * self._ema_dy
            self._ema_depth = alpha * raw_depth + (1.0 - alpha) * self._ema_depth
        return self._ema_dx, self._ema_dy, self._ema_depth

    def _build_instruction(
        self,
        dx: float,
        dy: float,
        depth_ratio: float,
        target_label: str,
    ) -> Tuple[str, str, bool]:
        """Chuyển (dx, dy, depth_ratio) thành chỉ dẫn 3 chiều tự nhiên."""
        dz_x = live_tuning.deadzone_x
        dz_y = live_tuning.deadzone_y

        in_x = abs(dx) <= dz_x
        in_y = abs(dy) <= dz_y
        if in_x and in_y and depth_ratio >= live_tuning.depth_thresh:
            return "GRASPED", f"Đã chạm tới {target_label}, bạn có thể cầm lấy!", True

        parts: List[str] = []
        hints: List[str] = []

        if dx > dz_x:
            parts.append("sang phải")
            hints.append("RIGHT")
        elif dx < -dz_x:
            parts.append("sang trái")
            hints.append("LEFT")

        if dy > dz_y:
            parts.append("xuống dưới")
            hints.append("DOWN")
        elif dy < -dz_y:
            parts.append("lên trên")
            hints.append("UP")

        if depth_ratio < live_tuning.depth_thresh:
            parts.append("đưa tay tới trước")
            hints.append("FORWARD")

        direction_hint = "_".join(hints) if hints else "HOLD"
        instruction = (
            f"Di chuyển tay {', '.join(parts)}"
            if parts
            else f"Giữ nguyên vị trí, {target_label} ngay trước tay"
        )
        return direction_hint, instruction, False

    def process_frame(
        self,
        frame: np.ndarray,
        target_label: str = "bottle",
        camera_facing: CameraFacing = CameraFacing.AWAY,
    ) -> GuidanceOutput:
        t0 = time.perf_counter()
        h, w = frame.shape[:2]

        # --- BASELINE / MOCK PIPELINE (chạy ngay lập tức không cần GPU/weight) ---
        if settings.MOCK_MODE or self._yolo_model is None:
            t = time.time()
            # Khớp với vị trí chai nước & bàn tay giả lập trong CameraService
            target_bbox = (380.0, 170.0, 455.0, 330.0)
            hand_cx = 190.0 + 130.0 * (0.5 + 0.5 * math.sin(t * 0.9))
            hand_cy = 260.0 + 25.0 * math.cos(t * 1.1)
            hand_bbox = (hand_cx - 38.0, hand_cy - 38.0, hand_cx + 38.0, hand_cy + 38.0)

            obj_cx = (target_bbox[0] + target_bbox[2]) / 2.0
            obj_cy = (target_bbox[1] + target_bbox[3]) / 2.0

            raw_dx = (obj_cx - hand_cx) / max(w, 1)
            raw_dy = (obj_cy - hand_cy) / max(h, 1)

            # Đảo trục X nếu camera nhìn về phía user (Webcam laptop)
            if camera_facing == CameraFacing.USER and not live_tuning.flip_x_webcam:
                raw_dx = -raw_dx

            # Depth Heuristic: tỉ lệ diện tích bbox tay / bbox vật thể
            hand_area = max(1.0, (hand_bbox[2] - hand_bbox[0]) * (hand_bbox[3] - hand_bbox[1]))
            obj_area = max(1.0, (target_bbox[2] - target_bbox[0]) * (target_bbox[3] - target_bbox[1]))
            raw_depth = min(1.2, (hand_area / obj_area) * (1.0 + 0.45 * (1.0 - min(1.0, abs(raw_dx) * 2.5))))

            dx, dy, depth_ratio = self._apply_ema(raw_dx, raw_dy, raw_depth)
            hint, instruction, is_grasped = self._build_instruction(dx, dy, depth_ratio, target_label)

            # 5 điểm skeleton giả lập (cổ tay + 4 đầu ngón) để Frontend vẽ overlay
            cx_n, cy_n = hand_cx / w, hand_cy / h
            landmarks = [
                (cx_n, cy_n + 0.06),
                (cx_n - 0.04, cy_n - 0.02),
                (cx_n - 0.015, cy_n - 0.06),
                (cx_n + 0.015, cy_n - 0.06),
                (cx_n + 0.045, cy_n - 0.03),
            ]

            latency_ms = (time.perf_counter() - t0) * 1000.0
            return GuidanceOutput(
                target_label=target_label,
                target_detected=True,
                hand_detected=True,
                target_bbox=target_bbox,
                hand_bbox=hand_bbox,
                hand_landmarks=landmarks,
                dx=round(dx, 4),
                dy=round(dy, 4),
                depth_ratio=round(depth_ratio, 3),
                direction_hint=hint,
                instruction_text=instruction,
                is_grasped=is_grasped,
                ema_applied=live_tuning.ema_enabled,
                latency_ms=round(latency_ms, 2),
            )

        # --- PLACEHOLDER CHO INFERENCE THỰC (TV2 thay thế/mở rộng tại đây) ---
        latency_ms = (time.perf_counter() - t0) * 1000.0
        return GuidanceOutput(
            target_label=target_label,
            target_detected=False,
            hand_detected=False,
            direction_hint="SEARCHING",
            instruction_text=f"Đang tìm {target_label}...",
            ema_applied=live_tuning.ema_enabled,
            latency_ms=round(latency_ms, 2),
        )

    # [END - THÀNH VIÊN 2 CODE TẠI ĐÂY]
