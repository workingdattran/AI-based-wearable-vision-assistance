"""
Module 2: ActiveGuidanceService (3D Object-Reaching Guidance).

Pipeline per frame:
  1. Resolve Vietnamese / English target name -> COCO class label.
  2. Run YOLO26s (with automatic fallback to YOLOv8s) for target detection.
  3. Run MediaPipe Hands for 21-point hand skeleton & hand bounding box.
  4. Apply EMA smoothing (p_hat_t = alpha * p_t + (1 - alpha) * p_hat_{t-1})
     to stabilize bounding boxes and centers.
  5. Compute 3D guidance (X: left/right, Y: up/down, Z: forward/backward)
     with Schmitt-trigger Hysteresis / Deadzone (default 8%) and automatic
     `camera_facing` coordinate normalization (`away` vs `user`).
  6. Detect target touch when IoU > 0.15 or normalized center distance < 0.08
     for 3 consecutive frames -> emit P1 touch confirmation.
"""

from __future__ import annotations

import logging
import math
import os
import time
import unicodedata
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import mediapipe as mp
import numpy as np
from ultralytics import YOLO

from backend.config import AirisSettings, LiveTuningConfig, settings as global_settings
from backend.schemas import (
    CameraFacing,
    Direction3D,
    FramePacket,
    GuidanceOutput,
    LanguageCode,
)

logger = logging.getLogger("airis.guidance")


# =============================================================================
# Vietnamese & English -> COCO 80-Class Mapping
# =============================================================================
VI_EN_TO_COCO: Dict[str, str] = {
    # Drinks & Kitchen
    "chai": "bottle",
    "chai nuoc": "bottle",
    "binh nuoc": "bottle",
    "water bottle": "bottle",
    "bottle": "bottle",
    "coc": "cup",
    "ly": "cup",
    "ly nuoc": "cup",
    "coc nuoc": "cup",
    "tach": "cup",
    "mug": "cup",
    "cup": "cup",
    "ly ruou": "wine glass",
    "wine glass": "wine glass",
    "bat": "bowl",
    "to": "bowl",
    "chen": "bowl",
    "bowl": "bowl",
    "thia": "spoon",
    "muong": "spoon",
    "spoon": "spoon",
    "nia": "fork",
    "dia": "fork",
    "fork": "fork",
    "dao": "knife",
    "knife": "knife",
    # Electronics
    "dien thoai": "cell phone",
    "dt": "cell phone",
    "iphone": "cell phone",
    "smartphone": "cell phone",
    "phone": "cell phone",
    "cell phone": "cell phone",
    "laptop": "laptop",
    "may tinh": "laptop",
    "may tinh xach tay": "laptop",
    "chuot": "mouse",
    "chuot may tinh": "mouse",
    "mouse": "mouse",
    "ban phim": "keyboard",
    "keyboard": "keyboard",
    "dieu khien": "remote",
    "remote": "remote",
    "tivi": "tv",
    "tv": "tv",
    "man hinh": "tv",
    # Personal items & Office
    "sach": "book",
    "cuon sach": "book",
    "quyen sach": "book",
    "vo": "book",
    "book": "book",
    "ba lo": "backpack",
    "balo": "backpack",
    "cap": "backpack",
    "cap sach": "backpack",
    "backpack": "backpack",
    "tui": "handbag",
    "tui xach": "handbag",
    "handbag": "handbag",
    "vali": "suitcase",
    "suitcase": "suitcase",
    "o": "umbrella",
    "du": "umbrella",
    "cay du": "umbrella",
    "umbrella": "umbrella",
    "keo": "scissors",
    "cay keo": "scissors",
    "scissors": "scissors",
    "dong ho": "clock",
    "clock": "clock",
    "ban chai": "toothbrush",
    "ban chai danh rang": "toothbrush",
    "toothbrush": "toothbrush",
    "binh hoa": "vase",
    "lo hoa": "vase",
    "vase": "vase",
    # Furniture
    "ghe": "chair",
    "cai ghe": "chair",
    "chair": "chair",
    "sofa": "couch",
    "ghe sofa": "couch",
    "couch": "couch",
    "giuong": "bed",
    "bed": "bed",
    "ban": "dining table",
    "ban an": "dining table",
    "table": "dining table",
    "dining table": "dining table",
    # Food / Fruits
    "tao": "apple",
    "qua tao": "apple",
    "apple": "apple",
    "chuoi": "banana",
    "qua chuoi": "banana",
    "banana": "banana",
    "cam": "orange",
    "qua cam": "orange",
    "orange": "orange",
    "banh": "cake",
    "cake": "cake",
    "banh mi": "sandwich",
    "sandwich": "sandwich",
    # People / Pets
    "nguoi": "person",
    "person": "person",
    "cho": "dog",
    "con cho": "dog",
    "dog": "dog",
    "meo": "cat",
    "con meo": "cat",
    "cat": "cat",
}

COCO_TO_VI_DISPLAY: Dict[str, str] = {
    "bottle": "chai nước",
    "cup": "cốc nước",
    "wine glass": "ly thủy tinh",
    "bowl": "bát",
    "spoon": "thìa",
    "fork": "nĩa",
    "knife": "dao",
    "cell phone": "điện thoại",
    "laptop": "máy tính xách tay",
    "mouse": "chuột máy tính",
    "keyboard": "bàn phím",
    "remote": "điều khiển",
    "tv": "màn hình",
    "book": "quyển sách",
    "backpack": "ba lô",
    "handbag": "túi xách",
    "suitcase": "vali",
    "umbrella": "ô dù",
    "scissors": "kéo",
    "clock": "đồng hồ",
    "toothbrush": "bàn chải",
    "vase": "bình hoa",
    "chair": "ghế",
    "couch": "ghế sofa",
    "bed": "giường",
    "dining table": "bàn",
    "apple": "quả táo",
    "banana": "quả chuối",
    "orange": "quả cam",
    "person": "người",
    "dog": "con chó",
    "cat": "con mèo",
}


def _strip_accents(text: str) -> str:
    """Normalize Vietnamese diacritics to ASCII lowercase for robust matching."""
    text = text.replace("đ", "d").replace("Đ", "D")
    nfkd = unicodedata.normalize("NFKD", text)
    ascii_str = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return " ".join(ascii_str.lower().strip().split())


def resolve_target_to_coco(raw_target: str) -> str:
    """
    Map a Vietnamese or English object query to a COCO class name.
    Example: 'tìm chai nước giúp tôi' / 'chai nước' -> 'bottle'.
    """
    norm = _strip_accents(raw_target)
    if not norm:
        return "bottle"

    # Direct exact match first
    if norm in VI_EN_TO_COCO:
        return VI_EN_TO_COCO[norm]

    # Longest substring match (handles phrases like "chai nuoc tren ban")
    for key in sorted(VI_EN_TO_COCO.keys(), key=len, reverse=True):
        if key in norm:
            return VI_EN_TO_COCO[key]

    return norm


def display_name_for_target(coco_label: str, language: LanguageCode = "vi") -> str:
    if language == "vi":
        return COCO_TO_VI_DISPLAY.get(coco_label, coco_label)
    return coco_label


# =============================================================================
# Geometry & EMA Helpers
# =============================================================================
def compute_iou(box_a: List[float], box_b: List[float]) -> float:
    """Compute Intersection over Union (IoU) between two [x1, y1, x2, y2] boxes."""
    x1 = max(box_a[0], box_b[0])
    y1 = max(box_a[1], box_b[1])
    x2 = min(box_a[2], box_b[2])
    y2 = min(box_a[3], box_b[3])

    inter_w = max(0.0, x2 - x1)
    inter_h = max(0.0, y2 - y1)
    inter_area = inter_w * inter_h
    if inter_area <= 0.0:
        return 0.0

    area_a = max(0.0, box_a[2] - box_a[0]) * max(0.0, box_a[3] - box_a[1])
    area_b = max(0.0, box_b[2] - box_b[0]) * max(0.0, box_b[3] - box_b[1])
    union = area_a + area_b - inter_area
    return float(inter_area / union) if union > 1e-6 else 0.0


def box_center(box: List[float]) -> Tuple[float, float]:
    return ((box[0] + box[2]) * 0.5, (box[1] + box[3]) * 0.5)


def box_area_norm(box: List[float], width: int, height: int) -> float:
    frame_area = float(max(1, width * height))
    w = max(0.0, box[2] - box[0])
    h = max(0.0, box[3] - box[1])
    return (w * h) / frame_area


class _BoxEMA:
    """Exponential Moving Average filter for [x1, y1, x2, y2] bounding boxes."""

    def __init__(self, max_missed_frames: int = 8) -> None:
        self._state: Optional[List[float]] = None
        self._missed: int = 0
        self._max_missed = max_missed_frames

    def reset(self) -> None:
        self._state = None
        self._missed = 0

    def update(self, raw_box: Optional[List[float]], alpha: float, enabled: bool) -> Optional[List[float]]:
        if raw_box is None:
            self._missed += 1
            if self._missed > self._max_missed:
                self._state = None
            return None

        self._missed = 0
        if not enabled or self._state is None:
            self._state = [float(v) for v in raw_box]
            return list(self._state)

        self._state = [
            alpha * float(raw_box[i]) + (1.0 - alpha) * self._state[i]
            for i in range(4)
        ]
        return list(self._state)


# =============================================================================
# ActiveGuidanceService
# =============================================================================
class ActiveGuidanceService:
    """
    Runs YOLO (YOLO26s -> YOLOv8s fallback) + MediaPipe Hands + EMA + Hysteresis
    + Depth Heuristic to produce 3D hand-to-object reaching instructions.
    """

    def __init__(
        self,
        config: AirisSettings = global_settings,
        use_ema: bool = True,
    ) -> None:
        self.config = config
        self.use_ema = use_ema

        self._yolo_model: Optional[YOLO] = None
        self._active_yolo_name: str = ""
        self._mp_mode: str = "none"
        self._hands = None
        self._hand_landmarker = None
        self._init_mediapipe_hands()

        # Temporal state
        self._current_target: str = "bottle"
        self._obj_ema = _BoxEMA(max_missed_frames=10)
        self._hand_ema = _BoxEMA(max_missed_frames=8)
        self._prev_dir_x: str = "center"
        self._prev_dir_y: str = "center"
        self._prev_dir_z: str = "hold"
        self._touch_streak: int = 0

        self._load_yolo()

    def _load_yolo(self) -> None:
        """Load YOLO26s first; fall back cleanly to YOLOv8s if unsupported."""
        primary = self.config.yolo_model_primary
        fallback = self.config.yolo_model_fallback
        try:
            logger.info("Loading primary YOLO model: %s", primary)
            self._yolo_model = YOLO(primary)
            self._active_yolo_name = primary
            logger.info("Loaded YOLO model successfully: %s", primary)
        except Exception as exc:
            logger.warning(
                "Primary YOLO (%s) unavailable (%s). Falling back to %s...",
                primary,
                exc,
                fallback,
            )
            self._yolo_model = YOLO(fallback)
            self._active_yolo_name = fallback
            logger.info("Loaded fallback YOLO model: %s", fallback)

    @property
    def active_model_name(self) -> str:
        return self._active_yolo_name

    def reset_state(self, new_target: Optional[str] = None) -> None:
        """Reset EMA, hysteresis, and touch streak (e.g. when switching targets)."""
        if new_target is not None:
            self._current_target = resolve_target_to_coco(new_target)
        self._obj_ema.reset()
        self._hand_ema.reset()
        self._prev_dir_x = "center"
        self._prev_dir_y = "center"
        self._prev_dir_z = "hold"
        self._touch_streak = 0

    def _init_mediapipe_hands(self) -> None:
        """
        Initialize MediaPipe Hands supporting both:
        - Legacy `mp.solutions.hands` (mediapipe <= 0.10.21)
        - Modern `mediapipe.tasks.vision.HandLandmarker` (mediapipe >= 0.10.30 / 1.x)
        """
        if hasattr(mp, "solutions") and hasattr(mp.solutions, "hands"):
            self._hands = mp.solutions.hands.Hands(
                static_image_mode=False,
                max_num_hands=1,
                model_complexity=0,
                min_detection_confidence=0.5,
                min_tracking_confidence=0.5,
            )
            self._mp_mode = "solutions"
            logger.info("MediaPipe Hands initialized (legacy solutions API).")
            return

        from mediapipe.tasks import python as mp_python
        from mediapipe.tasks.python import vision as mp_vision

        model_dir = Path(__file__).resolve().parent.parent / "models"
        model_dir.mkdir(parents=True, exist_ok=True)
        model_path = model_dir / "hand_landmarker.task"

        if not model_path.exists():
            url = (
                "https://storage.googleapis.com/mediapipe-models/"
                "hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task"
            )
            logger.info("Downloading MediaPipe HandLandmarker model to %s ...", model_path)
            urllib.request.urlretrieve(url, str(model_path))

        base_options = mp_python.BaseOptions(model_asset_path=str(model_path))
        options = mp_vision.HandLandmarkerOptions(
            base_options=base_options,
            running_mode=mp_vision.RunningMode.IMAGE,
            num_hands=1,
            min_hand_detection_confidence=0.5,
            min_hand_presence_confidence=0.5,
            min_tracking_confidence=0.5,
        )
        self._hand_landmarker = mp_vision.HandLandmarker.create_from_options(options)
        self._mp_mode = "tasks"
        logger.info("MediaPipe HandLandmarker initialized (Tasks API).")

    def close(self) -> None:
        """Release MediaPipe resources."""
        if self._hands is not None:
            self._hands.close()
        if self._hand_landmarker is not None:
            self._hand_landmarker.close()

    # ------------------------------------------------------------------
    # Shared YOLO utility (also reused by SceneDescriptionService fallback)
    # ------------------------------------------------------------------
    def detect_all_objects(
        self, frame_bgr: np.ndarray, conf_threshold: Optional[float] = None
    ) -> List[Tuple[str, float, List[float]]]:
        """
        Run YOLO on a BGR frame and return list of (coco_label, conf, [x1, y1, x2, y2]).
        """
        if self._yolo_model is None:
            return []
        conf = (
            conf_threshold
            if conf_threshold is not None
            else self.config.get_tuning_snapshot().yolo_conf_threshold
        )
        results = self._yolo_model.predict(
            source=frame_bgr,
            conf=conf,
            verbose=False,
        )
        detections: List[Tuple[str, float, List[float]]] = []
        if not results:
            return detections

        res = results[0]
        names = res.names
        if res.boxes is None:
            return detections

        for box in res.boxes:
            cls_id = int(box.cls[0].item())
            score = float(box.conf[0].item())
            label = str(names.get(cls_id, cls_id)).lower()
            xyxy = [float(v) for v in box.xyxy[0].tolist()]
            detections.append((label, score, xyxy))
        return detections

    # ------------------------------------------------------------------
    # Main Guidance Inference Entry Point
    # ------------------------------------------------------------------
    def process_frame(
        self,
        packet: FramePacket,
        target: Optional[str] = None,
        image_already_mirrored: bool = True,
        use_ema_override: Optional[bool] = None,
    ) -> GuidanceOutput:
        """
        Process a FramePacket and return a GuidanceOutput contract.

        Args:
            packet: FramePacket from LatestFrameBuffer.
            target: Target object name in Vietnamese or English.
            image_already_mirrored: True when frames come from CameraService
                (which already flips X for `camera_facing == "user"`).
                Set False if passing raw unflipped webcam frames directly.
            use_ema_override: Optional bool to force EMA on/off (for ablation).
        """
        tuning: LiveTuningConfig = self.config.get_tuning_snapshot()
        ema_enabled = self.use_ema if use_ema_override is None else use_ema_override

        coco_target = (
            resolve_target_to_coco(target) if target is not None else self._current_target
        )
        if coco_target != self._current_target:
            self.reset_state(coco_target)

        frame_bgr: np.ndarray = packet.image_ref
        h, w = frame_bgr.shape[:2]
        timestamp_ms = int(time.time() * 1000)

        # 1. Detect target object via YOLO
        raw_obj_box = self._detect_target_box(frame_bgr, coco_target, tuning.yolo_conf_threshold)
        smooth_obj_box = self._obj_ema.update(raw_obj_box, tuning.ema_alpha, ema_enabled)

        # 2. Detect user hand via MediaPipe Hands
        raw_hand_box, landmarks_px = self._detect_hand(frame_bgr, w, h)
        smooth_hand_box = self._hand_ema.update(raw_hand_box, tuning.ema_alpha, ema_enabled)

        obj_detected = smooth_obj_box is not None
        hand_detected = smooth_hand_box is not None
        display_target = display_name_for_target(coco_target, tuning.language)

        # Case A: Object not detected
        if not obj_detected:
            self._touch_streak = 0
            spoken = (
                f"Chưa thấy {display_target}, hãy xoay đầu chậm sang trái hoặc phải."
                if tuning.language == "vi"
                else f"Cannot see {display_target}. Slowly scan left or right."
            )
            return GuidanceOutput(
                timestamp_ms=timestamp_ms,
                target=coco_target,
                object_detected=False,
                hand_detected=hand_detected,
                bbox_object=None,
                bbox_hand=smooth_hand_box,
                direction_3d=Direction3D(),
                distance_norm=1.0,
                touched=False,
                spoken_text=spoken,
                priority=2,
                hand_landmarks=landmarks_px,
                ema_enabled=ema_enabled,
            )

        # Case B: Object visible, hand not yet visible
        if not hand_detected:
            self._touch_streak = 0
            obj_cx, _ = box_center(smooth_obj_box)  # type: ignore[arg-type]
            rel_x = (obj_cx - (w * 0.5)) / float(max(1, w))
            if packet.camera_facing == "user" and not image_already_mirrored:
                rel_x = -rel_x

            if rel_x > tuning.deadzone_ratio:
                pos_vi, pos_en = "bên phải", "on your right"
            elif rel_x < -tuning.deadzone_ratio:
                pos_vi, pos_en = "bên trái", "on your left"
            else:
                pos_vi, pos_en = "phía trước", "ahead"

            spoken = (
                f"Thấy {display_target} ở {pos_vi}. Hãy đưa tay vào khung hình."
                if tuning.language == "vi"
                else f"{display_target.capitalize()} is {pos_en}. Bring your hand into view."
            )
            return GuidanceOutput(
                timestamp_ms=timestamp_ms,
                target=coco_target,
                object_detected=True,
                hand_detected=False,
                bbox_object=smooth_obj_box,
                bbox_hand=None,
                direction_3d=Direction3D(),
                distance_norm=1.0,
                touched=False,
                spoken_text=spoken,
                priority=2,
                hand_landmarks=None,
                ema_enabled=ema_enabled,
            )

        # Case C: Both object & hand visible -> 3D guidance + Touch detection
        assert smooth_obj_box is not None and smooth_hand_box is not None
        obj_cx, obj_cy = box_center(smooth_obj_box)
        hand_cx, hand_cy = box_center(smooth_hand_box)

        dx_norm = (obj_cx - hand_cx) / float(max(1, w))
        dy_norm = (obj_cy - hand_cy) / float(max(1, h))

        # Normalize X axis based on camera_facing:
        # - "away" (ESP32-S3 on glasses): image right == user right (keep sign)
        # - "user" (Webcam facing user): if not already mirrored by CameraService, invert X
        if packet.camera_facing == "user" and not image_already_mirrored:
            dx_norm = -dx_norm

        # Normalized Euclidean distance in [0, 1]
        center_dist_norm = min(1.0, math.hypot(dx_norm, dy_norm) / math.sqrt(2.0))
        iou = compute_iou(smooth_hand_box, smooth_obj_box)

        # Touch check (3 consecutive frames)
        is_touch_candidate = (
            iou > tuning.touch_iou_threshold
            or center_dist_norm < tuning.touch_center_dist_threshold
        )
        if is_touch_candidate:
            self._touch_streak += 1
        else:
            self._touch_streak = 0

        touched = self._touch_streak >= tuning.touch_consecutive_frames

        # Hysteresis / Deadzone on X and Y
        dir_x = self._apply_hysteresis_axis(
            delta=dx_norm,
            prev_state=self._prev_dir_x,
            deadzone=tuning.deadzone_ratio,
            pos_label="right",
            neg_label="left",
            neutral_label="center",
        )
        # Note: in image coordinates, smaller y is UP, larger y is DOWN
        dir_y = self._apply_hysteresis_axis(
            delta=dy_norm,
            prev_state=self._prev_dir_y,
            deadzone=tuning.deadzone_ratio,
            pos_label="down",
            neg_label="up",
            neutral_label="center",
        )

        # Depth Heuristic (Z-axis) from normalized area ratio between hand & object
        hand_area = box_area_norm(smooth_hand_box, w, h)
        obj_area = box_area_norm(smooth_obj_box, w, h)
        area_denom = max(hand_area, obj_area, 1e-5)
        # Positive -> hand appears noticeably larger (closer to camera -> reach forward)
        # Negative -> hand appears noticeably smaller (past object -> pull backward)
        depth_diff = (hand_area - obj_area) / area_denom
        dir_z = self._apply_hysteresis_axis(
            delta=depth_diff,
            prev_state=self._prev_dir_z,
            deadzone=tuning.depth_ratio_threshold,
            pos_label="forward",
            neg_label="backward",
            neutral_label="hold",
        )

        self._prev_dir_x = dir_x
        self._prev_dir_y = dir_y
        self._prev_dir_z = dir_z

        direction = Direction3D(
            x=dir_x,  # type: ignore[arg-type]
            y=dir_y,  # type: ignore[arg-type]
            z=dir_z,  # type: ignore[arg-type]
        )

        if touched:
            spoken_text = (
                f"Đã chạm vào {display_target}!"
                if tuning.language == "vi"
                else f"You touched the {display_target}!"
            )
            priority = 1  # P1: Confirmation / Touch
        else:
            spoken_text = self._build_spoken_instruction(direction, tuning.language)
            priority = 2  # P2: Continuous guidance

        return GuidanceOutput(
            timestamp_ms=timestamp_ms,
            target=coco_target,
            object_detected=True,
            hand_detected=True,
            bbox_object=[round(v, 1) for v in smooth_obj_box],
            bbox_hand=[round(v, 1) for v in smooth_hand_box],
            direction_3d=direction,
            distance_norm=round(center_dist_norm, 4),
            touched=touched,
            spoken_text=spoken_text,
            priority=priority,  # type: ignore[arg-type]
            hand_landmarks=landmarks_px,
            ema_enabled=ema_enabled,
        )

    # ------------------------------------------------------------------
    # Internal Detection & Formatting Helpers
    # ------------------------------------------------------------------
    def _detect_target_box(
        self, frame_bgr: np.ndarray, coco_target: str, conf_threshold: float
    ) -> Optional[List[float]]:
        detections = self.detect_all_objects(frame_bgr, conf_threshold=conf_threshold)
        best_box: Optional[List[float]] = None
        best_score: float = -1.0

        for label, score, xyxy in detections:
            if label == coco_target and score > best_score:
                best_score = score
                best_box = xyxy
        return best_box

    def _detect_hand(
        self, frame_bgr: np.ndarray, width: int, height: int
    ) -> Tuple[Optional[List[float]], Optional[List[List[float]]]]:
        frame_rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        landmarks = None

        if self._mp_mode == "solutions" and self._hands is not None:
            res = self._hands.process(frame_rgb)
            if res.multi_hand_landmarks:
                landmarks = res.multi_hand_landmarks[0].landmark
        elif self._mp_mode == "tasks" and self._hand_landmarker is not None:
            mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=frame_rgb)
            res = self._hand_landmarker.detect(mp_image)
            if res.hand_landmarks:
                landmarks = res.hand_landmarks[0]

        if not landmarks:
            return None, None

        xs: List[float] = []
        ys: List[float] = []
        pts: List[List[float]] = []

        for lm in landmarks:
            px = max(0.0, min(float(width), lm.x * width))
            py = max(0.0, min(float(height), lm.y * height))
            xs.append(px)
            ys.append(py)
            pts.append([round(px, 1), round(py, 1)])

        # Slight padding around landmarks for cleaner IoU overlap
        pad_x = max(8.0, (max(xs) - min(xs)) * 0.08)
        pad_y = max(8.0, (max(ys) - min(ys)) * 0.08)
        x1 = max(0.0, min(xs) - pad_x)
        y1 = max(0.0, min(ys) - pad_y)
        x2 = min(float(width), max(xs) + pad_x)
        y2 = min(float(height), max(ys) + pad_y)
        return [x1, y1, x2, y2], pts

    @staticmethod
    def _apply_hysteresis_axis(
        delta: float,
        prev_state: str,
        deadzone: float,
        pos_label: str,
        neg_label: str,
        neutral_label: str,
    ) -> str:
        """
        Schmitt-trigger hysteresis:
        - Enter directional state when |delta| > deadzone.
        - Return to neutral only when |delta| < 0.6 * deadzone.
        """
        exit_thresh = deadzone * 0.6
        if prev_state == pos_label:
            if delta < -deadzone:
                return neg_label
            return neutral_label if delta < exit_thresh else pos_label
        if prev_state == neg_label:
            if delta > deadzone:
                return pos_label
            return neutral_label if delta > -exit_thresh else neg_label

        # Currently neutral
        if delta > deadzone:
            return pos_label
        if delta < -deadzone:
            return neg_label
        return neutral_label

    @staticmethod
    def _build_spoken_instruction(direction: Direction3D, language: LanguageCode) -> str:
        parts: List[str] = []
        if language == "vi":
            if direction.x == "left":
                parts.append("sang trái")
            elif direction.x == "right":
                parts.append("sang phải")

            if direction.y == "up":
                parts.append("lên trên")
            elif direction.y == "down":
                parts.append("xuống dưới")

            if direction.z == "forward":
                parts.append("tiến tới")
            elif direction.z == "backward":
                parts.append("lùi lại")

            if not parts:
                return "Giữ nguyên, tiến nhẹ về phía trước."
            return "Di chuyển " + ", ".join(parts) + "."
        else:
            if direction.x == "left":
                parts.append("left")
            elif direction.x == "right":
                parts.append("right")

            if direction.y == "up":
                parts.append("up")
            elif direction.y == "down":
                parts.append("down")

            if direction.z == "forward":
                parts.append("forward")
            elif direction.z == "backward":
                parts.append("back")

            if not parts:
                return "Aligned. Reach slightly forward."
            return "Move " + ", ".join(parts) + "."
