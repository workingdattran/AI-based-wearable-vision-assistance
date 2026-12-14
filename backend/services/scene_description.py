"""
=====================================================================
FILE: backend/services/scene_description.py
OWNER: Thành viên 3 (Scene Description, Voice & Audio Pipeline)

INPUT CONTRACT:
    - frame: np.ndarray (BGR image từ LatestFrameBuffer)

OUTPUT CONTRACT:
    - SceneOutput (Pydantic model trong backend/schemas.py):
      raw_caption (BLIP local), summary_text (Groq Llama 3 Safety-First),
      safety_alert, used_offline_fallback (True nếu mất mạng / timeout > 3s).
=====================================================================
"""

from __future__ import annotations

import time
from typing import Optional

import numpy as np

from config import live_tuning, settings
from schemas import SceneOutput


HAZARD_KEYWORDS = ("knife", "fire", "stairs", "car", "glass", "obstacle", "edge", "hot")


class SceneDescriptionService:
    """Mô tả bối cảnh theo nguyên tắc Safety-First: BLIP local + Groq LLM + Offline Fallback."""

    def __init__(self) -> None:
        self._blip_processor = None
        self._blip_model = None
        self._groq_client = None

        # =====================================================================
        # [START - THÀNH VIÊN 3 CODE TẠI ĐÂY]
        # Hướng dẫn:
        #   1. Load BLIP local (Salesforce/blip-image-captioning-base) khi
        #      AIRIS_MOCK_MODE=false để tạo raw_caption hoàn toàn trên PC.
        #   2. Gọi Groq API (Llama 3) với timeout = live_tuning.groq_timeout_s (3.0s)
        #      kèm system prompt "Safety-First": cảnh báo vật cản/nguy hiểm trước,
        #      sau đó mô tả ngắn gọn <= 2 câu bằng tiếng Việt.
        #   3. Nếu mất mạng, không có GROQ_API_KEY hoặc timeout > 3s, tự động
        #      chạy Offline Fallback từ raw_caption và gán used_offline_fallback=True.
        # =====================================================================
        if not settings.MOCK_MODE and settings.GROQ_API_KEY:
            self._init_groq()

    def _init_groq(self) -> None:
        try:
            from groq import Groq  # type: ignore
            self._groq_client = Groq(api_key=settings.GROQ_API_KEY, timeout=live_tuning.groq_timeout_s)
        except Exception:
            self._groq_client = None

    def _run_blip_caption(self, frame: np.ndarray) -> str:
        """Sinh caption cục bộ bằng BLIP (Mock trả về mô tả mẫu hợp lệ)."""
        if settings.MOCK_MODE or self._blip_model is None:
            return "a desk with a water bottle on the right and a sharp edge near the front"
        return "a room scene in front of the user"

    def _detect_offline_hazard(self, raw_caption: str) -> Optional[str]:
        lower = raw_caption.lower()
        for kw in HAZARD_KEYWORDS:
            if kw in lower:
                return f"Cảnh báo an toàn: phát hiện yếu tố tiềm ẩn nguy hiểm ({kw}) phía trước."
        return None

    def _summarize_with_groq(self, raw_caption: str) -> Optional[str]:
        if self._groq_client is None:
            return None
        try:
            completion = self._groq_client.chat.completions.create(
                model=settings.GROQ_MODEL,
                temperature=0.2,
                max_tokens=120,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "Bạn là trợ lý thị giác AIris cho người khiếm thị. "
                            "Luôn tuân thủ nguyên tắc Safety-First: cảnh báo nguy hiểm trước, "
                            "sau đó tóm tắt ngắn gọn bối cảnh trong tối đa 2 câu tiếng Việt."
                        ),
                    },
                    {"role": "user", "content": f"Mô tả thô từ camera: {raw_caption}"},
                ],
            )
            return completion.choices[0].message.content.strip()
        except Exception:
            return None

    def describe(self, frame: np.ndarray) -> SceneOutput:
        t0 = time.perf_counter()
        raw_caption = self._run_blip_caption(frame)
        safety_alert = self._detect_offline_hazard(raw_caption)

        summary_text = self._summarize_with_groq(raw_caption)
        used_offline_fallback = False

        if not summary_text:
            used_offline_fallback = True
            if safety_alert:
                summary_text = f"{safety_alert} Bối cảnh phía trước: {raw_caption}."
            else:
                summary_text = f"Phía trước an toàn. Bối cảnh ghi nhận: {raw_caption}."

        latency_ms = (time.perf_counter() - t0) * 1000.0
        return SceneOutput(
            raw_caption=raw_caption,
            summary_text=summary_text,
            safety_alert=safety_alert,
            used_offline_fallback=used_offline_fallback,
            latency_ms=round(latency_ms, 2),
        )

    # [END - THÀNH VIÊN 3 CODE TẠI ĐÂY]
