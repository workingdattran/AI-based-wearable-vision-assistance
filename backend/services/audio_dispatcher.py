"""
Module 3C: AudioDispatcher (3-Level Priority Queue + Low-Latency TTS + Audio Cues).

100% PC-side audio output (zero speaker on ESP32):
  - 3-Level Priority Queue:
      P0: Hazard & Watchdog alerts -> BARGE-IN (immediately interrupts current TTS,
          flushes stale P2 speech, plays urgent alarm + speaks).
      P1: Command confirmations & Touch confirmations -> high priority + chime.
      P2: Continuous guidance & Scene descriptions -> latest-only (drops stale P2
          items so speech queue never backs up).
  - TTS Engine:
      Primary : `edge-tts` (Vietnamese `vi-VN-HoaiMyNeural`, English `en-US-JennyNeural`)
                played via `pygame.mixer.music` for instant P0 barge-in stop.
      Fallback: `pyttsx3` (100% offline fallback if Internet is down or edge-tts fails).
  - Audio Cues (Synthesized in-memory PCM tones via NumPy + `pygame.mixer.Sound`):
      - Proximity beep: frequency (440Hz -> 1250Hz) and tempo increase as hand
        gets closer to target (`distance_norm` -> 0.0), without blocking TTS.
      - Touch chime, Hazard double-beep, Command confirmation tone.
"""

from __future__ import annotations

import asyncio
import hashlib
import heapq
import logging
import os
import platform
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional, Tuple

import numpy as np
import pygame
import requests

from backend.config import AirisSettings, LanguageCode, settings as global_settings
from backend.schemas import AudioPriority

logger = logging.getLogger("airis.audio")


@dataclass(order=True)
class _SpeechJob:
    priority: int
    seq: int
    text: str = field(compare=False)
    language: LanguageCode = field(compare=False)
    created_at: float = field(compare=False)


class AudioDispatcher:
    """Thread-safe PC Audio Dispatcher with P0 Barge-In, TTS, and Proximity Beeps."""

    def __init__(
        self,
        config: AirisSettings = global_settings,
        on_spoken: Optional[Callable[[str, int], None]] = None,
    ) -> None:
        self.config = config
        self.on_spoken = on_spoken

        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._heap: List[_SpeechJob] = []
        self._seq: int = 0
        self._stop_event = threading.Event()
        self._barge_in_event = threading.Event()
        self._worker: Optional[threading.Thread] = None

        self._current_priority: Optional[int] = None
        self._last_p2_spoken_text: str = ""
        self._last_p2_spoken_at: float = 0.0
        self._last_beep_at: float = 0.0
        self._edge_tts_cooldown_until: float = 0.0
        self._ptt_muted: bool = False

        self._mixer_ready: bool = False
        self._cue_channel: Optional[pygame.mixer.Channel] = None
        self._snd_touch: Optional[pygame.mixer.Sound] = None
        self._snd_hazard: Optional[pygame.mixer.Sound] = None
        self._snd_confirm: Optional[pygame.mixer.Sound] = None
        self._pyttsx3_engine = None

        self._init_mixer()

    def _init_mixer(self) -> None:
        try:
            if not pygame.mixer.get_init():
                pygame.mixer.init(frequency=22050, size=-16, channels=1, buffer=512)
            self._cue_channel = pygame.mixer.Channel(0)
            self._snd_touch = self._build_two_tone(880.0, 1320.0, 0.09, 0.14, volume=0.45)
            self._snd_hazard = self._build_two_tone(1050.0, 780.0, 0.11, 0.11, volume=0.55)
            self._snd_confirm = self._build_tone(660.0, 0.07, volume=0.30)
            self._mixer_ready = True
            logger.info("PyGame audio mixer initialized (TTS + Audio Cues ready).")
        except Exception as exc:
            logger.warning("PyGame mixer init failed (%s). Falling back to pyttsx3 only.", exc)
            self._mixer_ready = False

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def start(self) -> None:
        if self._worker is not None and self._worker.is_alive():
            return
        self._stop_event.clear()
        self._worker = threading.Thread(
            target=self._dispatch_loop, name="AirisAudioDispatcher", daemon=True
        )
        self._worker.start()
        logger.info("AudioDispatcher worker started.")

    def stop(self) -> None:
        self._stop_event.set()
        self._barge_in_event.set()
        if self._mixer_ready:
            try:
                pygame.mixer.music.stop()
            except Exception:
                pass
        with self._cond:
            self._heap.clear()
            self._cond.notify_all()
        if self._worker and self._worker.is_alive():
            self._worker.join(timeout=3.0)
        logger.info("AudioDispatcher stopped.")

    # ------------------------------------------------------------------
    # Public Speech & Cue API
    # ------------------------------------------------------------------
    def speak(
        self,
        text: str,
        priority: AudioPriority = 2,
        language: Optional[LanguageCode] = None,
        force: bool = False,
    ) -> None:
        """
        Enqueue speech at priority P0 (0), P1 (1), or P2 (2).

        - P0: Barge-in! Immediately stops lower-priority audio and drops pending P2.
        - P1: High priority (confirmations / touch).
        - P2: Replaces any older pending P2 and respects cooldown to avoid spam.
        """
        clean_text = text.strip()
        if not clean_text:
            return

        lang = language or self.config.get_tuning_snapshot().language
        now = time.monotonic()

        with self._cond:
            if priority == 2 and not force:
                # Suppress continuous guidance while user is recording a voice command
                if self._ptt_muted:
                    return
                # Don't queue new P2 while already speaking
                if self._current_priority is not None:
                    return
                # Global pacing between any two P2 cues so voice doesn't nag nonstop
                if (now - self._last_p2_spoken_at) < self.config.guidance_speech_min_gap_sec:
                    return
                # Longer cooldown before repeating identical P2 instructions
                if (
                    clean_text == self._last_p2_spoken_text
                    and (now - self._last_p2_spoken_at) < self.config.guidance_speech_cooldown_sec
                ):
                    return
                self._last_p2_spoken_text = clean_text
                self._last_p2_spoken_at = now
                # Drop any stale queued P2 so queue stays fresh
                self._heap = [j for j in self._heap if j.priority < 2]
                heapq.heapify(self._heap)

            if priority == 0:
                # P0 Barge-in: clear queued P2 and interrupt active non-P0 speech
                self._heap = [j for j in self._heap if j.priority < 2]
                heapq.heapify(self._heap)
                if self._current_priority is not None and self._current_priority > 0:
                    self._interrupt_current_playback()

            self._seq += 1
            heapq.heappush(
                self._heap,
                _SpeechJob(
                    priority=int(priority),
                    seq=self._seq,
                    text=clean_text,
                    language=lang,
                    created_at=now,
                ),
            )
            self._cond.notify_all()

    def play_proximity_beep(self, distance_norm: float) -> None:
        """
        Play a proximity audio cue whose pitch (440Hz..1250Hz) and cadence
        increase as `distance_norm` approaches 0.0 (hand nearing object).
        """
        if self._ptt_muted or not self._mixer_ready or not self.config.get_tuning_snapshot().beep_enabled:
            return

        d = max(0.0, min(1.0, float(distance_norm)))
        # Cadence: 0.90s when far (d=1.0) down to 0.14s when very close (d=0.0)
        interval_sec = 0.14 + 0.76 * d
        now = time.monotonic()
        if (now - self._last_beep_at) < interval_sec:
            return
        self._last_beep_at = now

        freq_hz = 440.0 + (1.0 - d) * 810.0  # 440 Hz .. 1250 Hz
        snd = self._build_tone(freq_hz=freq_hz, duration_sec=0.055, volume=0.28)
        if snd is not None and self._cue_channel is not None:
            self._cue_channel.play(snd)

    def play_touch_chime(self) -> None:
        if self._mixer_ready and self._snd_touch and self._cue_channel:
            self._cue_channel.play(self._snd_touch)

    def play_hazard_alarm(self) -> None:
        if self._mixer_ready and self._snd_hazard and self._cue_channel:
            self._cue_channel.play(self._snd_hazard)

    def play_confirm_cue(self) -> None:
        if self._mixer_ready and self._snd_confirm and self._cue_channel:
            self._cue_channel.play(self._snd_confirm)

    def is_speaking(self) -> bool:
        """Return True while TTS is actively speaking (used for echo suppression)."""
        with self._lock:
            return self._current_priority is not None

    def set_ptt_muted(self, muted: bool) -> None:
        """
        Immediately stop ongoing guidance TTS, flush queued P2 items, and
        suppress guidance/beeps while the user is holding Push-to-Talk.
        """
        with self._cond:
            self._ptt_muted = muted
            if muted:
                self._heap = [j for j in self._heap if j.priority < 2]
                heapq.heapify(self._heap)
                if self._current_priority is not None and self._current_priority > 0:
                    self._interrupt_current_playback()

    # ------------------------------------------------------------------
    # Worker Loop & TTS Engines
    # ------------------------------------------------------------------
    def _dispatch_loop(self) -> None:
        while not self._stop_event.is_set():
            with self._cond:
                while not self._heap and not self._stop_event.is_set():
                    self._cond.wait(timeout=0.25)
                if self._stop_event.is_set():
                    break
                job = heapq.heappop(self._heap)
                self._current_priority = job.priority
                self._barge_in_event.clear()

            if job.priority == 0:
                self.play_hazard_alarm()
            elif job.priority == 2:
                self._last_p2_spoken_text = job.text
                self._last_p2_spoken_at = time.monotonic()

            if self.on_spoken is not None:
                try:
                    self.on_spoken(job.text, job.priority)
                except Exception as exc:
                    logger.exception("on_spoken callback error: %s", exc)

            self._speak_blocking(job.text, job.language)

            with self._lock:
                self._current_priority = None

    def _interrupt_current_playback(self) -> None:
        self._barge_in_event.set()
        if self._mixer_ready:
            try:
                pygame.mixer.music.stop()
            except Exception:
                pass
        if self._pyttsx3_engine is not None:
            try:
                self._pyttsx3_engine.stop()
            except Exception:
                pass

    def _speak_blocking(self, text: str, language: LanguageCode) -> None:
        # Tier 1: edge-tts (natural Vietnamese/English voices + barge-in support)
        if self._mixer_ready and self._speak_edge_tts(text, language):
            return
        # Tier 2: Fast HTTP MP3 TTS (0.35s Vietnamese/English + local cache + barge-in)
        if self._mixer_ready and self._speak_gtts_http(text, language):
            return
        # Tier 3: 100% Offline fallback (Windows SAPI.SpVoice / pyttsx3)
        self._speak_pyttsx3(text)

    def _play_mp3_file(self, mp3_path: Path) -> None:
        if self._barge_in_event.is_set() or self._stop_event.is_set():
            return
        pygame.mixer.music.load(str(mp3_path))
        pygame.mixer.music.play()
        while pygame.mixer.music.get_busy():
            if self._barge_in_event.is_set() or self._stop_event.is_set():
                pygame.mixer.music.stop()
                break
            time.sleep(0.03)
        try:
            pygame.mixer.music.unload()
        except Exception:
            pass

    def _speak_gtts_http(self, text: str, language: LanguageCode) -> bool:
        """Fast (~0.35s) Vietnamese/English MP3 TTS with local disk cache."""
        try:
            cache_dir = Path(__file__).resolve().parent.parent / ".tts_cache"
            cache_dir.mkdir(parents=True, exist_ok=True)
            cache_key = hashlib.sha1(f"gtts|{language}|{text}".encode("utf-8")).hexdigest()[:20]
            mp3_path = cache_dir / f"{cache_key}.mp3"

            if not mp3_path.exists() or mp3_path.stat().st_size == 0:
                resp = requests.get(
                    "https://translate.googleapis.com/translate_tts",
                    params={
                        "ie": "UTF-8",
                        "client": "tw-ob",
                        "tl": language,
                        "q": text[:200],
                    },
                    headers={"User-Agent": "Mozilla/5.0"},
                    timeout=3.5,
                )
                if resp.status_code != 200 or len(resp.content) < 256:
                    return False
                fd, tmp_path = tempfile.mkstemp(prefix="airis_gtts_", suffix=".mp3", dir=str(cache_dir))
                os.close(fd)
                with open(tmp_path, "wb") as f:
                    f.write(resp.content)
                os.replace(tmp_path, mp3_path)

            self._play_mp3_file(mp3_path)
            return True
        except Exception as exc:
            logger.debug("HTTP TTS fallback unavailable (%r).", exc)
            return False

    def _speak_edge_tts(self, text: str, language: LanguageCode) -> bool:
        try:
            import edge_tts

            voice = (
                self.config.tts_voice_vi if language == "vi" else self.config.tts_voice_en
            )
            cache_dir = Path(__file__).resolve().parent.parent / ".tts_cache"
            cache_dir.mkdir(parents=True, exist_ok=True)
            cache_key = hashlib.sha1(f"{voice}|{text}".encode("utf-8")).hexdigest()[:20]
            mp3_path = cache_dir / f"{cache_key}.mp3"

            if not mp3_path.exists() or mp3_path.stat().st_size == 0:
                if time.monotonic() < self._edge_tts_cooldown_until:
                    return False
                fd, tmp_path = tempfile.mkstemp(prefix="airis_tts_", suffix=".mp3", dir=str(cache_dir))
                os.close(fd)
                try:
                    async def _synth() -> None:
                        comm = edge_tts.Communicate(text=text, voice=voice, rate="+10%")
                        await asyncio.wait_for(comm.save(tmp_path), timeout=8.0)

                    asyncio.run(_synth())
                    os.replace(tmp_path, mp3_path)
                except Exception:
                    if os.path.exists(tmp_path):
                        try:
                            os.remove(tmp_path)
                        except OSError:
                            pass
                    self._edge_tts_cooldown_until = time.monotonic() + 60.0
                    raise

            self._play_mp3_file(mp3_path)
            return True
        except Exception as exc:
            logger.warning("edge-tts unavailable (%r). Trying fallback TTS.", exc)
            return False

    def _speak_pyttsx3(self, text: str) -> None:
        # On Windows, direct SAPI.SpVoice via comtypes is far more reliable than
        # pyttsx3.runAndWait() inside a background thread (which silently stops on call #2+).
        if platform.system() == "Windows":
            try:
                import comtypes
                import comtypes.client

                comtypes.CoInitialize()
                try:
                    voice = comtypes.client.CreateObject("SAPI.SpVoice")
                    voice.Rate = 2  # Slightly brisk (-10..10)
                    # SVSFlagsAsync = 1; poll so P0 barge-in can purge immediately
                    voice.Speak(text, 1)
                    while not voice.WaitUntilDone(40):
                        if self._barge_in_event.is_set() or self._stop_event.is_set():
                            voice.Speak("", 2)  # SVSFPurgeBeforeSpeak
                            break
                finally:
                    comtypes.CoUninitialize()
                return
            except Exception as exc:
                logger.warning("Windows SAPI.SpVoice fallback failed: %s", exc)

        try:
            import pyttsx3

            engine = pyttsx3.init()
            engine.setProperty("rate", 185)
            engine.say(text)
            engine.runAndWait()
            engine.stop()
        except Exception as exc:
            logger.warning("pyttsx3 fallback failed: %s", exc)

    # ------------------------------------------------------------------
    # Procedural PCM Tone Synthesis (No External WAV Assets Required)
    # ------------------------------------------------------------------
    @staticmethod
    def _build_tone(
        freq_hz: float, duration_sec: float, volume: float = 0.35, sample_rate: int = 22050
    ) -> Optional[pygame.mixer.Sound]:
        try:
            n_samples = max(1, int(sample_rate * duration_sec))
            t = np.linspace(0.0, duration_sec, n_samples, endpoint=False)
            wave = np.sin(2.0 * np.pi * freq_hz * t)
            # Soft fade-in / fade-out envelope to avoid speaker clicks
            fade = min(int(0.008 * sample_rate), n_samples // 4)
            if fade > 1:
                wave[:fade] *= np.linspace(0.0, 1.0, fade)
                wave[-fade:] *= np.linspace(1.0, 0.0, fade)
            pcm = (wave * volume * 32767.0).astype(np.int16)
            return pygame.mixer.Sound(buffer=pcm.tobytes())
        except Exception:
            return None

    @classmethod
    def _build_two_tone(
        cls,
        f1: float,
        f2: float,
        d1: float,
        d2: float,
        volume: float = 0.4,
        sample_rate: int = 22050,
    ) -> Optional[pygame.mixer.Sound]:
        try:
            def _seg(freq: float, dur: float) -> np.ndarray:
                n = max(1, int(sample_rate * dur))
                t = np.linspace(0.0, dur, n, endpoint=False)
                w = np.sin(2.0 * np.pi * freq * t)
                fade = min(int(0.006 * sample_rate), n // 4)
                if fade > 1:
                    w[:fade] *= np.linspace(0.0, 1.0, fade)
                    w[-fade:] *= np.linspace(1.0, 0.0, fade)
                return w

            gap = np.zeros(int(sample_rate * 0.03), dtype=np.float64)
            combined = np.concatenate([_seg(f1, d1), gap, _seg(f2, d2)])
            pcm = (combined * volume * 32767.0).astype(np.int16)
            return pygame.mixer.Sound(buffer=pcm.tobytes())
        except Exception:
            return None
