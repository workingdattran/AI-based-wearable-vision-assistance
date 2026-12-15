"""
Standalone test for Phase 2: ActiveGuidanceService on Webcam or ESP32-S3.

Usage (run from `airis-esp32/`):
  python -m backend.tests.test_active_guidance --target "chai nước"
  python -m backend.tests.test_active_guidance --target "cell phone" --lang en
  python -m backend.tests.test_active_guidance --source esp32_s3 --ip 192.168.1.100 --target "cốc"

Interactive hotkeys:
  [e]   Toggle EMA smoothing ON/OFF
  [l]   Switch language VI <-> EN
  [1]   Target: chai nước (bottle)
  [2]   Target: cốc (cup)
  [3]   Target: điện thoại (cell phone)
  [4]   Target: sách (book)
  [ESC] Quit
"""

from __future__ import annotations

import argparse
import logging
import time

import cv2

from backend.config import AirisSettings
from backend.core.frame_buffer import LatestFrameBuffer
from backend.services.active_guidance import ActiveGuidanceService
from backend.services.camera_service import CameraService

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

# MediaPipe Hands skeleton connections for visual debugging
_HAND_CONNECTIONS = [
    (0, 1), (1, 2), (2, 3), (3, 4),
    (0, 5), (5, 6), (6, 7), (7, 8),
    (5, 9), (9, 10), (10, 11), (11, 12),
    (9, 13), (13, 14), (14, 15), (15, 16),
    (13, 17), (17, 18), (18, 19), (19, 20),
    (0, 17),
]


def _draw_overlay(frame, out, model_name: str, proc_fps: float) -> None:
    h, w = frame.shape[:2]

    # Object BBox
    if out.bbox_object:
        x1, y1, x2, y2 = [int(v) for v in out.bbox_object]
        color = (0, 215, 255) if out.touched else (34, 197, 94)
        cv2.rectangle(frame, (x1, y1), (x2, y2), color, 3 if out.touched else 2)
        cv2.putText(
            frame,
            f"TARGET: {out.target}" + (" [TOUCHED!]" if out.touched else ""),
            (x1, max(20, y1 - 8)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            color,
            2,
            cv2.LINE_AA,
        )

    # Hand BBox & 21-point skeleton
    if out.bbox_hand:
        hx1, hy1, hx2, hy2 = [int(v) for v in out.bbox_hand]
        cv2.rectangle(frame, (hx1, hy1), (hx2, hy2), (248, 189, 56), 2)
        cv2.putText(
            frame,
            "HAND",
            (hx1, max(20, hy1 - 8)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            (248, 189, 56),
            2,
            cv2.LINE_AA,
        )

    if out.hand_landmarks and len(out.hand_landmarks) == 21:
        for a, b in _HAND_CONNECTIONS:
            pt1 = (int(out.hand_landmarks[a][0]), int(out.hand_landmarks[a][1]))
            pt2 = (int(out.hand_landmarks[b][0]), int(out.hand_landmarks[b][1]))
            cv2.line(frame, pt1, pt2, (255, 220, 120), 1, cv2.LINE_AA)
        for pt in out.hand_landmarks:
            cv2.circle(frame, (int(pt[0]), int(pt[1])), 3, (56, 189, 248), -1)

    # Vector from hand center to object center
    if out.bbox_object and out.bbox_hand:
        ocx = int((out.bbox_object[0] + out.bbox_object[2]) * 0.5)
        ocy = int((out.bbox_object[1] + out.bbox_object[3]) * 0.5)
        hcx = int((out.bbox_hand[0] + out.bbox_hand[2]) * 0.5)
        hcy = int((out.bbox_hand[1] + out.bbox_hand[3]) * 0.5)
        cv2.arrowedLine(frame, (hcx, hcy), (ocx, ocy), (0, 255, 255), 2, tipLength=0.15)

    # Top HUD bar
    d = out.direction_3d
    hud_top = (
        f"Model: {model_name} | FPS: {proc_fps:.1f} | "
        f"EMA: {'ON' if out.ema_enabled else 'OFF'} | "
        f"Dir: X={d.x} Y={d.y} Z={d.z} | Dist: {out.distance_norm:.2f}"
    )
    cv2.rectangle(frame, (0, 0), (w, 32), (15, 23, 42), -1)
    cv2.putText(
        frame, hud_top, (8, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (226, 232, 240), 1, cv2.LINE_AA
    )

    # Bottom spoken guidance bar (ASCII-safe preview; full UTF-8 printed to console)
    cv2.rectangle(frame, (0, h - 32), (w, h), (15, 23, 42), -1)
    status_line = f"P{out.priority} | Target={out.target} | Touched={out.touched}"
    cv2.putText(
        frame, status_line, (8, h - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.52, (56, 189, 248), 1, cv2.LINE_AA
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="AIris Phase 2 Active Guidance Test")
    parser.add_argument("--source", choices=["webcam", "esp32_s3"], default="webcam")
    parser.add_argument("--ip", default="192.168.1.100")
    parser.add_argument("--target", default="chai nước", help="Target object (VI or EN)")
    parser.add_argument("--lang", choices=["vi", "en"], default="vi")
    parser.add_argument("--no-ema", action="store_true", help="Start with EMA disabled")
    args = parser.parse_args()

    cfg = AirisSettings(camera_source=args.source, esp32_ip=args.ip)
    cfg.update_tuning({"language": args.lang})

    frame_buffer = LatestFrameBuffer()
    cam = CameraService(frame_buffer=frame_buffer, config=cfg)
    guidance = ActiveGuidanceService(config=cfg, use_ema=not args.no_ema)
    guidance.reset_state(args.target)

    cam.start()
    current_target = args.target
    last_frame_id = 0
    last_spoken = ""
    last_print_ts = 0.0
    t_prev = time.monotonic()
    proc_fps = 0.0

    print(
        f"[TEST] ActiveGuidance started | model={guidance.active_model_name} | "
        f"target='{current_target}' | EMA={'ON' if guidance.use_ema else 'OFF'}"
    )

    try:
        while True:
            packet = frame_buffer.wait_for_new(last_frame_id, timeout=0.5)
            if packet is None:
                continue
            last_frame_id = packet.frame_id

            t0 = time.monotonic()
            out = guidance.process_frame(packet, target=current_target)
            dt = max(1e-4, time.monotonic() - t_prev)
            t_prev = time.monotonic()
            proc_fps = 0.85 * proc_fps + 0.15 * (1.0 / dt) if proc_fps > 0 else (1.0 / dt)

            now = time.monotonic()
            if out.spoken_text != last_spoken or (now - last_print_ts) >= 2.0:
                last_spoken = out.spoken_text
                last_print_ts = now
                print(
                    f"[P{out.priority}] ({(time.monotonic() - t0)*1000:.1f}ms) "
                    f"dir=({out.direction_3d.x},{out.direction_3d.y},{out.direction_3d.z}) "
                    f"dist={out.distance_norm:.2f} touched={out.touched} -> {out.spoken_text}"
                )

            vis = packet.image_ref.copy()
            _draw_overlay(vis, out, guidance.active_model_name, proc_fps)
            cv2.imshow(
                "AIris Phase 2 - Active Guidance ([e] EMA, [l] VI/EN, [1-4] Target, [ESC] Quit)",
                vis,
            )

            key = cv2.waitKey(1) & 0xFF
            if key == 27:
                break
            elif key == ord("e"):
                guidance.use_ema = not guidance.use_ema
                print(f"[TOGGLE] EMA -> {'ON' if guidance.use_ema else 'OFF'}")
            elif key == ord("l"):
                new_lang = "en" if cfg.get_tuning_snapshot().language == "vi" else "vi"
                cfg.update_tuning({"language": new_lang})
                print(f"[TOGGLE] Language -> {new_lang}")
            elif key == ord("1"):
                current_target = "chai nước"
                guidance.reset_state(current_target)
            elif key == ord("2"):
                current_target = "cốc"
                guidance.reset_state(current_target)
            elif key == ord("3"):
                current_target = "điện thoại"
                guidance.reset_state(current_target)
            elif key == ord("4"):
                current_target = "sách"
                guidance.reset_state(current_target)
    except KeyboardInterrupt:
        pass
    finally:
        cam.stop()
        guidance.close()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
