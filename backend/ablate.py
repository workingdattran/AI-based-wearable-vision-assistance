"""
AIris Ablation & Performance Benchmark Script.

Measures:
  1. End-to-end Active Guidance FPS and per-stage latency breakdown (ms):
     - YOLO object detection (mean / p50 / p95)
     - MediaPipe Hands tracking (mean / p50 / p95)
     - Full ActiveGuidanceService.process_frame (mean / p50 / p95)
  2. Fair EMA Ablation Study (EMA ON vs EMA OFF) replayed on the exact same
     captured frame sequence:
     - Object & Hand center jitter (mean frame-to-frame pixel delta)
     - Direction flip count (X/Y command oscillations)
     - % Jitter reduction & % Flip reduction
  3. Optional Scene Description latency (BLIP + Groq / Offline Fallback).

Usage (run from `airis-esp32/`):
  python -m backend.ablate --source webcam --target "chai nước" --frames 100
  python -m backend.ablate --source esp32_s3 --ip 192.168.1.100 --frames 100 --include-scene
  python -m backend.ablate --synthetic --frames 100 --output ablation_report.json
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import time
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

from backend.config import AirisSettings
from backend.core.frame_buffer import LatestFrameBuffer
from backend.schemas import FramePacket
from backend.services.active_guidance import ActiveGuidanceService, box_center
from backend.services.camera_service import CameraService
from backend.services.scene_description import SceneDescriptionService

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("airis.ablate")


def _percentiles(values: List[float]) -> Dict[str, float]:
    if not values:
        return {"mean": 0.0, "p50": 0.0, "p95": 0.0}
    arr = np.array(values, dtype=np.float64)
    return {
        "mean": round(float(np.mean(arr)), 2),
        "p50": round(float(np.percentile(arr, 50)), 2),
        "p95": round(float(np.percentile(arr, 95)), 2),
    }


def _capture_clip(
    source: str, ip: str, webcam_index: int, num_frames: int
) -> Tuple[List[FramePacket], float]:
    """Capture a fixed sequence of frames for reproducible EMA ON vs OFF replay."""
    cfg = AirisSettings(camera_source=source, esp32_ip=ip, webcam_index=webcam_index)  # type: ignore[arg-type]
    buf = LatestFrameBuffer()
    cam = CameraService(frame_buffer=buf, config=cfg)
    cam.start()

    packets: List[FramePacket] = []
    last_id = 0
    t_start = time.monotonic()
    deadline = t_start + max(15.0, num_frames * 0.25)

    logger.info("Capturing %d frames from %s...", num_frames, source)
    try:
        while len(packets) < num_frames and time.monotonic() < deadline:
            pkt = buf.wait_for_new(last_id, timeout=0.5)
            if pkt is None:
                continue
            last_id = pkt.frame_id
            # Copy frame so we can replay the exact sequence identically
            packets.append(
                FramePacket(
                    frame_id=pkt.frame_id,
                    timestamp_ms=pkt.timestamp_ms,
                    source=pkt.source,
                    camera_facing=pkt.camera_facing,
                    resolution=pkt.resolution,
                    image_ref=pkt.image_ref.copy(),
                )
            )
    finally:
        cam.stop()

    elapsed = max(1e-4, time.monotonic() - t_start)
    capture_fps = len(packets) / elapsed
    logger.info("Captured %d frames in %.2fs (%.1f FPS).", len(packets), elapsed, capture_fps)
    return packets, round(capture_fps, 2)


def _generate_synthetic_clip(num_frames: int) -> Tuple[List[FramePacket], float]:
    """Generate a synthetic 640x480 sequence for headless pipeline benchmarking."""
    packets: List[FramePacket] = []
    for i in range(num_frames):
        img = np.full((480, 640, 3), 40, dtype=np.uint8)
        cx = int(320 + 60 * math.sin(i * 0.15))
        cv2.circle(img, (cx, 240), 45, (180, 220, 255), -1)
        packets.append(
            FramePacket(
                frame_id=i + 1,
                timestamp_ms=int(time.time() * 1000) + i * 33,
                source="webcam",
                camera_facing="user",
                resolution=(640, 480),
                image_ref=img,
            )
        )
    return packets, 30.0


def _evaluate_ema_pass(
    guidance: ActiveGuidanceService,
    packets: List[FramePacket],
    target: str,
    ema_enabled: bool,
) -> Dict[str, Any]:
    """Replay `packets` with EMA ON or OFF and measure latency, jitter, and flips."""
    guidance.reset_state(target)

    latencies_ms: List[float] = []
    obj_deltas: List[float] = []
    hand_deltas: List[float] = []
    prev_obj_c: Optional[Tuple[float, float]] = None
    prev_hand_c: Optional[Tuple[float, float]] = None

    prev_dx: Optional[str] = None
    prev_dy: Optional[str] = None
    dir_flips = 0
    obj_hits = 0
    hand_hits = 0

    for pkt in packets:
        t0 = time.monotonic()
        out = guidance.process_frame(pkt, target=target, use_ema_override=ema_enabled)
        latencies_ms.append((time.monotonic() - t0) * 1000.0)

        if out.bbox_object is not None:
            obj_hits += 1
            oc = box_center(out.bbox_object)
            if prev_obj_c is not None:
                obj_deltas.append(math.hypot(oc[0] - prev_obj_c[0], oc[1] - prev_obj_c[1]))
            prev_obj_c = oc
        else:
            prev_obj_c = None

        if out.bbox_hand is not None:
            hand_hits += 1
            hc = box_center(out.bbox_hand)
            if prev_hand_c is not None:
                hand_deltas.append(math.hypot(hc[0] - prev_hand_c[0], hc[1] - prev_hand_c[1]))
            prev_hand_c = hc
        else:
            prev_hand_c = None

        if out.object_detected and out.hand_detected:
            if prev_dx is not None and out.direction_3d.x != prev_dx:
                dir_flips += 1
            if prev_dy is not None and out.direction_3d.y != prev_dy:
                dir_flips += 1
            prev_dx = out.direction_3d.x
            prev_dy = out.direction_3d.y

    lat_stats = _percentiles(latencies_ms)
    e2e_fps = round(1000.0 / lat_stats["mean"], 2) if lat_stats["mean"] > 0 else 0.0

    return {
        "ema_enabled": ema_enabled,
        "frames": len(packets),
        "obj_detection_rate": round(obj_hits / max(1, len(packets)), 3),
        "hand_detection_rate": round(hand_hits / max(1, len(packets)), 3),
        "latency_ms": lat_stats,
        "effective_fps": e2e_fps,
        "obj_jitter_px": round(float(np.mean(obj_deltas)), 2) if obj_deltas else 0.0,
        "hand_jitter_px": round(float(np.mean(hand_deltas)), 2) if hand_deltas else 0.0,
        "direction_flips": dir_flips,
    }


def _benchmark_stages(
    guidance: ActiveGuidanceService, packets: List[FramePacket]
) -> Dict[str, Dict[str, float]]:
    """Measure standalone YOLO and MediaPipe Hands per-frame latency."""
    yolo_ms: List[float] = []
    mp_ms: List[float] = []

    sample = packets[: min(40, len(packets))]
    for pkt in sample:
        frame = pkt.image_ref
        h, w = frame.shape[:2]

        t0 = time.monotonic()
        guidance.detect_all_objects(frame)
        yolo_ms.append((time.monotonic() - t0) * 1000.0)

        t1 = time.monotonic()
        guidance._detect_hand(frame, w, h)
        mp_ms.append((time.monotonic() - t1) * 1000.0)

    return {
        "yolo_ms": _percentiles(yolo_ms),
        "mediapipe_hands_ms": _percentiles(mp_ms),
    }


def _print_markdown_report(report: Dict[str, Any]) -> None:
    ema_off = report["ema_ablation"]["ema_off"]
    ema_on = report["ema_ablation"]["ema_on"]
    stages = report["stage_latency"]

    print("\n" + "=" * 72)
    print("AIris ABLATION & PERFORMANCE BENCHMARK REPORT")
    print("=" * 72)
    print(f"YOLO Model   : {report['yolo_model']}")
    print(f"Source       : {report['source']} ({report['frames']} frames, capture {report['capture_fps']} FPS)")
    print(f"Target       : {report['target']} | EMA alpha = {report['ema_alpha']} | Deadzone = {report['deadzone_ratio']*100:.0f}%")
    print()
    print("### 1. Per-Stage Latency (ms)")
    print("| Stage | Mean (ms) | P50 (ms) | P95 (ms) |")
    print("|---|---:|---:|---:|")
    print(f"| YOLO Detection | {stages['yolo_ms']['mean']:.2f} | {stages['yolo_ms']['p50']:.2f} | {stages['yolo_ms']['p95']:.2f} |")
    print(f"| MediaPipe Hands | {stages['mediapipe_hands_ms']['mean']:.2f} | {stages['mediapipe_hands_ms']['p50']:.2f} | {stages['mediapipe_hands_ms']['p95']:.2f} |")
    print(f"| Full Active Guidance (EMA ON) | {ema_on['latency_ms']['mean']:.2f} | {ema_on['latency_ms']['p50']:.2f} | {ema_on['latency_ms']['p95']:.2f} |")

    if "scene_description" in report:
        sc = report["scene_description"]
        print(f"| Scene Description (BLIP + {'Fallback' if sc['used_fallback'] else 'Groq'}) | {sc['latency_ms']:.2f} | - | - |")

    print()
    print("### 2. EMA Ablation Study (EMA OFF vs EMA ON)")
    print("| Metric | EMA OFF | EMA ON | Improvement |")
    print("|---|---:|---:|---:|")
    print(f"| Effective FPS | {ema_off['effective_fps']:.1f} | {ema_on['effective_fps']:.1f} | - |")
    print(
        f"| Object Center Jitter (px) | {ema_off['obj_jitter_px']:.2f} | "
        f"{ema_on['obj_jitter_px']:.2f} | {report['ema_ablation']['obj_jitter_reduction_pct']:.1f}% |"
    )
    print(
        f"| Hand Center Jitter (px) | {ema_off['hand_jitter_px']:.2f} | "
        f"{ema_on['hand_jitter_px']:.2f} | {report['ema_ablation']['hand_jitter_reduction_pct']:.1f}% |"
    )
    print(
        f"| X/Y Direction Flips | {ema_off['direction_flips']} | "
        f"{ema_on['direction_flips']} | {report['ema_ablation']['flip_reduction_pct']:.1f}% |"
    )
    print("=" * 72 + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="AIris Benchmark & EMA Ablation Tool")
    parser.add_argument("--source", choices=["webcam", "esp32_s3"], default="webcam")
    parser.add_argument("--ip", default="192.168.1.100", help="ESP32-S3 IP address")
    parser.add_argument("--webcam-index", type=int, default=0)
    parser.add_argument("--target", default="chai nước", help="Target object (VI or EN)")
    parser.add_argument("--frames", type=int, default=90, help="Number of frames to benchmark")
    parser.add_argument("--alpha", type=float, default=0.30, help="EMA alpha value")
    parser.add_argument("--deadzone", type=float, default=0.08, help="Deadzone ratio (e.g. 0.08)")
    parser.add_argument("--synthetic", action="store_true", help="Use synthetic frames (no camera)")
    parser.add_argument("--include-scene", action="store_true", help="Also benchmark BLIP + Groq/Fallback")
    parser.add_argument("--output", default="", help="Optional JSON file path to save report")
    args = parser.parse_args()

    cfg = AirisSettings(camera_source=args.source, esp32_ip=args.ip, webcam_index=args.webcam_index)
    cfg.update_tuning({"ema_alpha": args.alpha, "deadzone_ratio": args.deadzone})

    if args.synthetic:
        packets, cap_fps = _generate_synthetic_clip(args.frames)
    else:
        packets, cap_fps = _capture_clip(args.source, args.ip, args.webcam_index, args.frames)

    if not packets:
        logger.error("No frames captured. Check camera connection and retry.")
        return

    guidance = ActiveGuidanceService(config=cfg, use_ema=True)
    try:
        # Warmup 3 frames so JIT/model weights settle before timing
        for pkt in packets[: min(3, len(packets))]:
            guidance.process_frame(pkt, target=args.target)

        stages = _benchmark_stages(guidance, packets)
        ema_off = _evaluate_ema_pass(guidance, packets, args.target, ema_enabled=False)
        ema_on = _evaluate_ema_pass(guidance, packets, args.target, ema_enabled=True)

        def _pct_drop(before: float, after: float) -> float:
            if before <= 1e-6:
                return 0.0
            return round(((before - after) / before) * 100.0, 1)

        report: Dict[str, Any] = {
            "yolo_model": guidance.active_model_name,
            "source": "synthetic" if args.synthetic else args.source,
            "frames": len(packets),
            "capture_fps": cap_fps,
            "target": args.target,
            "ema_alpha": args.alpha,
            "deadzone_ratio": args.deadzone,
            "stage_latency": stages,
            "ema_ablation": {
                "ema_off": ema_off,
                "ema_on": ema_on,
                "obj_jitter_reduction_pct": _pct_drop(
                    ema_off["obj_jitter_px"], ema_on["obj_jitter_px"]
                ),
                "hand_jitter_reduction_pct": _pct_drop(
                    ema_off["hand_jitter_px"], ema_on["hand_jitter_px"]
                ),
                "flip_reduction_pct": _pct_drop(
                    float(ema_off["direction_flips"]), float(ema_on["direction_flips"])
                ),
            },
        }

        if args.include_scene:
            scene_svc = SceneDescriptionService(
                config=cfg,
                object_detector=guidance.detect_all_objects,
                lazy_load_blip=False,
            )
            sc_out = scene_svc.describe_frame(packets[-1].image_ref)
            report["scene_description"] = sc_out.model_dump()

        _print_markdown_report(report)

        if args.output:
            with open(args.output, "w", encoding="utf-8") as f:
                json.dump(report, f, ensure_ascii=False, indent=2)
            logger.info("Saved ablation report to %s", args.output)
    finally:
        guidance.close()


if __name__ == "__main__":
    main()
