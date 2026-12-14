# AIris Architecture & Data Contracts

Tài liệu này định nghĩa **Single Source of Truth** cho toàn bộ cấu trúc dữ liệu JSON, WebSocket payload và REST API giữa 4 thành viên.  
Bất kỳ thay đổi nào ở `backend/schemas.py` phải được đồng bộ sang `frontend/src/types/contracts.ts`.

---

## 1. Kiến trúc Tổng thể (Thin-Edge / Fat-PC)

```text
[ESP32-S3 CAM] --(HTTP MJPEG over Wi-Fi LAN)--> [CameraService (TV1)]
[Laptop Webcam] --(OpenCV Capture)-----------> [CameraService (TV1)]
                                                       │
                                                       ▼
                                          [LatestFrameBuffer (size=1)]
                                                       │
                          ┌────────────────────────────┴────────────────────────────┐
                          ▼                                                         ▼
            [ActiveGuidanceService (TV2)]                             [SceneDescriptionService (TV3)]
         (YOLO + MediaPipe + EMA + Depth)                             (BLIP local + Groq / Fallback)
                          │                                                         │
                          └──────────────────► [StateMachine (TV4)] ◄───────────────┘
                                                       │
           [VoiceController (TV3)] ────────────────────┤────────────────────► [AudioDispatcher (TV3)]
           (PC Mic + VAD + Whisper)                    │                      (Priority P0/P1/P2 + TTS/Beep)
                                                       ▼
                                         [FastAPI WebSocket Hub (main.py)]
                                                       │
                                                       ▼
                                            [React Dashboard (TV4)]
```

---

## 2. Core Enums

- `SystemMode`: `"IDLE" | "ACTIVE_GUIDANCE" | "SCENE_DESCRIPTION"`
- `CameraSource`: `"esp32" | "webcam" | "mock"`
- `CameraFacing`: `"away"` (ESP32-S3 gắn trên kính nhìn ra ngoài) | `"user"` (Webcam laptop nhìn vào người dùng)
- `AudioPriority`: `0` (`P0_EMERGENCY`), `1` (`P1_GUIDANCE`), `2` (`P2_SCENE_INFO`)

---

## 3. Data Contracts (`backend/schemas.py` ↔ `frontend/src/types/contracts.ts`)

### 3.1 `FramePacket` (TV1 → Buffer → TV2 / TV3 / Frontend)
```json
{
  "frame_id": 1024,
  "timestamp": 1734200000.123,
  "width": 640,
  "height": 480,
  "source": "esp32",
  "camera_facing": "away",
  "fps": 24.5,
  "is_stale": false
}
```
*(Ghi chú: Dữ liệu ảnh thực `numpy.ndarray` được giữ trong bộ nhớ nội bộ của `FramePacket` / `LatestFrameBuffer`, chỉ encode JPEG/base64 khi gửi lên Frontend qua WebSocket.)*

### 3.2 `GuidanceOutput` (TV2 → StateMachine → TV3 Audio & TV4 UI)
```json
{
  "timestamp": 1734200000.150,
  "target_label": "bottle",
  "target_detected": true,
  "hand_detected": true,
  "target_bbox": [240.0, 180.0, 340.0, 360.0],
  "hand_bbox": [120.0, 260.0, 220.0, 380.0],
  "hand_landmarks": [[0.25, 0.65], [0.27, 0.62]],
  "dx": 0.22,
  "dy": -0.08,
  "depth_ratio": 0.48,
  "direction_hint": "RIGHT_FORWARD",
  "instruction_text": "Di chuyển tay sang phải và đưa tới trước",
  "is_grasped": false,
  "ema_applied": true,
  "latency_ms": 28.4
}
```

### 3.3 `SceneOutput` (TV3 → StateMachine → TV3 Audio & TV4 UI)
```json
{
  "timestamp": 1734200001.200,
  "raw_caption": "a wooden table with a glass cup and a sharp knife near the edge",
  "summary_text": "Cảnh báo: Có dao sắc gần mép bàn phía trước. Trên bàn gỗ có một cốc thủy tinh.",
  "safety_alert": "Có dao sắc gần mép bàn phía trước",
  "used_offline_fallback": false,
  "latency_ms": 620.5
}
```

### 3.4 `VoiceCommandEvent` (TV3 → StateMachine → TV4 LiveTranscript)
```json
{
  "timestamp": 1734200002.000,
  "speaker": "user",
  "transcript": "tìm chai nước",
  "intent": "FIND_OBJECT",
  "target_object": "bottle",
  "confidence": 0.94,
  "language": "vi"
}
```

---

## 4. REST & WebSocket API (`backend/main.py`)

| Method / Proto | Endpoint | Mô tả |
| :--- | :--- | :--- |
| `GET` | `/api/health` | Kiểm tra trạng thái hệ thống, mode hiện tại, camera source |
| `POST` | `/api/mode` | Chuyển chế độ: `{"mode": "IDLE" \| "ACTIVE_GUIDANCE" \| "SCENE_DESCRIPTION", "target_object": "bottle"}` |
| `POST` | `/api/camera/switch` | Hot-swap camera: `{"source": "esp32" \| "webcam" \| "mock", "stream_url": "..."}` |
| `POST` | `/api/scene/describe` | Kích hoạt mô tả bối cảnh 1 lần ngay lập tức |
| `POST` | `/api/voice/command` | Giả lập / gửi lệnh thoại từ UI (Push-to-Talk hoặc text command) |
| `GET` / `PATCH` | `/api/tuning` | Đọc / cập nhật live các tham số EMA alpha, deadzone, depth_threshold |
| `WS` | `/ws/stream` | Stream real-time frame (JPEG base64), `GuidanceOutput`, `SceneOutput`, `VoiceCommandEvent`, `SystemState` |
