# AIris — Hệ thống Kính Trợ Lý Thị Giác Thời Gian Thực (ESP32-S3 CAM + FastAPI + React)

**AIris** là hệ thống trợ lý thị giác thời gian thực dành cho người khiếm thị theo kiến trúc **Thin-Edge / Fat-PC**:
- **Thin-Edge (Kính đeo):** Chỉ dùng duy nhất **ESP32-S3 CAM (OV2640 + OPI PSRAM)** truyền luồng HTTP MJPEG qua Wi-Fi LAN (không dùng mic/loa trên ESP32).
- **Fat-PC (Máy tính):** Xử lý toàn bộ AI Vision (**YOLO26s / YOLOv8s + MediaPipe Hands + BLIP + Groq Llama 3**), nhận diện giọng nói (**Mic PC + WebRTC VAD + Faster-Whisper offline**), tổng hợp giọng nói (**Edge-TTS + Pyttsx3 fallback + Proximity Beeps**) và **PC Dashboard** (React + TypeScript + Vite + Tailwind CSS).

---

## 1. Ba chế độ cốt lõi (3 Core Modes)

1. **Active Guidance Mode (Dẫn đường chạm vật thể 3D):**
   - Nhận tên vật thể Tiếng Việt/Tiếng Anh (VD: *"tìm chai nước"* → `bottle`).
   - Kết hợp **YOLO26s** (tự fallback **YOLOv8s**) + **MediaPipe Hands** + **EMA Smoothing** ($\alpha = 0.30$) + **Hysteresis / Deadzone** (`8%`) + **Depth Heuristic** (trục Z) + tự động chuẩn hóa trục X theo `camera_facing` (`away` / `user`).
   - Xác nhận chạm mục tiêu khi $\text{IoU} > 0.15$ hoặc khoảng cách tâm $< 0.08$ trong 3 frame liên tiếp → phát chuông và thông báo ưu tiên **P1**.
2. **Scene Description Mode (Mô tả khung cảnh & Cảnh báo an toàn):**
   - Chạy **BLIP** cục bộ + **Groq API (Llama 3)** với `timeout = 3.0s` theo nguyên tắc **Safety-First** (cảnh báo vật cản/nguy hiểm ở câu đầu tiên, ưu tiên **P0 barge-in**).
   - **Offline Fallback bắt buộc:** Tự chuyển sang bộ tạo câu cảnh báo cục bộ từ BLIP + YOLO khi mất mạng hoặc timeout, tuyệt đối không crash.
3. **Handsfree Voice Mode (Điều khiển rảnh tay 100% trên PC):**
   - **Mic PC + WebRTC VAD + Push-to-Talk (giữ phím `Space`)** + **Faster-Whisper offline** + **Intent Parser Việt/Anh**.
   - **AudioDispatcher** với hàng đợi 3 mức ưu tiên: **P0** (nguy hiểm / Watchdog, ngắt ngang) > **P1** (xác nhận lệnh & chạm vật) > **P2** (chỉ dẫn hướng & mô tả cảnh) + **Audio Cues** (tiếng bíp tăng tần số khi tay tiến sát vật thể).

---

## 2. Cấu trúc thư mục

```text
airis-esp32/
├── firmware/esp32_s3_mjpeg/esp32_s3_mjpeg.ino   # Firmware ESP32-S3 CAM (PSRAM, fb_count=2, GRAB_LATEST)
├── backend/
│   ├── main.py                                  # FastAPI REST + WebSocket + /video_feed MJPEG
│   ├── config.py                                # Cấu hình tập trung & LiveTuningConfig
│   ├── schemas.py                               # Data Contracts (Pydantic v2)
│   ├── core/
│   │   ├── frame_buffer.py                      # LatestFrameBuffer (Drop-Oldest, size=1)
│   │   └── state_machine.py                     # Điều phối IDLE / ACTIVE_GUIDANCE / SCENE_DESCRIPTION
│   ├── services/
│   │   ├── camera_service.py                    # Module 1: ESP32-S3 / Webcam, Hot-swap, Watchdog 2.5s, Auto-QVGA
│   │   ├── active_guidance.py                   # Module 2: YOLO + MediaPipe + EMA + Depth Heuristic
│   │   ├── scene_description.py                 # Module 3A: BLIP + Groq + Offline Fallback
│   │   ├── voice_controller.py                  # Module 3B: Mic PC + WebRTC VAD + Whisper + Intent Parser
│   │   └── audio_dispatcher.py                  # Module 3C: P0/P1/P2 Queue + Edge-TTS/Pyttsx3 + Beep Cues
│   ├── tests/                                   # Script test độc lập từng giai đoạn
│   ├── ablate.py                                # Benchmark FPS, latency từng khâu & ablation bật/tắt EMA
│   └── requirements.txt
└── frontend/                                    # Module 4: React + TypeScript + Vite + Tailwind Dashboard
```

---

## 3. Nạp Firmware ESP32-CAM / ESP32-S3 CAM (OV3660 / OV2640)

1. Mở [esp32_s3_mjpeg.ino](firmware/esp32_s3_mjpeg/esp32_s3_mjpeg.ino) bằng **Arduino IDE 2.x** (đã cài gói board `esp32` của Espressif).
2. Điền `WIFI_SSID` và `WIFI_PASSWORD` cùng mạng LAN với PC.
3. Chọn đúng macro board ở mục `2. CAMERA BOARD PINOUT SELECTION` trong file `.ino`:
   - **ESP32-CAM AI-Thinker + OV3660 (mặc định):** giữ `#define CAMERA_MODEL_AI_THINKER`.
     - **Tools → Board:** `AI Thinker ESP32-CAM`
     - **Tools → Partition Scheme:** `Huge APP (3MB No OTA/1MB SPIFFS)`
   - **ESP32-S3 CAM (nếu dùng S3):** đổi sang `#define CAMERA_MODEL_ESP32S3_EYE` (hoặc `CAMERA_MODEL_XIAO_ESP32S3`), chọn **PSRAM:** `OPI PSRAM`.
   - *(Firmware tự động phát hiện cảm biến **OV3660** để bật `vflip=1`, `brightness=+1`, `saturation=-2` và `jpeg_quality=14`.)*
4. Nạp code, mở **Serial Monitor (`115200 baud`)** để xem cảm biến phát hiện (`OV3660`) và lấy địa chỉ IP (VD: `192.168.1.100`):
   - Luồng MJPEG: `http://<ESP32_IP>:81/stream`
   - Điều khiển độ phân giải / lật ảnh: `http://<ESP32_IP>/control?res=qvga` hoặc `?var=vflip&val=0`

---

## 4. Cài đặt & Chạy trên Windows (PowerShell)

**Yêu cầu:** Python `3.10+`, Node.js `18+`.

```powershell
cd airis-esp32

# 1. Tạo môi trường ảo Python & cài Backend dependencies
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install --upgrade pip
pip install -r backend\requirements.txt

# 2. Tạo file .env (tùy chọn điền GROQ_API_KEY & AIRIS_ESP32_IP)
Copy-Item .env.example .env

# 3. Cài Frontend dependencies
cd frontend
npm install
cd ..
```

**Chạy hệ thống (2 cửa sổ Terminal):**
```powershell
# Terminal 1 (Backend FastAPI)
.\.venv\Scripts\Activate.ps1
uvicorn backend.main:app --host 0.0.0.0 --port 8000

# Terminal 2 (Frontend React Dashboard)
cd frontend
npm run dev
```
Truy cập PC Dashboard tại: **http://localhost:5173**

---

## 5. Cài đặt & Chạy trên macOS (zsh)

**Yêu cầu:** Python `3.10+`, Node.js `18+`, Homebrew (`portaudio` cho `sounddevice`).

```bash
cd airis-esp32

# 1. Cài PortAudio (nếu chưa có)
brew install portaudio

# 2. Tạo venv & cài Backend dependencies
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r backend/requirements.txt

# 3. Tạo file .env
cp .env.example .env

# 4. Cài Frontend dependencies
cd frontend && npm install && cd ..
```

**Chạy hệ thống (2 cửa sổ Terminal):**
```bash
# Terminal 1 (Backend FastAPI)
source .venv/bin/activate
uvicorn backend.main:app --host 0.0.0.0 --port 8000

# Terminal 2 (Frontend React Dashboard)
cd frontend && npm run dev
```
*(Lưu ý macOS: Cấp quyền Microphone & Camera cho Terminal/VS Code trong **System Settings → Privacy & Security**.)*

---

## 6. Lệnh giọng nói hỗ trợ (Tiếng Việt & Tiếng Anh)

| Ý định (`intent`) | Câu lệnh Tiếng Việt ví dụ | Câu lệnh Tiếng Anh ví dụ |
|---|---|---|
| `START_ACTIVE_GUIDANCE` | *"tìm chai nước"*, *"lấy giúp tôi cái cốc"*, *"điện thoại đâu rồi"* | *"find my bottle"*, *"locate cell phone"* |
| `SWITCH_SCENE` | *"mô tả cảnh"*, *"xung quanh có gì"*, *"phía trước có gì"* | *"describe scene"*, *"what is ahead"* |
| `TOGGLE_CAM` | *"đổi camera"*, *"chuyển webcam"*, *"chuyển ESP"* | *"switch camera"*, *"toggle camera"* |
| `STOP` | *"dừng lại"*, *"tạm dừng"* | *"stop"*, *"pause"*, *"idle"* |
| `CONFIRM_YES` / `CONFIRM_NO` | *"có"*, *"đúng rồi"* / *"không"*, *"hủy"* | *"yes"*, *"confirm"* / *"no"*, *"cancel"* |

> **Môi trường ồn:** Nhấn giữ phím **`Space`** trên Dashboard để dùng **Push-to-Talk** (tạm bỏ qua VAD).

---

## 7. Test độc lập & Benchmark Ablation (`ablate.py`)

```powershell
# Test Module 1 (Camera + Hot-swap + Watchdog)
python -m backend.tests.test_camera --source webcam

# Test Module 2 (Active Guidance: YOLO + MediaPipe + EMA + Depth)
python -m backend.tests.test_active_guidance --target "chai nước"

# Test Module 3 (Intent / Audio Barge-in / Scene Fallback / Voice)
python -m backend.tests.test_phase3 --test intent
python -m backend.tests.test_phase3 --test audio
python -m backend.tests.test_phase3 --test scene
python -m backend.tests.test_phase3 --test voice

# Chạy Benchmark FPS, Latency từng khâu & So sánh bật/tắt EMA
python -m backend.ablate --source webcam --target "chai nước" --frames 100 --output ablation_report.json
# Hoặc chạy kèm đo Scene Description (BLIP + Groq/Fallback):
python -m backend.ablate --source esp32_s3 --ip 192.168.1.100 --frames 100 --include-scene
```

---

## 8. Xử lý sự cố nhanh

- **ESP32-S3 báo `PSRAM not found`:** Kiểm tra lại **Tools → PSRAM → OPI PSRAM** trong Arduino IDE trước khi nạp.
- **Mất mạng / không có `GROQ_API_KEY`:** Hệ thống tự động chạy **Offline Fallback** (BLIP + YOLO) và `pyttsx3` TTS mà không dừng chương trình.
- **Không có micro trên PC:** Backend tự bỏ qua `VoiceController` và bạn vẫn có thể điều khiển đầy đủ bằng nút trên Dashboard hoặc ô **Gõ lệnh giọng nói test**.
