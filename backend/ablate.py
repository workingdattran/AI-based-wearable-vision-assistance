"""
=====================================================================
FILE: backend/ablate.py
OWNER: Thành viên 4 (State Machine, Benchmarking & Frontend Integration)

INPUT CONTRACT:
    - Chạy trực tiếp bằng CLI: `python ablate.py --frames 120`
    - Gọi ActiveGuidanceService (TV2) với 2 cấu hình: EMA ON vs EMA OFF

OUTPUT CONTRACT:
    - In bảng so sánh FPS, Mean/P95 Latency (ms) và độ ổn định jitter (std dx)
      giữa bật EMA và tắt EMA phục vụ báo cáo khoa học.
=====================================================================
"""

from __future__ import annotations

import argparse
import statistics
import time
from typing import List

import numpy as np

from config import live_tuning
from schemas import CameraFacing
from services.active_guidance import ActiveGuidanceService


# =====================================================================
# [START - THÀNH VIÊN 4 CODE TẠI ĐÂY]
# Hướng dẫn:
#   1. Mở rộng script để đọc từ video mẫu (.mp4) hoặc live ESP32 stream.
#   2. Xuất thêm file CSV/JSON báo cáo kết quả thực nghiệm (EMA alpha sweep).
# =====================================================================

def run_benchmark(num_frames: int, ema_enabled: bool, ema_alpha: float = 0.35) -> dict:
    live_tuning.ema_enabled = ema_enabled
    live_tuning.ema_alpha = ema_alpha

    service = ActiveGuidanceService()
    dummy_frame = np.zeros((480, 640, 3), dtype=np.uint8)

    latencies_ms: List[float] = []
    dx_series: List[float] = []

    t_start = time.perf_counter()
    for _ in range(num_frames):
        out = service.process_frame(
            frame=dummy_frame,
            target_label="bottle",
            camera_facing=CameraFacing.AWAY,
        )
        latencies_ms.append(out.latency_ms)
        dx_series.append(out.dx)
    total_sec = max(1e-6, time.perf_counter() - t_start)

    sorted_lat = sorted(latencies_ms)
    p95_idx = min(len(sorted_lat) - 1, int(0.95 * len(sorted_lat)))
    jitter = statistics.stdev(dx_series) if len(dx_series) > 1 else 0.0

    return {
        "ema_enabled": ema_enabled,
        "ema_alpha": ema_alpha,
        "frames": num_frames,
        "fps": round(num_frames / total_sec, 1),
        "mean_latency_ms": round(statistics.mean(latencies_ms), 3),
        "p95_latency_ms": round(sorted_lat[p95_idx], 3),
        "dx_jitter_std": round(jitter, 5),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="AIris Ablation Benchmark (EMA ON vs OFF)")
    parser.add_argument("--frames", type=int, default=100, help="Số frame benchmark mỗi lượt")
    parser.add_argument("--alpha", type=float, default=0.35, help="Hệ số EMA alpha")
    args = parser.parse_args()

    res_off = run_benchmark(args.frames, ema_enabled=False, ema_alpha=args.alpha)
    res_on = run_benchmark(args.frames, ema_enabled=True, ema_alpha=args.alpha)

    print("\n=== AIris ABLATION BENCHMARK (Active Guidance) ===")
    print(f"{'Config':<16} | {'FPS':>8} | {'Mean (ms)':>10} | {'P95 (ms)':>10} | {'dx Jitter':>10}")
    print("-" * 66)
    for label, r in [("EMA OFF", res_off), (f"EMA ON (a={args.alpha})", res_on)]:
        print(
            f"{label:<16} | {r['fps']:>8.1f} | {r['mean_latency_ms']:>10.3f} | "
            f"{r['p95_latency_ms']:>10.3f} | {r['dx_jitter_std']:>10.5f}"
        )


if __name__ == "__main__":
    main()

# [END - THÀNH VIÊN 4 CODE TẠI ĐÂY]
