"""
Standalone test for Phase 1: LatestFrameBuffer + CameraService.

Usage (run from `airis-esp32/`):
  python -m backend.tests.test_camera --source webcam
  python -m backend.tests.test_camera --source esp32_s3 --ip 192.168.1.100
  python -m backend.tests.test_camera --source webcam --headless --seconds 5

Interactive hotkeys (GUI mode):
  [s]   Hot-swap between Webcam (user) and ESP32-S3 (away)
  [d]   Force ESP32-S3 -> QVGA (320x240)
  [v]   Force ESP32-S3 -> VGA  (640x480)
  [ESC] Quit
"""

from __future__ import annotations

import argparse
import logging
import time

import cv2

from backend.config import AirisSettings
from backend.core.frame_buffer import LatestFrameBuffer
from backend.services.camera_service import CameraService

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)


def main() -> None:
    parser = argparse.ArgumentParser(description="AIris Phase 1 CameraService Test")
    parser.add_argument(
        "--source", choices=["webcam", "esp32_s3"], default="webcam", help="Initial camera source"
    )
    parser.add_argument("--ip", default="192.168.1.100", help="ESP32-S3 IP address")
    parser.add_argument("--webcam-index", type=int, default=0, help="Webcam device index")
    parser.add_argument(
        "--headless",
        action="store_true",
        help="Run without OpenCV window (prints telemetry only)",
    )
    parser.add_argument(
        "--seconds",
        type=float,
        default=0.0,
        help="Auto-exit after N seconds (0 = run until ESC / Ctrl+C)",
    )
    args = parser.parse_args()

    cfg = AirisSettings(
        camera_source=args.source,
        esp32_ip=args.ip,
        webcam_index=args.webcam_index,
    )
    frame_buffer = LatestFrameBuffer()

    def on_watchdog(msg: str) -> None:
        print(f"\n[ALERT CALLBACK] Watchdog triggered: {msg}\n")

    cam = CameraService(
        frame_buffer=frame_buffer,
        config=cfg,
        on_watchdog_alert=on_watchdog,
    )
    cam.start()

    start_time = time.monotonic()
    last_frame_id = 0
    last_log_time = 0.0

    try:
        while True:
            if args.seconds > 0 and (time.monotonic() - start_time) >= args.seconds:
                break

            packet = frame_buffer.wait_for_new(last_frame_id, timeout=0.5)
            status = cam.get_status()

            if args.headless:
                now = time.monotonic()
                if now - last_log_time >= 1.0:
                    last_log_time = now
                    print(
                        f"source={status.source} facing={status.camera_facing} "
                        f"connected={status.connected} fps={status.fps:.1f} "
                        f"res={status.resolution} rx={status.frames_received} "
                        f"drop={status.frames_dropped} qvga={status.degraded_qvga} "
                        f"watchdog={status.watchdog_tripped}"
                    )
                if packet is not None:
                    last_frame_id = packet.frame_id
                continue

            if packet is not None:
                last_frame_id = packet.frame_id
                frame = packet.image_ref.copy()
                hud = (
                    f"{status.source.upper()} ({status.camera_facing}) | "
                    f"FPS: {status.fps:.1f} | {status.resolution[0]}x{status.resolution[1]} | "
                    f"Drop: {status.frames_dropped}"
                )
                cv2.rectangle(frame, (0, 0), (frame.shape[1], 34), (15, 23, 42), -1)
                cv2.putText(
                    frame,
                    hud,
                    (10, 23),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.55,
                    (56, 189, 248),
                    1,
                    cv2.LINE_AA,
                )
                cv2.imshow("AIris Phase 1 - Camera Test ([s] swap, [d] QVGA, [v] VGA, [ESC] quit)", frame)

            key = cv2.waitKey(1) & 0xFF
            if key == 27:  # ESC
                break
            elif key == ord("s"):
                new_status = cam.toggle_source()
                print(f"[HOT-SWAP] -> {new_status.source} (facing={new_status.camera_facing})")
            elif key == ord("d"):
                cam.set_esp32_resolution("qvga")
            elif key == ord("v"):
                cam.set_esp32_resolution("vga")

    except KeyboardInterrupt:
        pass
    finally:
        cam.stop()
        if not args.headless:
            cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
