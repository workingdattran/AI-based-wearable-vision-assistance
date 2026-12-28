"""
Real per-stage E2E latency & TTS cache benchmark on AIris-System/backend.
Measures:
  1. Per-frame stage breakdown (YOLO26s+BoT-SORT, MediaPipe Hands, Guidance+Draw, JPEG+Base64)
     on CUDA GPU (n=40, JPEG75) and CPU (n=15, JPEG90) at VGA 640x480.
  2. TTSService cold generation vs in-memory RAM cache hit latency (n=4 Vietnamese phrases).
Saves raw JSON log to benchmarks/e2e_benchmark.json.
"""

import asyncio
import base64
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np

BENCH_DIR = Path(__file__).resolve().parent
BACKEND_DIR = BENCH_DIR.parent / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from services.model_service import ModelService
from services.activity_guide_service import ActivityGuideService
from services.tts_service import TTSService
from utils.frame_utils import draw_guidance_on_frame

OUT_JSON = BENCH_DIR / "e2e_benchmark.json"


async def measure_device(
    ms: ModelService,
    ag: ActivityGuideService,
    frame: np.ndarray,
    device: str,
    n_frames: int,
    jpeg_q: int,
):
    ms.yolo_device = device
    yolo = ms.get_yolo_model()
    hands = ms.get_hand_model()
    # Warmup 3 frames
    for _ in range(3):
        yolo.track(frame, persist=True, conf=0.30, verbose=False, device=device, tracker="botsort.yaml")

    records = []
    for i in range(n_frames):
        t0 = time.perf_counter()
        yolo_res = yolo.track(frame, persist=True, conf=0.30, verbose=False, device=device, tracker="botsort.yaml")
        t1 = time.perf_counter()

        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        _ = hands.process(rgb)
        t2 = time.perf_counter()

        annotated = yolo_res[0].plot(line_width=2)
        annotated = draw_guidance_on_frame(annotated, ag.current_instruction, ag._cached_font)
        t3 = time.perf_counter()

        _, buf = cv2.imencode(".jpg", annotated, [cv2.IMWRITE_JPEG_QUALITY, jpeg_q])
        _ = base64.b64encode(buf.tobytes()).decode()
        t4 = time.perf_counter()

        records.append({
            "frame": i + 1,
            "yolo_ms": (t1 - t0) * 1000.0,
            "mediapipe_ms": (t2 - t1) * 1000.0,
            "draw_ms": (t3 - t2) * 1000.0,
            "encode_ms": (t4 - t3) * 1000.0,
            "e2e_ms": (t4 - t0) * 1000.0,
        })
    return records


async def main():
    ms = ModelService()
    await ms.initialize()
    ag = ActivityGuideService(ms)
    await ag.start_task("tìm chai nước")

    cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)
    ret, frame = cap.read() if cap.isOpened() else (False, None)
    cap.release()
    if ret and frame is not None:
        frame = cv2.resize(frame, (640, 480))
        source = "Real Webcam 640x480"
    else:
        frame = np.random.randint(40, 200, (480, 640, 3), dtype=np.uint8)
        source = "Synthetic 640x480"

    gpu_recs = await measure_device(ms, ag, frame, "cuda", n_frames=40, jpeg_q=75)
    cpu_recs = await measure_device(ms, ag, frame, "cpu", n_frames=15, jpeg_q=90)

    # Measure TTS cold vs RAM cache hit
    tts = TTSService()
    phrases = [
        "Di chuyển tay sang trái một chút",
        "Di chuyển tay sang phải một chút",
        "Đưa tay lên trên để tới chai nước",
        "Tay bạn đã chạm tới chai nước",
    ]
    tts_cold, tts_hit = [], []
    for p in phrases:
        t0 = time.perf_counter()
        _ = await tts.generate(p, "vi")
        tts_cold.append((time.perf_counter() - t0) * 1000.0)
        t1 = time.perf_counter()
        _ = await tts.generate(p, "vi")
        tts_hit.append((time.perf_counter() - t1) * 1000.0)

    data = json.loads(OUT_JSON.read_text(encoding="utf-8")) if OUT_JSON.exists() else {}
    data.update({
        "source": source,
        "gpu_name": "NVIDIA RTX A2000 Laptop GPU",
        "gpu_records": gpu_recs,
        "cpu_records": cpu_recs,
        "tts_cold_ms": tts_cold,
        "tts_hit_ms": tts_hit,
    })
    OUT_JSON.write_text(json.dumps(data, indent=2), encoding="utf-8")

    g_e2e = [r["e2e_ms"] for r in gpu_recs]
    c_e2e = [r["e2e_ms"] for r in cpu_recs]
    print(f"GPU_E2E (n={len(g_e2e)}): mean={np.mean(g_e2e):.1f} p50={np.percentile(g_e2e,50):.1f} p95={np.percentile(g_e2e,95):.1f} eq_FPS={1000/np.mean(g_e2e):.1f}")
    print(f"CPU_E2E (n={len(c_e2e)}): mean={np.mean(c_e2e):.1f} p50={np.percentile(c_e2e,50):.1f} p95={np.percentile(c_e2e,95):.1f} eq_FPS={1000/np.mean(c_e2e):.1f}")
    print(f"TTS_COLD_MEAN={np.mean(tts_cold):.1f} ms | TTS_HIT_MEAN={np.mean(tts_hit):.3f} ms")


if __name__ == "__main__":
    asyncio.run(main())
