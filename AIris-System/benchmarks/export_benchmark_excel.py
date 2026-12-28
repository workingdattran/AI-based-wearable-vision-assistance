"""
Export benchmarks/e2e_benchmark.json to a formatted multi-sheet Excel workbook
(AIris_E2E_Benchmark_Data.xlsx) with live Excel formulas for transparent verification.
"""

import json
from pathlib import Path
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

BENCH_DIR = Path(__file__).resolve().parent
IN_JSON = BENCH_DIR / "e2e_benchmark.json"
OUT_XLSX = BENCH_DIR / "AIris_E2E_Benchmark_Data.xlsx"

NAVY_FILL = PatternFill("solid", fgColor="14213D")
RED_FILL = PatternFill("solid", fgColor="C02026")
SUB_FILL = PatternFill("solid", fgColor="F1F5F9")
ALT_FILL = PatternFill("solid", fgColor="F8FAFC")
THIN = Side(border_style="thin", color="CBD5E1")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


def style_header(ws, row_idx, cols, fill=NAVY_FILL):
    for c in range(1, cols + 1):
        cell = ws.cell(row=row_idx, column=c)
        cell.fill = fill
        cell.font = Font(name="Arial", size=10.5, bold=True, color="FFFFFF")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER
    ws.row_dimensions[row_idx].height = 24


def autofit(ws, min_w=12, max_w=38):
    for col in ws.columns:
        letter = get_column_letter(col[0].column)
        best = min_w
        for cell in col:
            val = str(cell.value or "")
            if val.startswith("="):
                best = max(best, 14)
            else:
                best = max(best, min(max_w, len(val) + 3))
        ws.column_dimensions[letter].width = best


def write_records_sheet(wb, title, headers, rows, num_fmt="0.00"):
    ws = wb.create_sheet(title=title)
    ws.append(headers)
    style_header(ws, 1, len(headers))
    for r_i, row in enumerate(rows, start=2):
        ws.append(row)
        fill = ALT_FILL if r_i % 2 == 0 else None
        for c_i in range(1, len(headers) + 1):
            cell = ws.cell(row=r_i, column=c_i)
            cell.font = Font(name="Arial", size=10)
            cell.border = BORDER
            if fill:
                cell.fill = fill
            if c_i == 1:
                cell.alignment = Alignment(horizontal="center")
            else:
                cell.alignment = Alignment(horizontal="right")
                cell.number_format = num_fmt

    last_row = len(rows) + 1
    stat_specs = [
        ("Mean", "AVERAGE"),
        ("Median (P50)", "MEDIAN"),
        ("P95", "PERCENTILE.INC"),
        ("Min", "MIN"),
        ("Max", "MAX"),
    ]
    for s_offset, (label, fn) in enumerate(stat_specs, start=1):
        r_idx = last_row + s_offset
        ws.cell(row=r_idx, column=1, value=label).font = Font(name="Arial", size=10, bold=True, color="14213D")
        ws.cell(row=r_idx, column=1).fill = SUB_FILL
        ws.cell(row=r_idx, column=1).border = BORDER
        for c_i in range(2, len(headers) + 1):
            col_l = get_column_letter(c_i)
            rng = f"{col_l}2:{col_l}{last_row}"
            formula = f"={fn}({rng},0.95)" if fn == "PERCENTILE.INC" else f"={fn}({rng})"
            cell = ws.cell(row=r_idx, column=c_i, value=formula)
            cell.font = Font(name="Arial", size=10, bold=True)
            cell.fill = SUB_FILL
            cell.border = BORDER
            cell.number_format = num_fmt
            cell.alignment = Alignment(horizontal="right")
    autofit(ws)
    return ws


def main():
    data = json.loads(IN_JSON.read_text(encoding="utf-8"))
    wb = Workbook()
    ws_sum = wb.active
    ws_sum.title = "Summary"

    ws_sum["A1"] = "AIris — Real Hardware E2E Latency, ESP32-S3 Stream & TTS Cache Benchmark Log"
    ws_sum["A1"].font = Font(name="Arial", size=14, bold=True, color="C02026")
    ws_sum.merge_cells("A1:I1")

    st = data.get("esp32_status", {})
    ws_sum["A2"] = (
        f"Host GPU: {data.get('gpu_name')} | Webcam: {data.get('source')} | "
        f"ESP32-S3: {st.get('sensor')} @ {st.get('ip')} (RSSI {st.get('rssi')} dBm, Q={st.get('quality')}, "
        f"Free PSRAM {st.get('free_psram')} B, Raw Stream {data.get('esp32_raw_fps')} FPS, Avg JPEG {data.get('esp32_avg_jpeg_kb')} KB)"
    )
    ws_sum["A2"].font = Font(name="Arial", size=10, italic=True, color="475569")
    ws_sum.merge_cells("A2:I2")

    # Summary Table (live formulas linked to raw sheets!)
    sum_headers = [
        "Kịch bản đo (VGA 640×480)",
        "Số mẫu (n)",
        "Mean (ms)",
        "P50 (ms)",
        "P95 (ms)",
        "Min (ms)",
        "Max (ms)",
        "FPS quy đổi (1000/Mean)",
        "Ghi chú phạm vi đo",
    ]
    ws_sum.append([])
    ws_sum.append(sum_headers)
    style_header(ws_sum, 4, len(sum_headers), fill=RED_FILL)

    summary_rows = [
        [
            "Webcam + GPU RTX A2000 (JPEG 75)",
            40,
            "=AVERAGE(Webcam_GPU_40!F2:F41)",
            "=MEDIAN(Webcam_GPU_40!F2:F41)",
            "=PERCENTILE.INC(Webcam_GPU_40!F2:F41,0.95)",
            "=MIN(Webcam_GPU_40!F2:F41)",
            "=MAX(Webcam_GPU_40!F2:F41)",
            "=1000/C5",
            "Pipeline 1 khung: YOLO26s+BoT-SORT + MediaPipe + Draw + JPEG75+Base64",
        ],
        [
            "ESP32-S3 OV2640 Wi-Fi + GPU RTX A2000",
            40,
            "=AVERAGE(ESP32_S3_GPU_40!I2:I41)",
            "=MEDIAN(ESP32_S3_GPU_40!I2:I41)",
            "=PERCENTILE.INC(ESP32_S3_GPU_40!I2:I41,0.95)",
            "=MIN(ESP32_S3_GPU_40!I2:I41)",
            "=MAX(ESP32_S3_GPU_40!I2:I41)",
            "=1000/C6",
            "Gồm Wi-Fi HTTP MJPEG + Decode + Xoay 90° + AI + Draw + JPEG75; có gai jitter Wi-Fi",
        ],
        [
            "CPU Baseline (không GPU, JPEG 90)",
            15,
            "=AVERAGE(CPU_Baseline_15!F2:F16)",
            "=MEDIAN(CPU_Baseline_15!F2:F16)",
            "=PERCENTILE.INC(CPU_Baseline_15!F2:F16,0.95)",
            "=MIN(CPU_Baseline_15!F2:F16)",
            "=MAX(CPU_Baseline_15!F2:F16)",
            "=1000/C7",
            "Cùng pipeline phát hiện–dẫn hướng trên CPU (n=15)",
        ],
        [
            "ESP32-S3 Raw MJPEG Stream (không AI)",
            30,
            None,
            None,
            None,
            None,
            None,
            data.get("esp32_raw_fps"),
            f"Tốc độ luồng đầu vào thực tế qua Wi-Fi (ảnh TB {data.get('esp32_avg_jpeg_kb')} KB) — nút thắt thực tế",
        ],
        [
            "TTS Cold gTTS (tạo mới, có mạng)",
            4,
            "=AVERAGE(TTS_Cache_4!C2:C5)",
            "=MEDIAN(TTS_Cache_4!C2:C5)",
            "=PERCENTILE.INC(TTS_Cache_4!C2:C5,0.95)",
            "=MIN(TTS_Cache_4!C2:C5)",
            "=MAX(TTS_Cache_4!C2:C5)",
            None,
            "Chỉ đo thời gian sinh MP3 từ gTTS (chưa tính thời lượng phát & trễ Bluetooth)",
        ],
        [
            "TTS RAM Cache Hit (truy xuất RAM)",
            4,
            "=AVERAGE(TTS_Cache_4!D2:D5)",
            "=MEDIAN(TTS_Cache_4!D2:D5)",
            "=PERCENTILE.INC(TTS_Cache_4!D2:D5,0.95)",
            "=MIN(TTS_Cache_4!D2:D5)",
            "=MAX(TTS_Cache_4!D2:D5)",
            None,
            "Chỉ đo thời gian tra cứu cache RAM (chưa tính thời lượng phát & trễ Bluetooth)",
        ],
    ]
    for r_i, row in enumerate(summary_rows, start=5):
        ws_sum.append(row)
        for c_i in range(1, len(sum_headers) + 1):
            cell = ws_sum.cell(row=r_i, column=c_i)
            cell.font = Font(name="Arial", size=10, bold=(c_i in (1, 3, 8)))
            cell.border = BORDER
            if r_i % 2 == 1:
                cell.fill = ALT_FILL
            if c_i in (3, 4, 5, 6, 7):
                cell.number_format = "0.000" if r_i == 10 else "0.00"
                cell.alignment = Alignment(horizontal="right")
            elif c_i == 8:
                cell.number_format = "0.00"
                cell.alignment = Alignment(horizontal="right")
            elif c_i == 2:
                cell.alignment = Alignment(horizontal="center")

    # 1. Webcam + GPU sheet
    write_records_sheet(
        wb,
        "Webcam_GPU_40",
        ["Frame", "YOLO26s+BoT-SORT (ms)", "MediaPipe Hands (ms)", "Draw Guidance (ms)", "JPEG75+Base64 (ms)", "E2E Total (ms)"],
        [
            [r["frame"], r["yolo_ms"], r["mediapipe_ms"], r["draw_ms"], r["encode_ms"], r["e2e_ms"]]
            for r in data["gpu_records"]
        ],
    )

    # 2. ESP32-S3 + GPU sheet
    write_records_sheet(
        wb,
        "ESP32_S3_GPU_40",
        [
            "Frame",
            "Wi-Fi Transfer (ms)",
            "Decode + Rot90 (ms)",
            "YOLO26s+BoT-SORT (ms)",
            "MediaPipe Hands (ms)",
            "Draw Guidance (ms)",
            "JPEG75+Base64 (ms)",
            "AI Only (ms)",
            "E2E Total (ms)",
            "JPEG Size (KB)",
        ],
        [
            [
                r["frame"],
                r["net_ms"],
                r["decode_rot_ms"],
                r["yolo_ms"],
                r["mediapipe_ms"],
                r["draw_ms"],
                r["encode_ms"],
                r["ai_only_ms"],
                r["e2e_ms"],
                r["jpeg_kb"],
            ]
            for r in data["esp32_records"]
        ],
    )

    # 3. CPU Baseline sheet
    write_records_sheet(
        wb,
        "CPU_Baseline_15",
        ["Frame", "YOLO26s+BoT-SORT (ms)", "MediaPipe Hands (ms)", "Draw Guidance (ms)", "JPEG90+Base64 (ms)", "E2E Total (ms)"],
        [
            [r["frame"], r["yolo_ms"], r["mediapipe_ms"], r["draw_ms"], r["encode_ms"], r["e2e_ms"]]
            for r in data["cpu_records"]
        ],
    )

    # 4. TTS Cache sheet
    phrases = [
        "Di chuyển tay sang trái một chút",
        "Di chuyển tay sang phải một chút",
        "Đưa tay lên trên để tới chai nước",
        "Tay bạn đã chạm tới chai nước",
    ]
    ws_tts = wb.create_sheet("TTS_Cache_4")
    tts_headers = ["STT", "Câu chỉ dẫn tiếng Việt", "Cold gTTS (ms)", "RAM Cache Hit (ms)"]
    ws_tts.append(tts_headers)
    style_header(ws_tts, 1, len(tts_headers))
    for i, (ph, cold, hit) in enumerate(zip(phrases, data["tts_cold_ms"], data["tts_hit_ms"]), start=1):
        ws_tts.append([i, ph, cold, hit])
        for c_i in range(1, 5):
            cell = ws_tts.cell(row=i + 1, column=c_i)
            cell.font = Font(name="Arial", size=10)
            cell.border = BORDER
            if c_i == 3:
                cell.number_format = "0.00"
            elif c_i == 4:
                cell.number_format = "0.0000"
    ws_tts.append(["Mean", "Trung bình (n=4)", "=AVERAGE(C2:C5)", "=AVERAGE(D2:D5)"])
    for c_i in range(1, 5):
        cell = ws_tts.cell(row=6, column=c_i)
        cell.font = Font(name="Arial", size=10, bold=True)
        cell.fill = SUB_FILL
        cell.border = BORDER
        if c_i == 3:
            cell.number_format = "0.00"
        elif c_i == 4:
            cell.number_format = "0.0000"
    autofit(ws_tts)
    autofit(ws_sum, min_w=14, max_w=54)

    wb.save(str(OUT_XLSX))
    print(f"EXCEL_EXPORTED_OK: {OUT_XLSX}")


if __name__ == "__main__":
    main()
