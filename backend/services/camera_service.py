"""
Module 1: CameraService (ESP32-S3 CAM HTTP MJPEG + Laptop Webcam Hot-Swap).

Features:
- Zero-lag Drop-Oldest ingestion into LatestFrameBuffer (size = 1).
- Direct HTTP MJPEG stream parser for ESP32-S3 CAM (no FFmpeg buffer bloat,
  deterministic 2.5s read timeout).
- Hot-swap between `esp32_s3` (camera_facing="away") and `webcam`
  (camera_facing="user") at runtime without restarting the server.
- Automatic X-axis mirror flip when `camera_facing == "user"`.
- Watchdog (2.5s): triggers audio/status alert callback and background reconnect
  if ESP32-S3 stops delivering frames.
- Auto-Degrade: if ESP32-S3 FPS stays below 10 FPS for 3.0s continuously,
  automatically calls `/control?res=qvga` to drop from VGA (640x480) to QVGA (320x240).
"""

from __future__ import annotations

import logging
import platform
import threading
import time
from collections import deque
from typing import Callable, Deque, Optional, Tuple

import cv2
import numpy as np
import requests

from backend.config import AirisSettings, settings as global_settings
from backend.core.frame_buffer import LatestFrameBuffer
from backend.schemas import CameraFacing, CameraSource, CameraStatus, FramePacket

logger = logging.getLogger("airis.camera")

# JPEG markers for MJPEG stream parsing
_JPEG_SOI = b"\xff\xd8"
_JPEG_EOI = b"\xff\xd9"


class CameraService:
    """Manages continuous frame acquisition from ESP32-S3 CAM or PC Webcam."""

    def __init__(
        self,
        frame_buffer: LatestFrameBuffer,
        config: AirisSettings = global_settings,
        on_watchdog_alert: Optional[Callable[[str], None]] = None,
        on_status_change: Optional[Callable[[CameraStatus], None]] = None,
        flip_user_facing: bool = True,
    ) -> None:
        self.buffer = frame_buffer
        self.config = config
        self.on_watchdog_alert = on_watchdog_alert
        self.on_status_change = on_status_change
        self.flip_user_facing = flip_user_facing

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._switch_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

        self._source: CameraSource = config.camera_source
        self._camera_facing: CameraFacing = config.default_facing_for(self._source)
        self._esp32_ip: str = config.esp32_ip
        self._webcam_index: int = config.webcam_index

        # Telemetry
        self._frame_id: int = 0
        self._connected: bool = False
        self._resolution: Tuple[int, int] = (640, 480)
        self._fps_timestamps: Deque[float] = deque(maxlen=60)
        self._fps: float = 0.0
        self._degraded_qvga: bool = False
        self._low_fps_since: Optional[float] = None
        self._watchdog_tripped: bool = False
        self._last_error: Optional[str] = None
        self._last_frame_monotonic: float = 0.0

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def start(self) -> None:
        """Start the background capture thread."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._switch_event.clear()
            self._thread = threading.Thread(
                target=self._capture_loop, name="AirisCameraThread", daemon=True
            )
            self._thread.start()
            logger.info(
                "CameraService started (source=%s, facing=%s)",
                self._source,
                self._camera_facing,
            )

    def stop(self) -> None:
        """Stop the background capture thread cleanly."""
        self._stop_event.set()
        self._switch_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=4.0)
        self._connected = False
        logger.info("CameraService stopped.")

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    # ------------------------------------------------------------------
    # Hot-Swap & Controls
    # ------------------------------------------------------------------
    def switch_source(
        self,
        source: CameraSource,
        esp32_ip: Optional[str] = None,
        camera_facing: Optional[CameraFacing] = None,
    ) -> CameraStatus:
        """
        Hot-swap camera source at runtime without restarting the server.
        Automatically updates `camera_facing` (`away` for ESP32-S3, `user` for webcam)
        unless explicitly provided.
        """
        with self._lock:
            self._source = source
            self.config.camera_source = source
            if esp32_ip:
                self._esp32_ip = esp32_ip.strip()
                self.config.esp32_ip = self._esp32_ip
            self._camera_facing = (
                camera_facing
                if camera_facing is not None
                else self.config.default_facing_for(source)
            )
            self._degraded_qvga = False
            self._low_fps_since = None
            self._watchdog_tripped = False
            self._last_error = None
            self._fps_timestamps.clear()
            self._fps = 0.0
            self._switch_event.set()

        logger.info(
            "Camera hot-swap requested -> source=%s, facing=%s, esp32_ip=%s",
            self._source,
            self._camera_facing,
            self._esp32_ip,
        )
        return self.get_status()

    def toggle_source(self) -> CameraStatus:
        """Toggle between `esp32_s3` and `webcam`."""
        next_source: CameraSource = "webcam" if self._source == "esp32_s3" else "esp32_s3"
        return self.switch_source(next_source)

    def set_esp32_resolution(self, mode: str) -> bool:
        """
        Send `/control?res=qvga` or `/control?res=vga` to ESP32-S3 CAM.
        Returns True if acknowledged with HTTP 200.
        """
        mode_clean = mode.lower().strip()
        if mode_clean not in ("qvga", "vga"):
            raise ValueError("ESP32 resolution mode must be 'qvga' or 'vga'")

        url = (
            f"http://{self._esp32_ip}:{self.config.esp32_control_port}"
            f"/control?res={mode_clean}"
        )
        try:
            resp = requests.get(url, timeout=self.config.esp32_control_timeout_sec)
            if resp.status_code == 200:
                with self._lock:
                    self._degraded_qvga = mode_clean == "qvga"
                    self._low_fps_since = None
                logger.info("ESP32-S3 resolution switched to %s (%s)", mode_clean.upper(), url)
                return True
            logger.warning("ESP32-S3 /control returned HTTP %s", resp.status_code)
            return False
        except requests.RequestException as exc:
            logger.warning("Failed to call ESP32-S3 /control (%s): %s", url, exc)
            return False

    def set_esp32_sensor_param(self, var: str, val: int) -> bool:
        """
        Adjust OV3660 / OV2640 sensor parameter at runtime via `/control?var=<var>&val=<val>`
        (e.g. `vflip`, `hmirror`, `quality`, `brightness`).
        """
        url = (
            f"http://{self._esp32_ip}:{self.config.esp32_control_port}"
            f"/control?var={var}&val={int(val)}"
        )
        try:
            resp = requests.get(url, timeout=self.config.esp32_control_timeout_sec)
            return resp.status_code == 200
        except requests.RequestException as exc:
            logger.warning("Failed to set ESP32 sensor param (%s): %s", url, exc)
            return False

    def get_status(self) -> CameraStatus:
        stats = self.buffer.get_stats()
        with self._lock:
            return CameraStatus(
                source=self._source,
                camera_facing=self._camera_facing,
                connected=self._connected,
                fps=round(self._fps, 1),
                resolution=self._resolution,
                degraded_qvga=self._degraded_qvga,
                frames_received=stats["frames_received"],
                frames_dropped=stats["frames_dropped"],
                watchdog_tripped=self._watchdog_tripped,
                esp32_ip=self._esp32_ip,
                last_error=self._last_error,
            )

    # ------------------------------------------------------------------
    # Internal Capture Loop
    # ------------------------------------------------------------------
    def _capture_loop(self) -> None:
        while not self._stop_event.is_set():
            self._switch_event.clear()
            with self._lock:
                active_source = self._source

            if active_source == "esp32_s3":
                self._run_esp32_stream()
            else:
                self._run_webcam_stream()

            if not self._stop_event.is_set() and not self._switch_event.is_set():
                time.sleep(self.config.reconnect_backoff_sec)

    def _run_webcam_stream(self) -> None:
        index = self._webcam_index
        cap = self._open_webcam(index)
        if cap is None or not cap.isOpened():
            self._set_disconnected(f"Cannot open webcam index {index}")
            return

        self._set_connected()
        try:
            while not self._stop_event.is_set() and not self._switch_event.is_set():
                ok, frame = cap.read()
                if not ok or frame is None:
                    self._set_disconnected("Webcam read failed")
                    break
                self._ingest_frame(frame, source="webcam")
        finally:
            cap.release()
            with self._lock:
                self._connected = False

    def _open_webcam(self, index: int) -> Optional[cv2.VideoCapture]:
        # Prefer DirectShow on Windows for lower latency and faster open/close
        if platform.system() == "Windows":
            cap = cv2.VideoCapture(index, cv2.CAP_DSHOW)
            if not cap.isOpened():
                cap.release()
                cap = cv2.VideoCapture(index)
        else:
            cap = cv2.VideoCapture(index)

        if not cap.isOpened():
            return None

        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.config.webcam_width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.config.webcam_height)
        cap.set(cv2.CAP_PROP_FPS, self.config.webcam_fps)
        return cap

    def _run_esp32_stream(self) -> None:
        stream_url = f"http://{self._esp32_ip}:{self.config.esp32_stream_port}/stream"
        watchdog_sec = self.config.watchdog_timeout_sec
        logger.info("Connecting to ESP32-S3 MJPEG stream: %s", stream_url)

        session = requests.Session()
        resp: Optional[requests.Response] = None
        try:
            resp = session.get(
                stream_url,
                stream=True,
                timeout=(3.0, watchdog_sec),
                headers={"Connection": "keep-alive"},
            )
            if resp.status_code != 200:
                self._handle_watchdog_or_error(
                    f"ESP32-S3 HTTP {resp.status_code} at {stream_url}"
                )
                return

            self._set_connected()
            raw_buf = bytearray()
            self._last_frame_monotonic = time.monotonic()

            for chunk in resp.iter_content(chunk_size=4096):
                if self._stop_event.is_set() or self._switch_event.is_set():
                    break

                if not chunk:
                    if time.monotonic() - self._last_frame_monotonic > watchdog_sec:
                        self._handle_watchdog_or_error(
                            f"ESP32-S3 watchdog timeout ({watchdog_sec:.1f}s without frames)"
                        )
                        break
                    continue

                raw_buf.extend(chunk)

                # Prevent unbounded memory growth on corrupted stream
                if len(raw_buf) > 512_000:
                    del raw_buf[:-65_536]

                # Extract all complete JPEG frames; keep only the newest if multiple arrived
                latest_jpeg: Optional[bytes] = None
                while True:
                    soi = raw_buf.find(_JPEG_SOI)
                    if soi == -1:
                        raw_buf.clear()
                        break
                    eoi = raw_buf.find(_JPEG_EOI, soi + 2)
                    if eoi == -1:
                        if soi > 0:
                            del raw_buf[:soi]
                        break
                    latest_jpeg = bytes(raw_buf[soi : eoi + 2])
                    del raw_buf[: eoi + 2]

                if latest_jpeg is not None:
                    arr = np.frombuffer(latest_jpeg, dtype=np.uint8)
                    frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
                    if frame is not None:
                        self._ingest_frame(frame, source="esp32_s3")
                        self._check_auto_degrade()
                else:
                    if time.monotonic() - self._last_frame_monotonic > watchdog_sec:
                        self._handle_watchdog_or_error(
                            f"ESP32-S3 watchdog timeout ({watchdog_sec:.1f}s without complete JPEG)"
                        )
                        break

        except requests.Timeout:
            self._handle_watchdog_or_error(
                f"ESP32-S3 stream timeout (>{watchdog_sec:.1f}s). Reconnecting..."
            )
        except requests.RequestException as exc:
            self._handle_watchdog_or_error(f"ESP32-S3 stream error: {exc}")
        finally:
            if resp is not None:
                try:
                    resp.close()
                except Exception:
                    pass
            session.close()
            with self._lock:
                self._connected = False

    # ------------------------------------------------------------------
    # Frame Ingestion, Watchdog & Auto-Degrade Helpers
    # ------------------------------------------------------------------
    def _ingest_frame(self, frame: np.ndarray, source: CameraSource) -> None:
        now_mono = time.monotonic()
        with self._lock:
            facing = self._camera_facing
            if self.flip_user_facing and facing == "user":
                frame = cv2.flip(frame, 1)

            h, w = frame.shape[:2]
            self._resolution = (w, h)
            self._frame_id += 1
            frame_id = self._frame_id
            self._last_frame_monotonic = now_mono
            self._watchdog_tripped = False
            self._last_error = None

            # Update rolling FPS (1-second sliding window)
            self._fps_timestamps.append(now_mono)
            cutoff = now_mono - 1.0
            while self._fps_timestamps and self._fps_timestamps[0] < cutoff:
                self._fps_timestamps.popleft()
            self._fps = float(len(self._fps_timestamps))

        packet = FramePacket(
            frame_id=frame_id,
            timestamp_ms=int(time.time() * 1000),
            source=source,
            camera_facing=facing,
            resolution=(w, h),
            image_ref=frame,
        )
        self.buffer.put(packet)

    def _check_auto_degrade(self) -> None:
        """
        If ESP32-S3 FPS stays below `auto_degrade_fps_threshold` (10 FPS) for
        `auto_degrade_duration_sec` (3.0s), drop resolution to QVGA in background.
        """
        now_mono = time.monotonic()
        should_degrade = False

        with self._lock:
            if self._source != "esp32_s3" or self._degraded_qvga:
                return
            # Wait until we have at least 1s of samples
            if self._fps < self.config.auto_degrade_fps_threshold:
                if self._low_fps_since is None:
                    self._low_fps_since = now_mono
                elif (now_mono - self._low_fps_since) >= self.config.auto_degrade_duration_sec:
                    should_degrade = True
                    self._degraded_qvga = True  # Prevent duplicate triggers
            else:
                self._low_fps_since = None

        if should_degrade:
            logger.warning(
                "ESP32-S3 FPS < %.1f for %.1fs -> Auto-degrading to QVGA (320x240)",
                self.config.auto_degrade_fps_threshold,
                self.config.auto_degrade_duration_sec,
            )
            threading.Thread(
                target=self.set_esp32_resolution,
                args=("qvga",),
                name="AirisAutoDegrade",
                daemon=True,
            ).start()

    def _set_connected(self) -> None:
        with self._lock:
            self._connected = True
            self._watchdog_tripped = False
            self._last_error = None
            self._low_fps_since = None
        if self.on_status_change:
            self.on_status_change(self.get_status())

    def _set_disconnected(self, error_msg: str) -> None:
        with self._lock:
            self._connected = False
            self._last_error = error_msg
        logger.warning(error_msg)
        if self.on_status_change:
            self.on_status_change(self.get_status())

    def _handle_watchdog_or_error(self, error_msg: str) -> None:
        already_tripped = False
        with self._lock:
            already_tripped = self._watchdog_tripped
            self._connected = False
            self._watchdog_tripped = True
            self._last_error = error_msg
        logger.warning("WATCHDOG: %s", error_msg)

        if not already_tripped and self.on_watchdog_alert is not None:
            try:
                self.on_watchdog_alert(error_msg)
            except Exception as exc:
                logger.exception("Watchdog alert callback failed: %s", exc)

        if self.on_status_change:
            self.on_status_change(self.get_status())
