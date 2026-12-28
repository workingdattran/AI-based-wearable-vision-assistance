"""
Continuous Telemetry & E2E Sampling Logger for AIris
----------------------------------------------------
Automatically samples real-time E2E metrics at a fixed time interval (default 1.0s,
configurable via METRICS_SAMPLE_INTERVAL_SEC) while the user operates AIris normally,
assigning every sample a unique, human-friendly Sample_ID:
  - Webcam samples: W-0001, W-0002, ...
  - ESP32-S3 samples: E-0001, E-0002, ...

Writes continuously to:
  1. recordings/live_metrics_log.csv      (instant append on every sample — zero data loss)
  2. recordings/AIris_Live_Telemetry.xlsx (auto-flushed every 5s & on shutdown — ready for Excel)
"""

import atexit
import csv
import datetime
import os
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    HAS_OPENPYXL = True
except ImportError:
    HAS_OPENPYXL = False

HEADERS = [
    "Sample_ID",
    "Session_ID",
    "Timestamp",
    "Elapsed_s",
    "Source",
    "Mode",
    "Stage",
    "Target_Object",
    "Objects_Count",
    "Hand_Detected",
    "Capture_Age_ms",
    "AI_Process_ms",
    "Encode_ms",
    "Total_E2E_ms",
    "Eq_FPS",
]


class LiveMetricsLogger:
    def __init__(self, output_dir: Optional[Path] = None):
        base_dir = output_dir or (Path(__file__).resolve().parent.parent / "recordings")
        base_dir.mkdir(parents=True, exist_ok=True)
        self.csv_path = base_dir / "live_metrics_log.csv"
        self.xlsx_path = base_dir / "AIris_Live_Telemetry.xlsx"

        try:
            self.sample_interval_sec = float(os.getenv("METRICS_SAMPLE_INTERVAL_SEC", "1.0"))
        except ValueError:
            self.sample_interval_sec = 1.0
        self.excel_flush_interval_sec = 5.0

        self.session_id = datetime.datetime.now().strftime("S%Y%m%d_%H%M%S")
        self.session_start = time.time()
        self._lock = threading.Lock()
        self._last_sample_time: Dict[str, float] = {}
        self._last_excel_flush = 0.0
        self._counters: Dict[str, int] = {"webcam": 0, "esp32": 0}
        self._rows: List[List[Any]] = []
        self._dirty = False

        self._load_existing_csv()
        atexit.register(self.flush_excel)

    def _load_existing_csv(self) -> None:
        """Resume counters and existing rows so IDs never collide across restarts."""
        if not self.csv_path.exists():
            with open(self.csv_path, "w", newline="", encoding="utf-8-sig") as f:
                csv.writer(f).writerow(HEADERS)
            return
        try:
            with open(self.csv_path, "r", newline="", encoding="utf-8-sig") as f:
                reader = csv.reader(f)
                header = next(reader, None)
                if header != HEADERS:
                    return
                for row in reader:
                    if not row:
                        continue
                    self._rows.append(row)
                    sid = row[0]
                    if sid.startswith("W-"):
                        try:
                            self._counters["webcam"] = max(self._counters["webcam"], int(sid[2:]))
                        except ValueError:
                            pass
                    elif sid.startswith("E-"):
                        try:
                            self._counters["esp32"] = max(self._counters["esp32"], int(sid[2:]))
                        except ValueError:
                            pass
        except Exception as e:
            print(f"⚠️  LiveMetricsLogger could not load existing CSV: {e}")

    def _next_sample_id(self, source: str) -> str:
        key = "esp32" if source == "esp32" else "webcam"
        self._counters[key] = self._counters.get(key, 0) + 1
        prefix = "E" if key == "esp32" else "W"
        return f"{prefix}-{self._counters[key]:04d}"

    def record_sample(
        self,
        *,
        source: str,
        mode: str,
        stage: str,
        target_object: str,
        objects_count: int,
        hand_detected: bool,
        capture_age_ms: float,
        ai_process_ms: float,
        encode_ms: float,
        force: bool = False,
    ) -> Optional[str]:
        """Record a sample if interval elapsed (or force=True for on-demand scene description)."""
        now = time.time()
        src_key = "esp32" if source == "esp32" else "webcam"

        with self._lock:
            last_t = self._last_sample_time.get(src_key, 0.0)
            if not force and (now - last_t) < self.sample_interval_sec:
                return None

            self._last_sample_time[src_key] = now
            sample_id = self._next_sample_id(src_key)
            total_e2e_ms = max(0.0, capture_age_ms) + max(0.0, ai_process_ms) + max(0.0, encode_ms)
            eq_fps = (1000.0 / total_e2e_ms) if total_e2e_ms > 0 else 0.0

            row = [
                sample_id,
                self.session_id,
                datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3],
                round(now - self.session_start, 2),
                src_key,
                mode,
                stage,
                target_object or "-",
                int(objects_count),
                "Yes" if hand_detected else "No",
                round(capture_age_ms, 2),
                round(ai_process_ms, 2),
                round(encode_ms, 2),
                round(total_e2e_ms, 2),
                round(eq_fps, 2),
            ]

            try:
                with open(self.csv_path, "a", newline="", encoding="utf-8-sig") as f:
                    csv.writer(f).writerow(row)
            except Exception as e:
                print(f"⚠️  LiveMetricsLogger CSV append failed: {e}")

            self._rows.append(row)
            self._dirty = True

            should_flush_xlsx = force or ((now - self._last_excel_flush) >= self.excel_flush_interval_sec)

        if should_flush_xlsx:
            self.flush_excel()

        return sample_id

    def flush_excel(self) -> None:
        """Write clean multi-sheet Excel workbook (All_Samples, Webcam_Only, ESP32_Only)."""
        if not HAS_OPENPYXL:
            return
        with self._lock:
            if not self._dirty or not self._rows:
                return
            rows_snapshot = [list(r) for r in self._rows]
            self._dirty = False
            self._last_excel_flush = time.time()

        try:
            wb = Workbook()
            ws_all = wb.active
            ws_all.title = "All_Samples"
            ws_web = wb.create_sheet("Webcam_Only")
            ws_esp = wb.create_sheet("ESP32_Only")

            navy = PatternFill("solid", fgColor="14213D")
            alt = PatternFill("solid", fgColor="F8FAFC")
            thin = Side(border_style="thin", color="CBD5E1")
            border = Border(left=thin, right=thin, top=thin, bottom=thin)

            def _populate(ws, data_rows):
                ws.append(HEADERS)
                for c in range(1, len(HEADERS) + 1):
                    cell = ws.cell(row=1, column=c)
                    cell.fill = navy
                    cell.font = Font(name="Arial", size=10, bold=True, color="FFFFFF")
                    cell.alignment = Alignment(horizontal="center", vertical="center")
                    cell.border = border
                ws.freeze_panes = "A2"

                for r_idx, raw_r in enumerate(data_rows, start=2):
                    # Convert numeric columns back to float/int when reloaded from CSV
                    typed_r = list(raw_r)
                    for ci in (3, 10, 11, 12, 13, 14):
                        try:
                            typed_r[ci] = float(typed_r[ci])
                        except (ValueError, TypeError):
                            pass
                    try:
                        typed_r[8] = int(float(typed_r[8]))
                    except (ValueError, TypeError):
                        pass

                    ws.append(typed_r)
                    for c_i in range(1, len(HEADERS) + 1):
                        cell = ws.cell(row=r_idx, column=c_i)
                        cell.font = Font(name="Arial", size=9.5, bold=(c_i == 1))
                        cell.border = border
                        if r_idx % 2 == 0:
                            cell.fill = alt
                        if c_i in (1, 5, 9, 10):
                            cell.alignment = Alignment(horizontal="center")
                        elif c_i in (4, 11, 12, 13, 14, 15):
                            cell.alignment = Alignment(horizontal="right")
                            cell.number_format = "0.00"

                for col in ws.columns:
                    letter = get_column_letter(col[0].column)
                    max_len = max(len(str(c.value or "")) for c in col)
                    ws.column_dimensions[letter].width = min(30, max(11, max_len + 3))

            _populate(ws_all, rows_snapshot)
            _populate(ws_web, [r for r in rows_snapshot if r[4] == "webcam"])
            _populate(ws_esp, [r for r in rows_snapshot if r[4] == "esp32"])

            tmp_path = self.xlsx_path.with_suffix(".tmp.xlsx")
            wb.save(str(tmp_path))
            os.replace(str(tmp_path), str(self.xlsx_path))
        except PermissionError:
            # User has the Excel file open; CSV still has every sample safely!
            with self._lock:
                self._dirty = True
        except Exception as e:
            print(f"⚠️  LiveMetricsLogger Excel flush failed: {e}")

    def get_summary(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "session_id": self.session_id,
                "sample_interval_sec": self.sample_interval_sec,
                "total_samples": len(self._rows),
                "webcam_count": self._counters.get("webcam", 0),
                "esp32_count": self._counters.get("esp32", 0),
                "latest_sample_id": self._rows[-1][0] if self._rows else None,
                "csv_path": str(self.csv_path),
                "xlsx_path": str(self.xlsx_path),
            }


_logger_instance: Optional[LiveMetricsLogger] = None


def get_metrics_logger() -> LiveMetricsLogger:
    global _logger_instance
    if _logger_instance is None:
        _logger_instance = LiveMetricsLogger()
    return _logger_instance
