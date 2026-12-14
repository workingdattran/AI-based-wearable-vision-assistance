# AIris — AI-Based Wearable Vision Assistance (ESP32-S3 + PC)

Hệ thống kính AI hỗ trợ người khiếm thị theo kiến trúc **Thin-Edge / Fat-PC**:
- **Thin-Edge (Thiết bị đeo):** Chỉ dùng duy nhất **ESP32-S3 CAM** truyền luồng HTTP MJPEG qua Wi-Fi LAN về PC. **Không** gắn micro/loa trên ESP32.
- **Fat-PC (Trạm xử lý trung tâm):** Chạy toàn bộ AI Vision, thu âm (Mic PC + Whisper STT offline), phát âm thanh (TTS độ trễ thấp + Audio Cues tiếng bíp định hướng) và Dashboard điều khiển. Hỗ trợ **Hot-swap** giữa ESP32-S3 CAM (`camera_facing="away"`) và Webcam laptop (`camera_facing="user"`).

## 1. Phạm vi 3 Chế độ Cốt lõi (Strictly Scoped)
1. **Active Guidance Mode:** YOLO26s/YOLOv8s + MediaPipe Hands + Depth Heuristic (tỉ lệ diện tích bbox tay/vật) + EMA Smoothing dẫn đường 3 chiều (trái/phải, trên/dưới, gần/xa) cho đến khi chạm vật thể.
2. **Scene Description Mode:** BLIP (local) + Groq LLM (Llama 3) tóm tắt bối cảnh theo nguyên tắc **Safety-First** (cảnh báo nguy hiểm trước) + **Offline Fallback** (timeout 3s).
3. **Handsfree Voice Mode:** Mic PC (VAD + Whisper STT offline) + Intent Parser (Việt/Anh) + `AudioDispatcher` (Priority Queue `P0/P1/P2` + TTS + Audio Cues) + Live Transcription trên Dashboard PC.

> ⚠️ **Lưu ý phạm vi:** Không thêm các tính năng ngoài phạm vi (OCR, đếm tiền, GPS, gửi email).

---

## 2. Phân công "Slot-in" cho Nhóm 4 Thành viên (Zero Merge Conflict)

Mỗi thành viên **chỉ chỉnh sửa các file thuộc quyền sở hữu (OWNED FILES)** của mình và làm việc trên đúng nhánh Git được cấp. Các file `[SHARED CORE]` chỉ sửa khi cả nhóm thống nhất và mở PR vào `main`.

| Thành viên | Nhánh Git | Trách nhiệm chính | File sở hữu (ONLY EDIT THESE) |
| :--- | :--- | :--- | :--- |
| **Thành viên 1** | `feat/tv1-esp32-camera` | Firmware ESP32-S3 CAM MJPEG + CameraService (Hot-swap, Flip X, Watchdog 2.5s) | `firmware/esp32_s3_mjpeg/esp32_s3_mjpeg.ino`<br>`backend/services/camera_service.py` |
| **Thành viên 2** | `feat/tv2-active-guidance` | Active Guidance: YOLO + MediaPipe Hands + EMA + Depth Heuristic + đảo tọa độ `away/user` | `backend/services/active_guidance.py` |
| **Thành viên 3** | `feat/tv3-scene-voice` | Scene Description (BLIP + Groq + Offline Fallback) + Voice Controller (VAD/Whisper/Intent) + AudioDispatcher (P0/P1/P2 + TTS/Beep) | `backend/services/scene_description.py`<br>`backend/services/voice_controller.py`<br>`backend/services/audio_dispatcher.py` |
| **Thành viên 4** | `feat/tv4-ui-integration` | State Machine + Script Benchmark `ablate.py` + Toàn bộ Frontend React/TS/Tailwind | `backend/core/state_machine.py`<br>`backend/ablate.py`<br>`frontend/**` |
| **SHARED CORE** | `main` (PR Review) | Cấu hình chung, Data Contracts, FrameBuffer, FastAPI Wiring | `backend/config.py`, `backend/schemas.py`, `backend/core/frame_buffer.py`, `backend/main.py`, `docs/ARCHITECTURE_CONTRACTS.md` |

> Chi tiết Data Contracts JSON & API xem tại: [`docs/ARCHITECTURE_CONTRACTS.md`](docs/ARCHITECTURE_CONTRACTS.md)

---

## 3. Hướng dẫn Chạy Nhanh (Chế độ Khung / Mock chạy ngay lập tức)

### Bước 1: Cấu hình biến môi trường
```bash
cp .env.example .env
# Điền GROQ_API_KEY nếu test Scene Description online (mặc định AIRIS_MOCK_MODE=true chạy không cần key)
```

### Bước 2: Chạy Backend (FastAPI)
```bash
cd backend
python -m venv .venv

# Windows PowerShell:
.venv\Scripts\Activate.ps1
# macOS/Linux:
# source .venv/bin/activate

pip install -r requirements.txt
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```
- API Docs (Swagger): http://localhost:8000/docs
- Health check: http://localhost:8000/api/health

### Bước 3: Chạy Frontend (React + Vite + Tailwind)
Mở terminal thứ 2:
```bash
cd frontend
npm install
npm run dev
```
- Dashboard UI: http://localhost:5173

---

## 4. Quy trình Git Chuẩn cho 4 Thành viên

1. **Clone và chuyển sang nhánh cá nhân:**
   ```bash
   git clone <GITHUB_REPO_URL>
   cd airis-esp32-team
   git checkout feat/tvX-...   # Thay bằng nhánh của bạn
   ```
2. **Code bên trong vùng đánh dấu** `# [START - THÀNH VIÊN X CODE TẠI ĐÂY]` trong file của bạn. Không sửa file của thành viên khác.
3. **Đồng bộ `main` thường xuyên để tránh lệch contract:**
   ```bash
   git fetch origin
   git merge origin/main
   ```
4. **Commit & Push lên nhánh của bạn, sau đó tạo Pull Request vào `main`:**
   ```bash
   git add <your-owned-files>
   git commit -m "feat(tvX): mô tả ngắn gọn thay đổi"
   git push origin feat/tvX-...
   ```

---

## 5. Cấu trúc Thư mục
```text
airis-esp32-team/
├── docs/ARCHITECTURE_CONTRACTS.md
├── firmware/esp32_s3_mjpeg/esp32_s3_mjpeg.ino
├── backend/
│   ├── config.py                  # [SHARED CORE]
│   ├── schemas.py                 # [SHARED CORE]
│   ├── main.py                    # [SHARED CORE]
│   ├── core/
│   │   ├── frame_buffer.py        # [SHARED CORE]
│   │   └── state_machine.py       # [SLOT - TV4]
│   ├── services/
│   │   ├── camera_service.py      # [SLOT - TV1]
│   │   ├── active_guidance.py     # [SLOT - TV2]
│   │   ├── scene_description.py   # [SLOT - TV3]
│   │   ├── voice_controller.py    # [SLOT - TV3]
│   │   └── audio_dispatcher.py    # [SLOT - TV3]
│   └── ablate.py                  # [SLOT - TV4]
└── frontend/                      # [SLOT - TV4]
```
