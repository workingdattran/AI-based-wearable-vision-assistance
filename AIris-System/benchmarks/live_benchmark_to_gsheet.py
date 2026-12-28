"""
AIris Real-Time Benchmark -> Google Sheets Pipeline (Webcam + ESP32-S3)
=======================================================================
1. Streams live per-frame E2E latency measurements (Webcam + GPU and/or ESP32-S3 + GPU)
   directly to Google Sheets via `gsheets` CLI (in real-time batches of 5 frames).
2. Also supports `--sync-existing` to push benchmarks/e2e_benchmark.json cleanly.
3. Supports `--sample-from-sheet` to read back live data from Google Sheets and
   compute verified statistics / generate comparison charts.

Usage:
  python benchmarks/live_benchmark_to_gsheet.py --sync-existing
  python benchmarks/live_benchmark_to_gsheet.py --mode webcam --frames 40
  python benchmarks/live_benchmark_to_gsheet.py --mode esp32 --esp32-ip 192.168.0.107 --frames 40
  python benchmarks/live_benchmark_to_gsheet.py --mode both --esp32-ip 192.168.0.107 --frames 40
  python benchmarks/live_benchmark_to_gsheet.py --sample-from-sheet
"""

import argparse
import asyncio
import base64
import datetime
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import List, Optional

import numpy as np

BENCH_DIR = Path(__file__).resolve().parent
BACKEND_DIR = BENCH_DIR.parent / "backend"
BENCH_JSON = BENCH_DIR / "e2e_benchmark.json"
DEFAULT_SHEET_ID = os.getenv("AIRIS_GSHEET_ID", "1mY5BgXMyrPAKqE1cjL_WSU6Dou6iT7b7dQgBHUgsSFc")


def run_gsheets(args: List[str], check: bool = True) -> str:
    cmd = ["gsheets"] + args
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    if check and proc.returncode != 0:
        raise RuntimeError(f"gsheets failed ({proc.returncode}): {proc.stderr.strip() or proc.stdout.strip()}")
    return proc.stdout.strip()


def batch_write_ops(sheet_id: str, ops: list) -> None:
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
        json.dump(ops, f, ensure_ascii=False)
        tmp_path = f.name
    try:
        run_gsheets(["mutate", "batch", sheet_id, "-f", tmp_path])
    finally:
        Path(tmp_path).unlink(missing_ok=True)


def append_rows_live(sheet_id: str, tab: str, rows: List[list]) -> None:
    batch_write_ops(sheet_id, [{"op": "append", "range": f"{tab}!A1", "data": rows}])


def sync_existing_json(sheet_id: str, dump_json_path: Optional[str] = None) -> None:
    data = json.loads(BENCH_JSON.read_text(encoding="utf-8"))
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    st = data.get("esp32_status", {})

    summary_rows = [
        ["AIris — Live E2E Latency & FPS Benchmark (Webcam + ESP32-S3)", "", "", "", "", "", "", "", ""],
        [
            f"GPU: {data.get('gpu_name')} | ESP32-S3: {st.get('sensor')} @ {st.get('ip')} "
            f"(RSSI {st.get('rssi')} dBm, Q={st.get('quality')}, Raw Stream {data.get('esp32_raw_fps')} FPS)",
            "", "", "", "", "", "", "", ""
        ],
        [],
        ["Kịch bản đo (VGA 640×480)", "Số mẫu (n)", "Mean (ms)", "P50 (ms)", "P95 (ms)", "Min (ms)", "Max (ms)", "FPS quy đổi / Stream", "Ghi chú phạm vi đo"],
        [
            "Webcam + GPU RTX A2000 (JPEG75)",
            "=COUNTA(Webcam_GPU_Live!G2:G1000)",
            "=AVERAGE(Webcam_GPU_Live!G2:G1000)",
            "=MEDIAN(Webcam_GPU_Live!G2:G1000)",
            "=PERCENTILE.INC(Webcam_GPU_Live!G2:G1000,0.95)",
            "=MIN(Webcam_GPU_Live!G2:G1000)",
            "=MAX(Webcam_GPU_Live!G2:G1000)",
            "=1000/C5",
            "Pipeline 1 khung: YOLO26s+BoT-SORT + MediaPipe + Draw + JPEG75",
        ],
        [
            "ESP32-S3 OV2640 Wi-Fi + GPU RTX A2000",
            "=COUNTA(ESP32_S3_Live!J2:J1000)",
            "=AVERAGE(ESP32_S3_Live!J2:J1000)",
            "=MEDIAN(ESP32_S3_Live!J2:J1000)",
            "=PERCENTILE.INC(ESP32_S3_Live!J2:J1000,0.95)",
            "=MIN(ESP32_S3_Live!J2:J1000)",
            "=MAX(ESP32_S3_Live!J2:J1000)",
            "=1000/C6",
            "Gồm Wi-Fi HTTP MJPEG + Decode + Xoay 90° + AI + Draw + JPEG75",
        ],
        [
            "CPU Baseline (không GPU, JPEG90)",
            "=COUNTA(CPU_Baseline!G2:G1000)",
            "=AVERAGE(CPU_Baseline!G2:G1000)",
            "=MEDIAN(CPU_Baseline!G2:G1000)",
            "=PERCENTILE.INC(CPU_Baseline!G2:G1000,0.95)",
            "=MIN(CPU_Baseline!G2:G1000)",
            "=MAX(CPU_Baseline!G2:G1000)",
            "=1000/C7",
            "Cùng pipeline phát hiện–dẫn hướng trên CPU",
        ],
        [
            "ESP32-S3 Raw MJPEG Stream (không AI)",
            30,
            "", "", "", "", "",
            data.get("esp32_raw_fps"),
            f"Tốc độ luồng đầu vào thực tế qua Wi-Fi (ảnh TB {data.get('esp32_avg_jpeg_kb')} KB)",
        ],
        [
            "TTS Cold gTTS (tạo mới, có mạng)",
            "=COUNTA(TTS_Cache!C2:C100)",
            "=AVERAGE(TTS_Cache!C2:C100)",
            "=MEDIAN(TTS_Cache!C2:C100)",
            "=PERCENTILE.INC(TTS_Cache!C2:C100,0.95)",
            "=MIN(TTS_Cache!C2:C100)",
            "=MAX(TTS_Cache!C2:C100)",
            "",
            "Chỉ đo thời gian sinh MP3 từ gTTS (chưa gồm phát audio & Bluetooth)",
        ],
        [
            "TTS RAM Cache Hit (truy xuất RAM)",
            "=COUNTA(TTS_Cache!D2:D100)",
            "=AVERAGE(TTS_Cache!D2:D100)",
            "=MEDIAN(TTS_Cache!D2:D100)",
            "=PERCENTILE.INC(TTS_Cache!D2:D100,0.95)",
            "=MIN(TTS_Cache!D2:D100)",
            "=MAX(TTS_Cache!D2:D100)",
            "",
            "Chỉ đo thời gian tra cứu RAM Cache (chưa gồm phát audio & Bluetooth)",
        ],
    ]

    webcam_rows = [
        ["Timestamp", "Frame", "YOLO26s_ms", "MediaPipe_ms", "Draw_ms", "Encode_ms", "E2E_ms"]
    ] + [
        [
            ts,
            r["frame"],
            round(r["yolo_ms"], 2),
            round(r["mediapipe_ms"], 2),
            round(r["draw_ms"], 2),
            round(r["encode_ms"], 2),
            round(r["e2e_ms"], 2),
        ]
        for r in data.get("gpu_records", [])
    ]

    esp32_rows = [
        ["Timestamp", "Frame", "WiFi_ms", "Decode_Rot90_ms", "YOLO26s_ms", "MediaPipe_ms", "Draw_ms", "Encode_ms", "AI_Only_ms", "E2E_ms", "JPEG_KB"]
    ] + [
        [
            ts,
            r["frame"],
            round(r["net_ms"], 2),
            round(r["decode_rot_ms"], 2),
            round(r["yolo_ms"], 2),
            round(r["mediapipe_ms"], 2),
            round(r["draw_ms"], 2),
            round(r["encode_ms"], 2),
            round(r["ai_only_ms"], 2),
            round(r["e2e_ms"], 2),
            round(r["jpeg_kb"], 2),
        ]
        for r in data.get("esp32_records", [])
    ]

    cpu_rows = [
        ["Timestamp", "Frame", "YOLO26s_ms", "MediaPipe_ms", "Draw_ms", "Encode_ms", "E2E_ms"]
    ] + [
        [
            ts,
            r["frame"],
            round(r["yolo_ms"], 2),
            round(r["mediapipe_ms"], 2),
            round(r["draw_ms"], 2),
            round(r["encode_ms"], 2),
            round(r["e2e_ms"], 2),
        ]
        for r in data.get("cpu_records", [])
    ]

    phrases = [
        "Di chuyển tay sang trái một chút",
        "Di chuyển tay sang phải một chút",
        "Đưa tay lên trên để tới chai nước",
        "Tay bạn đã chạm tới chai nước",
    ]
    tts_rows = [["STT", "Câu chỉ dẫn tiếng Việt", "Cold_gTTS_ms", "RAM_Cache_Hit_ms"]] + [
        [i + 1, ph, round(c, 2), round(h, 4)]
        for i, (ph, c, h) in enumerate(zip(phrases, data.get("tts_cold_ms", []), data.get("tts_hit_ms", [])))
    ]

    ops = [
        {"op": "write", "range": "Summary!A1", "data": summary_rows},
        {"op": "write", "range": "Webcam_GPU_Live!A1", "data": webcam_rows},
        {"op": "write", "range": "ESP32_S3_Live!A1", "data": esp32_rows},
        {"op": "write", "range": "CPU_Baseline!A1", "data": cpu_rows},
        {"op": "write", "range": "TTS_Cache!A1", "data": tts_rows},
    ]
    if dump_json_path:
        Path(dump_json_path).write_text(json.dumps(ops, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"BATCH_JSON_WRITTEN: {dump_json_path}")
        return
    batch_write_ops(sheet_id, ops)
    print(f"SYNCED_TO_GSHEET_OK: https://docs.google.com/spreadsheets/d/{sheet_id}/edit")


def sample_from_sheet(sheet_id: str) -> dict:
    """Read back live data directly from Google Sheets and compute verified stats."""
    raw_w = json.loads(run_gsheets(["readonly", "read", sheet_id, "Webcam_GPU_Live!A2:G1000", "--json"]))
    raw_e = json.loads(run_gsheets(["readonly", "read", sheet_id, "ESP32_S3_Live!A2:K1000", "--json"]))

    w_e2e = [float(r[6]) for r in raw_w if len(r) >= 7 and r[6]]
    e_e2e = [float(r[9]) for r in raw_e if len(r) >= 10 and r[9]]

    result = {}
    if w_e2e:
        result["webcam_gpu"] = {
            "n": len(w_e2e),
            "mean_ms": round(float(np.mean(w_e2e)), 2),
            "p50_ms": round(float(np.percentile(w_e2e, 50)), 2),
            "p95_ms": round(float(np.percentile(w_e2e, 95)), 2),
            "max_ms": round(float(np.max(w_e2e)), 2),
            "eq_fps": round(1000.0 / float(np.mean(w_e2e)), 2),
        }
    if e_e2e:
        result["esp32_gpu"] = {
            "n": len(e_e2e),
            "mean_ms": round(float(np.mean(e_e2e)), 2),
            "p50_ms": round(float(np.percentile(e_e2e, 50)), 2),
            "p95_ms": round(float(np.percentile(e_e2e, 95)), 2),
            "max_ms": round(float(np.max(e_e2e)), 2),
            "eq_fps": round(1000.0 / float(np.mean(e_e2e)), 2),
        }
    print("SAMPLED_FROM_GSHEET:", json.dumps(result, indent=2))
    return result


async def stream_live_measurement(sheet_id: str, mode: str, esp32_ip: str, n_frames: int, flush_every: int = 5):
    import cv2
    sys.path.insert(0, str(BACKEND_DIR))
    from services.model_service import ModelService
    from services.activity_guide_service import ActivityGuideService
    from utils.frame_utils import draw_guidance_on_frame

    ms = ModelService()
    await ms.initialize()
    ag = ActivityGuideService(ms)
    await ag.start_task("tìm chai nước")
    yolo = ms.get_yolo_model()
    hands = ms.get_hand_model()
    device = ms.get_yolo_device()

    if mode in ("webcam", "both"):
        cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)
        if not cap.isOpened():
            raise RuntimeError("Cannot open laptop webcam (index 0)")
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        buf_rows = []
        for i in range(1, n_frames + 1):
            ret, frame = cap.read()
            if not ret or frame is None:
                continue
            t0 = time.perf_counter()
            yolo_res = yolo.track(frame, persist=True, conf=0.30, verbose=False, device=device, tracker="botsort.yaml")
            t1 = time.perf_counter()
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            _ = hands.process(rgb)
            t2 = time.perf_counter()
            annotated = yolo_res[0].plot(line_width=2)
            annotated = draw_guidance_on_frame(annotated, ag.current_instruction, ag._cached_font)
            t3 = time.perf_counter()
            _, enc = cv2.imencode(".jpg", annotated, [cv2.IMWRITE_JPEG_QUALITY, 75])
            _ = base64.b64encode(enc.tobytes()).decode()
            t4 = time.perf_counter()

            buf_rows.append([
                datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                i,
                round((t1 - t0) * 1000.0, 2),
                round((t2 - t1) * 1000.0, 2),
                round((t3 - t2) * 1000.0, 2),
                round((t4 - t3) * 1000.0, 2),
                round((t4 - t0) * 1000.0, 2),
            ])
            if len(buf_rows) >= flush_every or i == n_frames:
                append_rows_live(sheet_id, "Webcam_GPU_Live", buf_rows)
                print(f"[Webcam Live] Pushed {len(buf_rows)} rows (frame {i}/{n_frames})")
                buf_rows.clear()
        cap.release()

    if mode in ("esp32", "both"):
        from run_esp32_benchmark import iter_mjpeg_frames
        stream_url = f"http://{esp32_ip}:80/stream"
        buf_rows = []
        idx = 0
        for frame, net_ms, dec_ms, sz in iter_mjpeg_frames(stream_url, n_frames + 5):
            idx += 1
            if idx <= 5:
                continue
            frame_no = idx - 5
            t0 = time.perf_counter()
            yolo_res = yolo.track(frame, persist=True, conf=0.30, verbose=False, device=device, tracker="botsort.yaml")
            t1 = time.perf_counter()
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            _ = hands.process(rgb)
            t2 = time.perf_counter()
            annotated = yolo_res[0].plot(line_width=2)
            annotated = draw_guidance_on_frame(annotated, ag.current_instruction, ag._cached_font)
            t3 = time.perf_counter()
            _, enc = cv2.imencode(".jpg", annotated, [cv2.IMWRITE_JPEG_QUALITY, 75])
            _ = base64.b64encode(enc.tobytes()).decode()
            t4 = time.perf_counter()
            ai_ms = (t4 - t0) * 1000.0
            buf_rows.append([
                datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                frame_no,
                round(net_ms, 2),
                round(dec_ms, 2),
                round((t1 - t0) * 1000.0, 2),
                round((t2 - t1) * 1000.0, 2),
                round((t3 - t2) * 1000.0, 2),
                round((t4 - t3) * 1000.0, 2),
                round(ai_ms, 2),
                round(net_ms + dec_ms + ai_ms, 2),
                round(sz / 1024.0, 2),
            ])
            if len(buf_rows) >= flush_every or frame_no == n_frames:
                append_rows_live(sheet_id, "ESP32_S3_Live", buf_rows)
                print(f"[ESP32-S3 Live] Pushed {len(buf_rows)} rows (frame {frame_no}/{n_frames})")
                buf_rows.clear()


def main():
    parser = argparse.ArgumentParser(description="AIris Live Benchmark -> Google Sheets")
    parser.add_argument("--sheet-id", default=DEFAULT_SHEET_ID)
    parser.add_argument("--sync-existing", action="store_true")
    parser.add_argument("--dump-batch-json", default=None)
    parser.add_argument("--sample-from-sheet", action="store_true")
    parser.add_argument("--mode", choices=["webcam", "esp32", "both"], default=None)
    parser.add_argument("--esp32-ip", default="192.168.0.107")
    parser.add_argument("--frames", type=int, default=40)
    args = parser.parse_args()

    if args.sync_existing:
        sync_existing_json(args.sheet_id, dump_json_path=args.dump_batch_json)
    if args.mode:
        asyncio.run(stream_live_measurement(args.sheet_id, args.mode, args.esp32_ip, args.frames))
    if args.sample_from_sheet:
        sample_from_sheet(args.sheet_id)


if __name__ == "__main__":
    main()
