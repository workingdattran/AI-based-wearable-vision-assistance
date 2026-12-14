"""
=====================================================================
FILE: backend/services/camera_service.py
OWNER: Thành viên 1 (ESP32-S3 CAM & Camera Pipeline)

INPUT CONTRACT:
    - Nguồn ESP32-S3 HTTP MJPEG (ESP32_STREAM_URL, camera_facing="away")
    - Nguồn Webcam Laptop (WEBCAM_INDEX, camera_facing="user", Flip X)
    - Nguồn Mock (synthetic 640x480 animated test stream khi chạy khung)

OUTPUT CONTRACT:
    - Ghi liên tục (image: np.ndarray BGR, packet: FramePacket) vào LatestFrameBuffer
    - Hỗ trợ Hot-swap nguồn camera không cần khởi động lại server
    - Watchdog 2.5s phát hiện mất luồng ESP32 và tự động reconnect / báo stale
=====================================================================
"""

from __future__ import annotations

import math
import threading
import time
from typing import Optional

import cv2
import numpy as np

from config import live_tuning, settings
from core.frame_buffer import LatestFrameBuffer
from schemas import CameraFacing, CameraSource, FramePacket


class CameraService:
    """Quản lý luồng hình ảnh từ ESP32-S3 CAM / Webcam / Mock vào LatestFrameBuffer."""

    def __init__(self, frame_buffer: LatestFrameBuffer) -> None:
        self.frame_buffer = frame_buffer
        self.source: CameraSource = CameraSource(settings.DEFAULT_CAMERA_SOURCE)
        self.stream_url: str = settings.ESP32_STREAM_URL
        self.webcam_index: int = settings.WEBCAM_INDEX
        self.camera_facing: CameraFacing = (
            CameraFacing.USER if self.source == CameraSource.WEBCAM else CameraFacing.AWAY
        )

        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._switch_lock = threading.Lock()
        self._cap: Optional[cv2.VideoCapture] = None
        self._frame_id: int = 0
        self._last_valid_frame_ts: float = time.time()
        self._connected: bool = True
        self._fps: float = 0.0

    # =====================================================================
    # [START - THÀNH VIÊN 1 CODE TẠI ĐÂY]
    # Hướng dẫn:
    #   1. Tối ưu mở luồng HTTP MJPEG từ ESP32-S3 (requests/urllib byte-stream
    #      hoặc cv2.VideoCapture với CAP_FFMPEG + buffer size = 1 để giảm trễ).
    #   2. Hoàn thiện cơ chế Watchdog 2.5s: khi quá live_tuning.watchdog_timeout_s
    #      không nhận được frame mới, set is_stale=True và tự reconnect ESP32.
    #   3. Khi source == WEBCAM và live_tuning.flip_x_webcam == True, thực hiện
    #      cv2.flip(frame, 1) và đặt camera_facing = CameraFacing.USER.
    # =====================================================================

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._capture_loop, name="CameraService", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._release_capture()

    def switch_source(
        self,
        source: CameraSource,
        stream_url: Optional[str] = None,
        webcam_index: Optional[int] = None,
    ) -> None:
        """Hot-swap giữa ESP32-S3 CAM, Webcam Laptop và Mock."""
        with self._switch_lock:
            self.source = source
            if stream_url:
                self.stream_url = stream_url
            if webcam_index is not None:
                self.webcam_index = webcam_index
            self.camera_facing = (
                CameraFacing.USER if source == CameraSource.WEBCAM else CameraFacing.AWAY
            )
            self._release_capture()
            self._last_valid_frame_ts = time.time()

    @property
    def is_connected(self) -> bool:
        return self._connected

    @property
    def current_fps(self) -> float:
        return self._fps

    def _release_capture(self) -> None:
        if self._cap is not None:
            try:
                self._cap.release()
            except Exception:
                pass
            self._cap = None

    def _open_capture_if_needed(self) -> bool:
        if self.source == CameraSource.MOCK:
            return True
        if self._cap is not None and self._cap.isOpened():
            return True

        target = self.stream_url if self.source == CameraSource.ESP32 else self.webcam_index
        cap = cv2.VideoCapture(target)
        if cap.isOpened():
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            self._cap = cap
            self._connected = True
            return True

        cap.release()
        self._connected = False
        return False

    def _generate_mock_frame(self, width: int = 640, height: int = 480) -> np.ndarray:
        """Tạo khung hình giả lập sinh động để chạy toàn hệ thống không cần phần cứng."""
        frame = np.full((height, width, 3), (22, 26, 36), dtype=np.uint8)
        t = time.time()

        # Vẽ lưới nền nhẹ
        for x in range(0, width, 64):
            cv2.line(frame, (x, 0), (x, height), (34, 40, 54), 1)
        for y in range(0, height, 64):
            cv2.line(frame, (0, y), (width, y), (34, 40, 54), 1)

        # Vật thể giả lập (chai nước) đứng yên ở giữa-phải
        cv2.rectangle(frame, (380, 170), (455, 330), (60, 170, 230), -1)
        cv2.rectangle(frame, (402, 148), (433, 170), (210, 235, 250), -1)
        cv2.putText(frame, "MOCK BOTTLE", (368, 355), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (190, 235, 255), 1)

        # Bàn tay giả lập chuyển động tiến dần về phía chai nước
        hand_x = int(190 + 130 * (0.5 + 0.5 * math.sin(t * 0.9)))
        hand_y = int(260 + 25 * math.cos(t * 1.1))
        cv2.circle(frame, (hand_x, hand_y), 32, (95, 195, 145), -1)
        cv2.putText(frame, "MOCK HAND", (hand_x - 45, hand_y + 52), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (160, 245, 200), 1)

        cv2.putText(
            frame,
            f"AIris MOCK STREAM | facing={self.camera_facing.value}",
            (16, 30),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.62,
            (220, 230, 245),
            1,
            cv2.LINE_AA,
        )
        return frame

    def _capture_loop(self) -> None:
        fps_counter = 0
        fps_window_start = time.time()

        while self._running:
            loop_start = time.time()
            with self._switch_lock:
                source = self.source
                facing = self.camera_facing

                frame: Optional[np.ndarray] = None
                if source == CameraSource.MOCK:
                    frame = self._generate_mock_frame()
                    self._connected = True
                else:
                    if self._open_capture_if_needed() and self._cap is not None:
                        ok, captured = self._cap.read()
                        if ok and captured is not None:
                            frame = captured
                            if source == CameraSource.WEBCAM and live_tuning.flip_x_webcam:
                                frame = cv2.flip(frame, 1)
                            self._connected = True
                        else:
                            # Watchdog 2.5s: mất frame thì giải phóng để reconnect
                            if time.time() - self._last_valid_frame_ts > live_tuning.watchdog_timeout_s:
                                self._connected = False
                                self._release_capture()

            now = time.time()
            if frame is not None:
                self._frame_id += 1
                self._last_valid_frame_ts = now
                fps_counter += 1
                elapsed = now - fps_window_start
                if elapsed >= 1.0:
                    self._fps = fps_counter / elapsed
                    fps_counter = 0
                    fps_window_start = now

                h, w = frame.shape[:2]
                packet = FramePacket(
                    frame_id=self._frame_id,
                    timestamp=now,
                    width=w,
                    height=h,
                    source=source,
                    camera_facing=facing,
                    fps=round(self._fps, 1),
                    is_stale=False,
                )
                self.frame_buffer.put(frame, packet)
            else:
                # Fallback khung đen cảnh báo Watchdog khi ESP32/Webcam mất tín hiệu
                stale_sec = now - self._last_valid_frame_ts
                if stale_sec > live_tuning.watchdog_timeout_s:
                    blank = np.zeros((480, 640, 3), dtype=np.uint8)
                    cv2.putText(
                        blank,
                        f"CAMERA DISCONNECTED ({source.value}) - RECONNECTING...",
                        (40, 240),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.65,
                        (60, 80, 255),
                        2,
                    )
                    packet = FramePacket(
                        frame_id=self._frame_id,
                        timestamp=now,
                        width=640,
                        height=480,
                        source=source,
                        camera_facing=facing,
                        fps=0.0,
                        is_stale=True,
                    )
                    self.frame_buffer.put(blank, packet)

            # Giữ nhịp ~25 FPS ở Mock mode để không đốt CPU
            if source == CameraSource.MOCK:
                sleep_time = max(0.0, (1.0 / 25.0) - (time.time() - loop_start))
                time.sleep(sleep_time)
            elif frame is None:
                time.sleep(0.1)

    # [END - THÀNH VIÊN 1 CODE TẠI ĐÂY]
