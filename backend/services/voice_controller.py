"""
Module 3B: VoiceController (PC Microphone + WebRTC VAD + Push-to-Talk + Offline Whisper + Intent Parser).

100% PC-side voice pipeline (zero mic on ESP32):
  - Continuous Handsfree mode via WebRTC VAD (aggressiveness & silence live-tunable).
  - Push-to-Talk (PTT) override for noisy environments (`start_ptt` / `stop_ptt`).
  - Offline STT using Faster-Whisper (Vietnamese + English).
  - Bilingual Intent Parser mapping spoken commands to strict `VoiceCommandEvent` contracts:
      START_ACTIVE_GUIDANCE | SWITCH_SCENE | STOP | TOGGLE_CAM | CONFIRM_YES | CONFIRM_NO
"""

from __future__ import annotations

import logging
import queue
import re
import threading
import time
import unicodedata
from collections import deque
from typing import Callable, Deque, List, Optional, Tuple

import numpy as np
import sounddevice as sd
import webrtcvad

from backend.config import AirisSettings, settings as global_settings
from backend.schemas import VoiceCommandEvent, VoiceIntent
from backend.services.active_guidance import VI_EN_TO_COCO, resolve_target_to_coco

logger = logging.getLogger("airis.voice")


# =============================================================================
# Bilingual (Vietnamese + English) Intent Parser
# =============================================================================
def _normalize(text: str) -> str:
    text = text.replace("đ", "d").replace("Đ", "D")
    nfkd = unicodedata.normalize("NFKD", text)
    ascii_str = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    ascii_str = re.sub(r"[^a-z0-9\s]", " ", ascii_str.lower())
    return " ".join(ascii_str.split())


_STOP_PATTERNS = (
    "dung lai",
    "tam dung",
    "ngung lai",
    "tat di",
    "thoat che do",
    "nghi",
    "stop",
    "pause",
    "cancel mode",
    "idle",
    "standby",
)

_TOGGLE_CAM_PATTERNS = (
    "doi camera",
    "chuyen camera",
    "doi cam",
    "chuyen cam",
    "bat webcam",
    "chuyen webcam",
    "chuyen esp",
    "doi nguon",
    "switch camera",
    "toggle camera",
    "change camera",
    "use webcam",
    "use esp",
)

_SCENE_PATTERNS = (
    "mo ta canh",
    "mo ta khung canh",
    "mo ta",
    "xung quanh co gi",
    "truoc mat co gi",
    "phia truoc co gi",
    "canh bao",
    "nhin xem",
    "describe scene",
    "describe",
    "what is ahead",
    "what is around",
    "what do you see",
    "scene mode",
    "scene description",
)

_GUIDANCE_TRIGGERS = (
    "tim giup toi",
    "tim cho toi",
    "tim kiem",
    "tim",
    "lay giup toi",
    "lay cho toi",
    "lay",
    "dan duong",
    "cham vao",
    "dau roi",
    "o dau",
    "find me",
    "find the",
    "find my",
    "find",
    "locate",
    "reach for",
    "guide me to",
    "where is",
)

_YES_PATTERNS = (
    "co",
    "dung roi",
    "dung",
    "dong y",
    "xac nhan",
    "ok",
    "okay",
    "duoc",
    "yes",
    "yeah",
    "confirm",
    "correct",
)

_NO_PATTERNS = (
    "khong",
    "khong phai",
    "huy",
    "bo qua",
    "sai roi",
    "no",
    "nope",
    "cancel",
    "wrong",
)


def _extract_entity(norm_text: str) -> Optional[str]:
    """Extract target object entity from normalized utterance."""
    # 1. Check known VI/EN -> COCO dictionary (longest key first)
    for key in sorted(VI_EN_TO_COCO.keys(), key=len, reverse=True):
        if re.search(rf"\b{re.escape(key)}\b", norm_text):
            return VI_EN_TO_COCO[key]

    # 2. Fallback: take words immediately after trigger verb
    for trig in sorted(_GUIDANCE_TRIGGERS, key=len, reverse=True):
        if trig in norm_text:
            remainder = norm_text.split(trig, 1)[1].strip()
            # Remove filler words
            for filler in ("cai ", "chiec ", "quyen ", "cuon ", "qua ", "the ", "a ", "an ", "my "):
                if remainder.startswith(filler):
                    remainder = remainder[len(filler) :].strip()
            if remainder:
                return resolve_target_to_coco(remainder)
    return None


def parse_voice_intent(transcript: str) -> Optional[VoiceCommandEvent]:
    """
    Parse a raw Vietnamese or English transcript into a `VoiceCommandEvent`.
    Returns None if the transcript does not match any supported AIris command.
    """
    norm = _normalize(transcript)
    if not norm:
        return None

    ts = int(time.time() * 1000)

    def _make(intent: VoiceIntent, entity: Optional[str] = None, conf: float = 0.92) -> VoiceCommandEvent:
        return VoiceCommandEvent(
            timestamp_ms=ts,
            transcript=transcript.strip(),
            intent=intent,
            entity=entity,
            confidence=conf,
        )

    # 1. Toggle Camera
    if any(p in norm for p in _TOGGLE_CAM_PATTERNS):
        return _make("TOGGLE_CAM", conf=0.95)

    # 2. Stop / Idle (check exact accented "dừng" separately so "dùng" doesn't trigger STOP)
    if re.search(r"\bdừng\b", transcript.lower()) or any(
        re.search(rf"\b{re.escape(p)}\b", norm) for p in _STOP_PATTERNS
    ):
        return _make("STOP", conf=0.95)

    # 3. Scene Description
    if any(p in norm for p in _SCENE_PATTERNS):
        return _make("SWITCH_SCENE", conf=0.94)

    # 4. Active Guidance (explicit trigger OR direct mention of a known object)
    if any(re.search(rf"\b{re.escape(t)}\b", norm) for t in _GUIDANCE_TRIGGERS):
        entity = _extract_entity(norm)
        return _make("START_ACTIVE_GUIDANCE", entity=entity or "bottle", conf=0.93)

    # 5. Short confirmations (Yes / No) — checked before bare object fallback
    if norm in _YES_PATTERNS:
        return _make("CONFIRM_YES", conf=0.90)
    if norm in _NO_PATTERNS:
        return _make("CONFIRM_NO", conf=0.90)

    # 6. Direct object mention (e.g. user simply says "chai nước" or "bottle")
    for key in sorted(VI_EN_TO_COCO.keys(), key=len, reverse=True):
        if re.search(rf"\b{re.escape(key)}\b", norm):
            return _make("START_ACTIVE_GUIDANCE", entity=VI_EN_TO_COCO[key], conf=0.85)

    return None


# =============================================================================
# VoiceController (Mic PC + WebRTC VAD + PTT + Offline Faster-Whisper)
# =============================================================================
class VoiceController:
    """
    Background voice controller reading PC Microphone audio.
    Supports both Handsfree VAD and Push-to-Talk (Space hotkey).
    """

    def __init__(
        self,
        config: AirisSettings = global_settings,
        on_command: Optional[Callable[[VoiceCommandEvent], None]] = None,
        on_transcript: Optional[Callable[[str], None]] = None,
        is_tts_speaking: Optional[Callable[[], bool]] = None,
        on_stt_done: Optional[Callable[[], None]] = None,
        lazy_load_whisper: bool = False,
    ) -> None:
        self.config = config
        self.on_command = on_command
        self.on_transcript = on_transcript
        self.is_tts_speaking = is_tts_speaking
        self.on_stt_done = on_stt_done

        self._sample_rate = config.audio_sample_rate
        self._frame_ms = config.audio_frame_ms  # 30ms -> 480 samples @ 16kHz
        self._frame_samples = int(self._sample_rate * self._frame_ms / 1000)

        self._vad = webrtcvad.Vad(config.tuning.vad_aggressiveness)
        self._last_vad_level = config.tuning.vad_aggressiveness

        self._whisper_model = None
        self._stop_event = threading.Event()
        self._listening_enabled = threading.Event()
        self._listening_enabled.set()

        # Echo suppression & deduplication state
        self._tts_mute_until: float = 0.0
        self._last_transcript_norm: str = ""
        self._last_transcript_at: float = 0.0

        # Push-to-Talk state
        self._ptt_active = threading.Event()
        self._ptt_lock = threading.Lock()
        self._ptt_frames: List[bytes] = []

        # Audio pipeline queues & threads
        self._audio_queue: queue.Queue[bytes] = queue.Queue(maxsize=200)
        self._utterance_queue: queue.Queue[np.ndarray] = queue.Queue(maxsize=8)
        self._stream: Optional[sd.InputStream] = None
        self._vad_thread: Optional[threading.Thread] = None
        self._stt_thread: Optional[threading.Thread] = None

        if not lazy_load_whisper:
            self._load_whisper()

    def _load_whisper(self) -> None:
        if self._whisper_model is not None:
            return
        from faster_whisper import WhisperModel

        device = self.config.whisper_device
        compute_type = self.config.whisper_compute_type
        if device == "auto":
            try:
                import torch

                device = "cuda" if torch.cuda.is_available() else "cpu"
            except Exception:
                device = "cpu"
        if device == "cpu" and compute_type == "float16":
            compute_type = "int8"

        logger.info(
            "Loading offline Faster-Whisper '%s' (device=%s, compute=%s)...",
            self.config.whisper_model_size,
            device,
            compute_type,
        )
        self._whisper_model = WhisperModel(
            self.config.whisper_model_size,
            device=device,
            compute_type=compute_type,
        )
        logger.info("Faster-Whisper loaded successfully.")

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def start(self) -> None:
        """Start PC microphone stream, VAD segmenter, and Whisper STT worker."""
        if self._vad_thread is not None and self._vad_thread.is_alive():
            return

        self._stop_event.clear()

        def _audio_cb(indata: np.ndarray, frames: int, _time_info, status) -> None:
            if status:
                logger.debug("SoundDevice status: %s", status)
            pcm_bytes = indata.tobytes()
            if self._ptt_active.is_set():
                with self._ptt_lock:
                    self._ptt_frames.append(pcm_bytes)
                return
            if not self._listening_enabled.is_set():
                return
            try:
                self._audio_queue.put_nowait(pcm_bytes)
            except queue.Full:
                pass

        self._stream = sd.InputStream(
            samplerate=self._sample_rate,
            channels=1,
            dtype="int16",
            blocksize=self._frame_samples,
            callback=_audio_cb,
        )
        self._stream.start()

        self._vad_thread = threading.Thread(
            target=self._vad_loop, name="AirisVADThread", daemon=True
        )
        self._stt_thread = threading.Thread(
            target=self._stt_loop, name="AirisWhisperThread", daemon=True
        )
        self._vad_thread.start()
        self._stt_thread.start()
        logger.info("VoiceController started (Handsfree VAD + Push-to-Talk ready).")

    def stop(self) -> None:
        """Stop microphone capture and worker threads."""
        self._stop_event.set()
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        if self._vad_thread and self._vad_thread.is_alive():
            self._vad_thread.join(timeout=2.0)
        if self._stt_thread and self._stt_thread.is_alive():
            self._stt_thread.join(timeout=2.0)
        logger.info("VoiceController stopped.")

    def set_handsfree_enabled(self, enabled: bool) -> None:
        """Enable or mute continuous Handsfree VAD (PTT always works)."""
        if enabled:
            self._listening_enabled.set()
        else:
            self._listening_enabled.clear()

    # ------------------------------------------------------------------
    # Push-to-Talk (Space Hotkey)
    # ------------------------------------------------------------------
    def start_ptt(self) -> None:
        """Begin capturing a Push-to-Talk utterance (overrides VAD)."""
        with self._ptt_lock:
            self._ptt_frames.clear()
        self._ptt_active.set()
        logger.info("Push-to-Talk started.")

    def stop_ptt(self) -> bool:
        """
        Finish Push-to-Talk capture and enqueue audio for Whisper STT.
        Returns True if audio was queued for transcription, False if too short.
        """
        if not self._ptt_active.is_set():
            return False
        self._ptt_active.clear()
        with self._ptt_lock:
            raw = b"".join(self._ptt_frames)
            self._ptt_frames.clear()

        if len(raw) < self._sample_rate * 2 * 0.25:  # < 250ms
            logger.debug("PTT audio too short, ignored.")
            return False

        audio_f32 = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
        self._enqueue_utterance(audio_f32)
        logger.info("Push-to-Talk stopped -> queued %.2fs audio.", len(audio_f32) / self._sample_rate)
        return True

    # ------------------------------------------------------------------
    # Internal VAD & Whisper Loops
    # ------------------------------------------------------------------
    def _vad_loop(self) -> None:
        pre_roll: Deque[bytes] = deque(maxlen=6)  # ~180ms pre-roll so first syllable isn't clipped
        speech_frames: List[bytes] = []
        in_speech = False
        silence_frames = 0
        min_speech_frames = max(1, int(450 / self._frame_ms))    # >= 450ms actual speech
        max_speech_frames = int(8000 / self._frame_ms)           # cap at 8s

        while not self._stop_event.is_set():
            try:
                frame = self._audio_queue.get(timeout=0.1)
            except queue.Empty:
                continue

            if len(frame) != self._frame_samples * 2:
                continue

            # Echo suppression: ignore mic while AIris TTS is speaking (+ 0.4s tail)
            now = time.monotonic()
            if self.is_tts_speaking is not None and self.is_tts_speaking():
                self._tts_mute_until = now + 0.40
                speech_frames.clear()
                pre_roll.clear()
                in_speech = False
                silence_frames = 0
                continue
            if now < self._tts_mute_until:
                pre_roll.clear()
                continue

            # Apply live-tuned VAD aggressiveness & silence duration
            tuning = self.config.get_tuning_snapshot()
            if tuning.vad_aggressiveness != self._last_vad_level:
                self._vad.set_mode(tuning.vad_aggressiveness)
                self._last_vad_level = tuning.vad_aggressiveness

            max_silence_frames = max(1, int(tuning.vad_silence_ms / self._frame_ms))

            # Quick RMS energy check alongside WebRTC VAD to reject faint fan/room noise
            pcm = np.frombuffer(frame, dtype=np.int16)
            rms = float(np.sqrt(np.mean(pcm.astype(np.float32) ** 2))) / 32768.0
            try:
                is_speech = rms >= 0.010 and self._vad.is_speech(frame, self._sample_rate)
            except Exception:
                is_speech = False

            if is_speech:
                if not in_speech:
                    speech_frames.extend(pre_roll)
                    pre_roll.clear()
                speech_frames.append(frame)
                in_speech = True
                silence_frames = 0
                if len(speech_frames) >= max_speech_frames:
                    self._flush_vad_utterance(speech_frames, min_speech_frames)
                    speech_frames = []
                    in_speech = False
                    silence_frames = 0
            elif in_speech:
                speech_frames.append(frame)
                silence_frames += 1
                if silence_frames >= max_silence_frames:
                    self._flush_vad_utterance(speech_frames, min_speech_frames)
                    speech_frames = []
                    in_speech = False
                    silence_frames = 0
            else:
                pre_roll.append(frame)

    def _flush_vad_utterance(self, frames: List[bytes], min_frames: int) -> None:
        if len(frames) < min_frames:
            return
        raw = b"".join(frames)
        audio_f32 = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
        # Reject near-silent clips that cause Whisper hallucinations
        rms = float(np.sqrt(np.mean(audio_f32 ** 2)))
        peak = float(np.max(np.abs(audio_f32)))
        if rms < 0.012 or peak < 0.04:
            logger.debug("Dropped low-energy audio clip (rms=%.4f, peak=%.4f)", rms, peak)
            return
        self._enqueue_utterance(audio_f32)

    def _enqueue_utterance(self, audio_f32: np.ndarray) -> None:
        try:
            self._utterance_queue.put_nowait(audio_f32)
        except queue.Full:
            try:
                self._utterance_queue.get_nowait()
            except queue.Empty:
                pass
            self._utterance_queue.put_nowait(audio_f32)

    def _stt_loop(self) -> None:
        # Pre-load Whisper in background so the very first command has zero model-load delay
        try:
            self._load_whisper()
        except Exception as exc:
            logger.warning("Background Whisper pre-load failed: %s", exc)

        while not self._stop_event.is_set():
            try:
                audio_f32 = self._utterance_queue.get(timeout=0.2)
            except queue.Empty:
                continue

            try:
                transcript = self.transcribe_audio(audio_f32)
                if not transcript:
                    continue

                # Deduplicate identical transcripts within 1.5s
                norm = _normalize(transcript)
                now = time.monotonic()
                if not norm or (norm == self._last_transcript_norm and (now - self._last_transcript_at) < 1.5):
                    continue
                self._last_transcript_norm = norm
                self._last_transcript_at = now

                logger.info("Whisper STT: '%s'", transcript)
                cmd = parse_voice_intent(transcript)
                if cmd is not None and self.on_command is not None:
                    try:
                        self.on_command(cmd)
                    except Exception as exc:
                        logger.exception("on_command callback error: %s", exc)
                elif self.on_transcript is not None:
                    try:
                        self.on_transcript(transcript)
                    except Exception as exc:
                        logger.exception("on_transcript callback error: %s", exc)
            finally:
                if self.on_stt_done is not None:
                    try:
                        self.on_stt_done()
                    except Exception:
                        pass

    def transcribe_audio(self, audio_f32: np.ndarray) -> str:
        """Run offline Faster-Whisper transcription on 16kHz float32 audio."""
        try:
            self._load_whisper()
            assert self._whisper_model is not None
            lang = self.config.get_tuning_snapshot().language
            prompt = (
                "Tìm chai nước, cốc nước, điện thoại, quyển sách, ba lô, điều khiển, "
                "mô tả cảnh, xung quanh có gì, đổi camera, dừng lại, có, không."
                if lang == "vi"
                else "Find bottle, cup, cell phone, book, backpack, remote, "
                     "describe scene, what is ahead, switch camera, stop, yes, no."
            )
            segments, _info = self._whisper_model.transcribe(
                audio_f32,
                language=lang,
                beam_size=1,
                initial_prompt=prompt,
                condition_on_previous_text=False,
                no_speech_threshold=0.55,
                log_prob_threshold=-1.0,
                vad_filter=False,
            )
            text = " ".join(seg.text.strip() for seg in segments).strip()
            # Filter common Whisper silence hallucinations
            lower = text.lower()
            for junk in ("đăng ký kênh", "subscribe", "thank you for watching", "cảm ơn các bạn đã theo dõi"):
                if junk in lower:
                    return ""
            return text
        except Exception as exc:
            logger.exception("Whisper transcription error: %s", exc)
            return ""
