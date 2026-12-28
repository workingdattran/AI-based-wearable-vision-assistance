"""
Measure real live E2E latency from ESP32-S3 CAM (http://<ESP32_IP>:80/stream)
through 90-deg rotation -> YOLO26s+BoT-SORT (CUDA GPU) -> MediaPipe Hands ->
draw_guidance -> JPEG75 + Base64 (n=40 frames), plus raw MJPEG stream FPS (n=30).
Appends ESP32-S3 results into benchmarks/e2e_benchmark.json.

Usage:
  python benchmarks/run_esp32_benchmark.py [ESP32_IP]
"""

import asyncio
import base64
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

import cv2
import numpy as np

BENCH_DIR = Path(__file__).resolve().parent
BACKEND_DIR = BENCH_DIR.parent / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from services.model_service import ModelService
from services.activity_guide_service import ActivityGuideService
from utils.frame_utils import draw_guidance_on_frame

ESP32_IP = sys.argv[1] if len(sys.argv) > 1 else os.getenv("ESP32_IP", "192.168.0.107")
STREAM_URL = f"http://{ESP32_IP}:80/stream"
STATUS_URL = f"http://{ESP32_IP}:81/status"
OUT_JSON = BENCH_DIR / "e2e_benchmark.json"


def iter_mjpeg_frames(url: str, max_frames: int):
    """Read raw MJPEG multipart frames directly over HTTP so we measure exact network transfer + JPEG decode time."""
    req = urllib.request.urlopen(url, timeout=8)
    buf = bytearray()
    count = 0
    t_frame_start = time.perf_counter()
    while count < max_frames:
        chunk = req.read(4096)
        if not chunk:
            break
        buf.extend(chunk)
        while True:
            soi = buf.find(b"\xff\xd8")
            if soi == -1:
                if len(buf) > 65536:
                    buf.clear()
                break
            eoi = buf.find(b"\xff\xd9", soi + 2)
            if eoi == -1:
                break
            jpg_bytes = bytes(buf[soi : eoi + 2])
            del buf[: eoi + 2]
            t_recv = time.perf_counter()
            arr = np.frombuffer(jpg_bytes, dtype=np.uint8)
            frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            if frame is not None:
                frame = cv2.rotate(frame, cv2.ROTATE_90_CLOCKWISE)
                t_dec = time.perf_counter()
                yield frame, (t_recv - t_frame_start) * 1000.0, (t_dec - t_recv) * 1000.0, len(jpg_bytes)
                count += 1
                t_frame_start = time.perf_counter()
                if count >= max_frames:
                    break
    req.close()


async def main():
    with urllib.request.urlopen(STATUS_URL, timeout=4) as r:
        status = json.loads(r.read().decode())
    print("ESP32_STATUS:", status)

    # 1. Measure raw ESP32-S3 stream throughput (30 frames, no AI)
    t_raw0 = time.perf_counter()
    raw_sizes = []
    raw_count = 0
    for _, _, _, sz in iter_mjpeg_frames(STREAM_URL, 35):
        raw_count += 1
        if raw_count > 5:  # skip first 5 warmup
            raw_sizes.append(sz)
            if raw_count == 6:
                t_raw0 = time.perf_counter()
    raw_dur = time.perf_counter() - t_raw0
    raw_fps = (len(raw_sizes) - 1) / raw_dur if raw_dur > 0 else 0.0
    avg_kb = float(np.mean(raw_sizes)) / 1024.0
    print(f"ESP32_RAW_STREAM (n={len(raw_sizes)}): {raw_fps:.2f} FPS | avg_jpeg={avg_kb:.1f} KB")

    # 2. Measure full E2E pipeline on ESP32-S3 frames (n=40 after 5 warmup)
    ms = ModelService()
    await ms.initialize()
    ag = ActivityGuideService(ms)
    await ag.start_task("tìm chai nước")
    yolo = ms.get_yolo_model()
    hands = ms.get_hand_model()
    device = ms.get_yolo_device()

    records = []
    idx = 0
    for frame, net_ms, dec_ms, sz in iter_mjpeg_frames(STREAM_URL, 45):
        idx += 1
        t0 = time.perf_counter()
        yolo_res = yolo.track(frame, persist=True, conf=0.30, verbose=False, device=device, tracker="botsort.yaml")
        t1 = time.perf_counter()
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        _ = hands.process(rgb)
        t2 = time.perf_counter()
        annotated = yolo_res[0].plot(line_width=2)
        annotated = draw_guidance_on_frame(annotated, ag.current_instruction, ag._cached_font)
        t3 = time.perf_counter()
        _, enc_buf = cv2.imencode(".jpg", annotated, [cv2.IMWRITE_JPEG_QUALITY, 75])
        _ = base64.b64encode(enc_buf.tobytes()).decode()
        t4 = time.perf_counter()

        if idx > 5:
            ai_proc_ms = (t4 - t0) * 1000.0
            records.append({
                "frame": idx - 5,
                "net_ms": net_ms,
                "decode_rot_ms": dec_ms,
                "yolo_ms": (t1 - t0) * 1000.0,
                "mediapipe_ms": (t2 - t1) * 1000.0,
                "draw_ms": (t3 - t2) * 1000.0,
                "encode_ms": (t4 - t3) * 1000.0,
                "ai_only_ms": ai_proc_ms,
                "e2e_ms": net_ms + dec_ms + ai_proc_ms,
                "jpeg_kb": sz / 1024.0,
            })

    data = json.loads(OUT_JSON.read_text(encoding="utf-8")) if OUT_JSON.exists() else {}
    data["esp32_status"] = status
    data["esp32_raw_fps"] = round(raw_fps, 2)
    data["esp32_avg_jpeg_kb"] = round(avg_kb, 1)
    data["esp32_records"] = records
    OUT_JSON.write_text(json.dumps(data, indent=2), encoding="utf-8")

    e2e = [r["e2e_ms"] for r in records]
    net = [r["net_ms"] + r["decode_rot_ms"] for r in records]
    ai = [r["ai_only_ms"] for r in records]
    print(f"ESP32_E2E (n={len(records)}): mean={np.mean(e2e):.1f} p50={np.percentile(e2e,50):.1f} p95={np.percentile(e2e,95):.1f} max={np.max(e2e):.1f} eq_FPS={1000/np.mean(e2e):.1f}")
    print(f"  WiFi+Decode+Rot90: mean={np.mean(net):.1f} ms | AI+Draw+Enc: mean={np.mean(ai):.1f} ms")


if __name__ == "__main__":
    asyncio.run(main())
