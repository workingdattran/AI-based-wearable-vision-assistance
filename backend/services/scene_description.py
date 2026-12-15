"""
Module 3A: SceneDescriptionService (BLIP + Groq Llama 3 + Mandatory Offline Fallback).

Architecture:
  1. Runs BLIP (`Salesforce/blip-image-captioning-base`) locally on PC to produce
     a raw visual caption.
  2. Combines BLIP caption + optional YOLO object detections and queries Groq API
     (Llama 3) with a strict `timeout = 3.0s` and Safety-First System Prompt
     (hazards/obstacles first, concise scene context second).
  3. Mandatory Offline Fallback: if `GROQ_API_KEY` is absent, network fails, or
     Groq exceeds 3.0s, immediately synthesizes a safe Vietnamese/English summary
     locally from BLIP caption + YOLO objects without ever crashing.
  4. Emits `SceneOutput` with `priority = 0` (P0 barge-in) if a hazard is detected,
     else `priority = 2` (P2).
"""

from __future__ import annotations

import json
import logging
import time
from typing import Callable, List, Optional, Tuple

import cv2
import numpy as np
import torch
from PIL import Image
from transformers import BlipForConditionalGeneration, BlipProcessor

from backend.config import AirisSettings, LanguageCode, settings as global_settings
from backend.schemas import SceneOutput
from backend.services.active_guidance import COCO_TO_VI_DISPLAY

logger = logging.getLogger("airis.scene")

# Objects & caption terms that signal potential hazards/obstacles directly ahead
_HAZARD_OBJECTS = {
    "car",
    "truck",
    "bus",
    "motorcycle",
    "bicycle",
    "knife",
    "scissors",
    "fire hydrant",
    "stop sign",
    "dog",
    "chair",
    "dining table",
    "bench",
    "suitcase",
    "person",
}

_HAZARD_KEYWORDS = {
    "stairs",
    "staircase",
    "step",
    "steps",
    "hole",
    "car",
    "truck",
    "motorcycle",
    "motorbike",
    "bicycle",
    "bike",
    "traffic",
    "street",
    "road",
    "fire",
    "knife",
    "sharp",
    "obstacle",
    "wall",
    "door",
    "glass",
    "wet",
    "water",
    "puddle",
    "pole",
    "ladder",
    "construction",
    "crowd",
    "blocking",
}

_SYSTEM_PROMPT_VI = (
    "Bạn là trợ lý thị giác AIris hỗ trợ người khiếm thị. "
    "Hãy tuân thủ tuyệt đối nguyên tắc SAFETY-FIRST (An toàn là trên hết):\n"
    "1. Câu đầu tiên BẮT BUỘC cảnh báo ngay vật cản hoặc nguy hiểm phía trước nếu có "
    "(xe cộ, cầu thang, vật sắc nhọn, người/bàn ghế chắn đường). Nếu không có nguy hiểm rõ ràng, "
    "bắt đầu thẳng bằng mô tả ngắn.\n"
    "2. Tối đa 2 câu ngắn gọn, tự nhiên bằng Tiếng Việt, dễ nghe qua loa, không dùng markdown.\n"
    "3. Trả về đúng định dạng JSON duy nhất: "
    '{"has_hazard": true/false, "summary": "<câu tiếng Việt>"}'
)

_SYSTEM_PROMPT_EN = (
    "You are AIris, a real-time vision assistant for a blind user. "
    "Strictly follow SAFETY-FIRST:\n"
    "1. The first sentence MUST warn about any obstacle or hazard ahead "
    "(vehicles, stairs, sharp objects, people/furniture blocking the path).\n"
    "2. Keep the entire response to at most 2 short, clear spoken English sentences without markdown.\n"
    "3. Return strictly valid JSON only: "
    '{"has_hazard": true/false, "summary": "<spoken English text>"}'
)


class SceneDescriptionService:
    """Generates Safety-First scene descriptions with BLIP + Groq + Offline Fallback."""

    def __init__(
        self,
        config: AirisSettings = global_settings,
        object_detector: Optional[
            Callable[[np.ndarray], List[Tuple[str, float, List[float]]]]
        ] = None,
        lazy_load_blip: bool = False,
    ) -> None:
        self.config = config
        self.object_detector = object_detector

        self._device = "cuda" if torch.cuda.is_available() else "cpu"
        self._processor: Optional[BlipProcessor] = None
        self._model: Optional[BlipForConditionalGeneration] = None
        self._groq_client = None

        self._init_groq()
        if not lazy_load_blip:
            self._load_blip()

    def _init_groq(self) -> None:
        if not self.config.groq_api_key:
            logger.info("GROQ_API_KEY not set. SceneDescription will run in Offline Fallback mode.")
            return
        try:
            from groq import Groq

            self._groq_client = Groq(
                api_key=self.config.groq_api_key,
                timeout=self.config.groq_timeout_sec,
                max_retries=0,  # Never retry past 3.0s real-time budget
            )
            logger.info("Groq client initialized (model=%s, timeout=%.1fs)",
                        self.config.groq_model, self.config.groq_timeout_sec)
        except Exception as exc:
            logger.warning("Groq client init failed (%s). Using Offline Fallback.", exc)
            self._groq_client = None

    def _load_blip(self) -> None:
        if self._model is not None:
            return
        model_name = self.config.blip_model_name
        logger.info("Loading local BLIP model '%s' on %s...", model_name, self._device)
        self._processor = BlipProcessor.from_pretrained(model_name)
        dtype = torch.float16 if self._device == "cuda" else torch.float32
        self._model = BlipForConditionalGeneration.from_pretrained(
            model_name, torch_dtype=dtype
        ).to(self._device)
        self._model.eval()
        logger.info("BLIP model loaded successfully.")

    # ------------------------------------------------------------------
    # Public Inference API
    # ------------------------------------------------------------------
    def describe_frame(self, frame_bgr: np.ndarray) -> SceneOutput:
        """
        Analyze a BGR frame and return a `SceneOutput` contract.
        Guaranteed never to raise on Groq timeout/network errors.
        """
        t0 = time.monotonic()
        tuning = self.config.get_tuning_snapshot()
        language: LanguageCode = tuning.language

        # 1. Local BLIP caption
        raw_caption = self._run_blip_caption(frame_bgr)

        # 2. Optional YOLO object list (for richer context & offline fallback)
        detected_labels: List[str] = []
        large_center_obstacles: List[str] = []
        if self.object_detector is not None:
            try:
                h, w = frame_bgr.shape[:2]
                frame_area = float(max(1, w * h))
                detections = self.object_detector(frame_bgr)
                for label, _conf, box in detections:
                    if label not in detected_labels:
                        detected_labels.append(label)
                    # Check if a large object is directly in the central path
                    box_area = max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])
                    cx = (box[0] + box[2]) * 0.5 / float(max(1, w))
                    if (box_area / frame_area) > 0.14 and 0.25 <= cx <= 0.75:
                        if label not in large_center_obstacles:
                            large_center_obstacles.append(label)
            except Exception as exc:
                logger.warning("Shared YOLO detection in SceneDescription failed: %s", exc)

        # 3. Query Groq Llama 3 with strict 3.0s timeout, fallback if unavailable
        used_fallback = False
        has_hazard = False
        summary_text = ""

        if self._groq_client is not None:
            try:
                has_hazard, summary_text = self._query_groq(
                    raw_caption=raw_caption,
                    detected_labels=detected_labels,
                    large_center_obstacles=large_center_obstacles,
                    language=language,
                )
            except Exception as exc:
                logger.warning(
                    "Groq API failed or timed out (>%.1fs): %s -> Switching to Offline Fallback",
                    self.config.groq_timeout_sec,
                    exc,
                )
                used_fallback = True
        else:
            used_fallback = True

        if used_fallback or not summary_text:
            used_fallback = True
            has_hazard, summary_text = self._offline_fallback_summary(
                raw_caption=raw_caption,
                detected_labels=detected_labels,
                large_center_obstacles=large_center_obstacles,
                language=language,
            )

        latency_ms = round((time.monotonic() - t0) * 1000.0, 1)
        priority = 0 if has_hazard else 2  # P0 (barge-in) if hazard, else P2

        return SceneOutput(
            timestamp_ms=int(time.time() * 1000),
            raw_caption=raw_caption,
            has_hazard=has_hazard,
            summary_text=summary_text,
            used_fallback=used_fallback,
            latency_ms=latency_ms,
            priority=priority,  # type: ignore[arg-type]
            detected_objects=detected_labels,
        )

    # ------------------------------------------------------------------
    # Internal Helpers
    # ------------------------------------------------------------------
    def _run_blip_caption(self, frame_bgr: np.ndarray) -> str:
        try:
            self._load_blip()
            assert self._processor is not None and self._model is not None
            rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
            pil_img = Image.fromarray(rgb)
            inputs = self._processor(images=pil_img, return_tensors="pt").to(self._device)
            if self._device == "cuda":
                inputs = {
                    k: (v.half() if v.is_floating_point() else v)
                    for k, v in inputs.items()
                }
            with torch.no_grad():
                out_ids = self._model.generate(**inputs, max_new_tokens=32)
            caption = self._processor.decode(out_ids[0], skip_special_tokens=True).strip()
            return caption or "an indoor scene"
        except Exception as exc:
            logger.exception("BLIP inference error: %s", exc)
            return "scene unavailable"

    def _query_groq(
        self,
        raw_caption: str,
        detected_labels: List[str],
        large_center_obstacles: List[str],
        language: LanguageCode,
    ) -> Tuple[bool, str]:
        assert self._groq_client is not None
        sys_prompt = _SYSTEM_PROMPT_VI if language == "vi" else _SYSTEM_PROMPT_EN
        user_msg = (
            f"Visual caption: {raw_caption}\n"
            f"Detected objects: {', '.join(detected_labels) if detected_labels else 'none'}\n"
            f"Close obstacles in center path: "
            f"{', '.join(large_center_obstacles) if large_center_obstacles else 'none'}"
        )

        resp = self._groq_client.chat.completions.create(
            model=self.config.groq_model,
            messages=[
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": user_msg},
            ],
            temperature=0.2,
            max_tokens=140,
            timeout=self.config.groq_timeout_sec,
            response_format={"type": "json_object"},
        )
        content = (resp.choices[0].message.content or "").strip()
        parsed = json.loads(content)
        has_hazard = bool(parsed.get("has_hazard", False))
        summary = str(parsed.get("summary", "")).strip()
        if not summary:
            raise ValueError("Empty summary from Groq JSON")
        return has_hazard, summary

    def _offline_fallback_summary(
        self,
        raw_caption: str,
        detected_labels: List[str],
        large_center_obstacles: List[str],
        language: LanguageCode,
    ) -> Tuple[bool, str]:
        """Deterministic local Safety-First template builder (zero Internet needed)."""
        caption_lower = raw_caption.lower()

        # Identify hazards from center obstacles, YOLO classes, or BLIP keywords
        hazard_items: List[str] = []
        for obj in large_center_obstacles:
            if obj not in hazard_items:
                hazard_items.append(obj)
        for obj in detected_labels:
            if obj in _HAZARD_OBJECTS and obj not in hazard_items:
                hazard_items.append(obj)

        keyword_hit = any(kw in caption_lower for kw in _HAZARD_KEYWORDS)
        has_hazard = bool(hazard_items) or keyword_hit

        if language == "vi":
            vi_objects = [COCO_TO_VI_DISPLAY.get(o, o) for o in detected_labels[:5]]
            vi_hazards = [COCO_TO_VI_DISPLAY.get(o, o) for o in hazard_items[:3]]

            parts: List[str] = []
            if has_hazard:
                if vi_hazards:
                    parts.append(f"Cảnh báo vật cản phía trước: {', '.join(vi_hazards)}.")
                else:
                    parts.append("Cảnh báo có thể có vật cản phía trước, hãy đi chậm.")

            if vi_objects:
                parts.append(f"Xung quanh có {', '.join(vi_objects)}.")
            else:
                parts.append(f"Khung cảnh nhận diện: {raw_caption}.")

            return has_hazard, " ".join(parts)
        else:
            parts = []
            if has_hazard:
                if hazard_items:
                    parts.append(f"Caution, obstacle ahead: {', '.join(hazard_items[:3])}.")
                else:
                    parts.append("Caution, possible obstacle ahead. Proceed carefully.")

            if detected_labels:
                parts.append(f"Scene shows {raw_caption}, with {', '.join(detected_labels[:5])}.")
            else:
                parts.append(f"Scene shows {raw_caption}.")

            return has_hazard, " ".join(parts)
