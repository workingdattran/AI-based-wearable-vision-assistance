"""
Standalone test suite for Phase 3:
  - Module 3A: SceneDescriptionService (BLIP + Groq + Offline Fallback)
  - Module 3B: VoiceController (WebRTC VAD + Faster-Whisper + VI/EN Intent Parser)
  - Module 3C: AudioDispatcher (Priority Queue P0/P1/P2 + TTS + Proximity Beeps)

Usage (run from `airis-esp32/`):
  python -m backend.tests.test_phase3 --test intent
  python -m backend.tests.test_phase3 --test audio
  python -m backend.tests.test_phase3 --test scene
  python -m backend.tests.test_phase3 --test voice
"""

from __future__ import annotations

import argparse
import logging
import time

import cv2
import numpy as np

from backend.config import AirisSettings
from backend.services.audio_dispatcher import AudioDispatcher
from backend.services.scene_description import SceneDescriptionService
from backend.services.voice_controller import VoiceController, parse_voice_intent

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)


def test_intent_parser() -> None:
    samples = [
        "tìm giúp tôi chai nước",
        "find my cell phone",
        "mô tả cảnh phía trước",
        "what is ahead",
        "đổi camera sang webcam",
        "switch camera",
        "dừng lại",
        "có",
        "không",
        "cái cốc",
    ]
    print("=== Testing Bilingual VI/EN Intent Parser ===")
    for s in samples:
        ev = parse_voice_intent(s)
        if ev:
            print(f"  '{s}' -> intent={ev.intent}, entity={ev.entity}, conf={ev.confidence}")
        else:
            print(f"  '{s}' -> [UNMATCHED]")


def test_audio_dispatcher() -> None:
    print("=== Testing AudioDispatcher (P2 -> P0 Barge-in, P1 Chime, Proximity Beep) ===")
    audio = AudioDispatcher()
    audio.start()
    try:
        # 1. Proximity beep sweep (far -> close)
        print("1) Proximity beep sweep (distance_norm 0.9 -> 0.05)...")
        for dist in np.linspace(0.9, 0.05, 10):
            audio.play_proximity_beep(float(dist))
            time.sleep(0.28)

        # 2. P2 speech interrupted by P0 hazard barge-in
        print("2) Enqueue P2 guidance, then barge-in with P0 hazard after 1.2s...")
        audio.speak(
            "Di chuyển sang phải một chút, sau đó tiến tới phía trước để tìm chai nước.",
            priority=2,
            force=True,
        )
        time.sleep(1.2)
        audio.speak("Cảnh báo nguy hiểm phía trước, dừng lại ngay!", priority=0)
        time.sleep(3.5)

        # 3. P1 touch chime + confirmation
        print("3) Touch chime + P1 confirmation...")
        audio.play_touch_chime()
        audio.speak("Đã chạm vào chai nước!", priority=1)
        time.sleep(2.5)
    finally:
        audio.stop()


def test_scene_description() -> None:
    print("=== Testing SceneDescriptionService (BLIP + Groq / Offline Fallback) ===")
    cfg = AirisSettings()
    scene = SceneDescriptionService(config=cfg, lazy_load_blip=False)

    cap = cv2.VideoCapture(cfg.webcam_index)
    frame = None
    if cap.isOpened():
        for _ in range(5):
            ok, f = cap.read()
            if ok:
                frame = f
        cap.release()

    if frame is None:
        print("Webcam unavailable, using synthetic test frame.")
        frame = np.full((480, 640, 3), 180, dtype=np.uint8)

    out = scene.describe_frame(frame)
    print(f"  raw_caption   : {out.raw_caption}")
    print(f"  has_hazard    : {out.has_hazard} (priority=P{out.priority})")
    print(f"  used_fallback : {out.used_fallback}")
    print(f"  latency_ms    : {out.latency_ms:.1f} ms")
    print(f"  summary_text  : {out.summary_text}")


def test_voice_controller() -> None:
    print("=== Testing VoiceController (Speak into PC Mic; Ctrl+C to quit) ===")
    audio = AudioDispatcher()
    audio.start()

    def on_cmd(ev):
        print(f"  [COMMAND] intent={ev.intent} entity={ev.entity} transcript='{ev.transcript}'")
        audio.play_confirm_cue()
        audio.speak(f"Đã nhận lệnh {ev.intent}", priority=1)

    vc = VoiceController(on_command=on_cmd)
    vc.start()
    try:
        print("Listening... Try saying: 'tìm chai nước', 'mô tả cảnh', 'đổi camera', 'dừng lại'.")
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        vc.stop()
        audio.stop()


def main() -> None:
    parser = argparse.ArgumentParser(description="AIris Phase 3 Standalone Tests")
    parser.add_argument(
        "--test",
        choices=["intent", "audio", "scene", "voice"],
        default="intent",
        help="Which Phase 3 component to test",
    )
    args = parser.parse_args()

    if args.test == "intent":
        test_intent_parser()
    elif args.test == "audio":
        test_audio_dispatcher()
    elif args.test == "scene":
        test_scene_description()
    elif args.test == "voice":
        test_voice_controller()


if __name__ == "__main__":
    main()
