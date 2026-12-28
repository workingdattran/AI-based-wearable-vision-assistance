"""
Slice selected Sample_ID ranges from backend/recordings/live_metrics_log.csv
(e.g. W-0005..W-0044 and E-0010..E-0049) to compute verified statistics and
generate Google Sheets / chart-ready datasets.

Usage:
  python benchmarks/slice_samples.py --range W-0001:W-0040 --range E-0001:E-0040
"""

import argparse
import csv
import json
from pathlib import Path
import numpy as np

CSV_PATH = Path(__file__).resolve().parent.parent / "backend" / "recordings" / "live_metrics_log.csv"


def parse_id(sid: str):
    prefix, num = sid.strip().upper().split("-")
    return prefix, int(num)


def in_range(sid: str, start_id: str, end_id: str) -> bool:
    p, n = parse_id(sid)
    ps, ns = parse_id(start_id)
    pe, ne = parse_id(end_id)
    return p == ps == pe and ns <= n <= ne


def main():
    parser = argparse.ArgumentParser(description="Slice AIris telemetry samples by Sample_ID range")
    parser.add_argument("--csv", default=str(CSV_PATH))
    parser.add_argument("--range", dest="ranges", action="append", required=True, help="e.g. E-0010:E-0050")
    args = parser.parse_args()

    rows = list(csv.DictReader(open(args.csv, encoding="utf-8-sig")))
    for r_spec in args.ranges:
        s_id, e_id = r_spec.split(":")
        matched = [r for r in rows if in_range(r["Sample_ID"], s_id, e_id)]
        if not matched:
            print(f"Range {r_spec}: 0 samples found.")
            continue
        e2e = [float(r["Total_E2E_ms"]) for r in matched]
        ai = [float(r["AI_Process_ms"]) for r in matched]
        cap = [float(r["Capture_Age_ms"]) for r in matched]
        summary = {
            "range": r_spec,
            "n": len(matched),
            "source": matched[0]["Source"],
            "e2e_mean_ms": round(float(np.mean(e2e)), 2),
            "e2e_p50_ms": round(float(np.percentile(e2e, 50)), 2),
            "e2e_p95_ms": round(float(np.percentile(e2e, 95)), 2),
            "e2e_max_ms": round(float(np.max(e2e)), 2),
            "ai_mean_ms": round(float(np.mean(ai)), 2),
            "capture_age_mean_ms": round(float(np.mean(cap)), 2),
            "eq_fps": round(1000.0 / float(np.mean(e2e)), 2),
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
