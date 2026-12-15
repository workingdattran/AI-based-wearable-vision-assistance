/*
 * ============================================================================
 * AIris Firmware — ESP32-CAM / ESP32-S3 CAM (OV3660 / OV2640 + PSRAM) MJPEG
 * ============================================================================
 * Hardware: ESP32-CAM (AI-Thinker) or ESP32-S3 CAM with OV3660 / OV2640 + PSRAM
 *           (Thin-Edge: Video ONLY — no mic/speaker on ESP32)
 *
 * Arduino IDE Board Settings:
 *   [Option A - AI-Thinker ESP32-CAM (DEFAULT)]
 *     - Board: "AI Thinker ESP32-CAM"
 *     - Partition Scheme: "Huge APP (3MB No OTA/1MB SPIFFS)"
 *     - Flash Frequency: "80MHz" | Flash Mode: "QIO"
 *   [Option B - ESP32-S3 CAM]
 *     - Board: "ESP32S3 Dev Module" (or "XIAO_ESP32S3")
 *     - PSRAM: "OPI PSRAM"
 *     - Partition Scheme: "Huge APP (3MB No OTA/1MB SPIFFS)"
 *
 * Endpoints:
 *   - Port 81: http://<ESP32_IP>:81/stream         (HTTP MJPEG stream)
 *   - Port 80: http://<ESP32_IP>/control?res=qvga  (Drop to QVGA 320x240)
 *   - Port 80: http://<ESP32_IP>/control?res=vga   (Restore VGA 640x480)
 *   - Port 80: http://<ESP32_IP>/control?var=vflip&val=1
 *   - Port 80: http://<ESP32_IP>/control?var=quality&val=14
 *   - Port 80: http://<ESP32_IP>/status            (JSON health, sensor & RSSI)
 * ============================================================================
 */

#include "esp_camera.h"
#include "esp_http_server.h"
#include "esp_timer.h"
#include <WiFi.h>

// ============================================================================
// 1. WI-FI CONFIGURATION (Update with your LAN credentials)
// ============================================================================
const char *WIFI_SSID = "T4";
const char *WIFI_PASSWORD = "123456789";

// Optional: uncomment to assign a static IP for consistent AIris connection
// #define USE_STATIC_IP
#ifdef USE_STATIC_IP
IPAddress LOCAL_IP(192, 168, 1, 100);
IPAddress GATEWAY(192, 168, 1, 1);
IPAddress SUBNET(255, 255, 255, 0);
#endif

// ============================================================================
// 2. CAMERA BOARD PINOUT SELECTION
// ============================================================================
// Uncomment EXACTLY ONE board below:
#define CAMERA_MODEL_AI_THINKER          // Classic ESP32-CAM (AI-Thinker + OV3660/OV2640)
// #define CAMERA_MODEL_ESP32S3_EYE      // Freenove ESP32-S3-WROOM CAM / ESP32-S3-EYE
// #define CAMERA_MODEL_XIAO_ESP32S3     // Seeed Studio XIAO ESP32S3 Sense

#if defined(CAMERA_MODEL_AI_THINKER)
  #define PWDN_GPIO_NUM  32
  #define RESET_GPIO_NUM -1
  #define XCLK_GPIO_NUM   0
  #define SIOD_GPIO_NUM  26
  #define SIOC_GPIO_NUM  27

  #define Y9_GPIO_NUM    35
  #define Y8_GPIO_NUM    34
  #define Y7_GPIO_NUM    39
  #define Y6_GPIO_NUM    36
  #define Y5_GPIO_NUM    21
  #define Y4_GPIO_NUM    19
  #define Y3_GPIO_NUM    18
  #define Y2_GPIO_NUM     5
  #define VSYNC_GPIO_NUM 25
  #define HREF_GPIO_NUM  23
  #define PCLK_GPIO_NUM  22
#elif defined(CAMERA_MODEL_ESP32S3_EYE)
  #define PWDN_GPIO_NUM  -1
  #define RESET_GPIO_NUM -1
  #define XCLK_GPIO_NUM  15
  #define SIOD_GPIO_NUM   4
  #define SIOC_GPIO_NUM   5

  #define Y9_GPIO_NUM    16
  #define Y8_GPIO_NUM    17
  #define Y7_GPIO_NUM    18
  #define Y6_GPIO_NUM    12
  #define Y5_GPIO_NUM    10
  #define Y4_GPIO_NUM     8
  #define Y3_GPIO_NUM     9
  #define Y2_GPIO_NUM    11
  #define VSYNC_GPIO_NUM  6
  #define HREF_GPIO_NUM   7
  #define PCLK_GPIO_NUM  13
#elif defined(CAMERA_MODEL_XIAO_ESP32S3)
  #define PWDN_GPIO_NUM  -1
  #define RESET_GPIO_NUM -1
  #define XCLK_GPIO_NUM  10
  #define SIOD_GPIO_NUM  40
  #define SIOC_GPIO_NUM  39

  #define Y9_GPIO_NUM    48
  #define Y8_GPIO_NUM    11
  #define Y7_GPIO_NUM    12
  #define Y6_GPIO_NUM    14
  #define Y5_GPIO_NUM    16
  #define Y4_GPIO_NUM    18
  #define Y3_GPIO_NUM    17
  #define Y2_GPIO_NUM    15
  #define VSYNC_GPIO_NUM 38
  #define HREF_GPIO_NUM  47
  #define PCLK_GPIO_NUM  13
#endif

// ============================================================================
// 3. MJPEG STREAMING CONSTANTS & SERVER HANDLES
// ============================================================================
#define PART_BOUNDARY "123456789000000000000987654321"
static const char *STREAM_CONTENT_TYPE =
    "multipart/x-mixed-replace;boundary=" PART_BOUNDARY;
static const char *STREAM_BOUNDARY = "\r\n--" PART_BOUNDARY "\r\n";
static const char *STREAM_PART =
    "Content-Type: image/jpeg\r\nContent-Length: %u\r\nX-Timestamp: %lld\r\n\r\n";

static httpd_handle_t control_httpd = NULL;
static httpd_handle_t stream_httpd = NULL;

static unsigned long last_wifi_check_ms = 0;
static const unsigned long WIFI_CHECK_INTERVAL_MS = 3000;

// ============================================================================
// 4. HTTP HANDLERS
// ============================================================================

/**
 * Port 81: GET /stream
 * Continuously streams JPEG frames with minimal latency (CAMERA_GRAB_LATEST).
 */
static esp_err_t stream_handler(httpd_req_t *req) {
  camera_fb_t *fb = NULL;
  esp_err_t res = ESP_OK;
  char part_buf[128];

  res = httpd_resp_set_type(req, STREAM_CONTENT_TYPE);
  if (res != ESP_OK) {
    return res;
  }

  httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");
  httpd_resp_set_hdr(req, "Cache-Control", "no-cache, no-store, must-revalidate");

  while (true) {
    fb = esp_camera_fb_get();
    if (!fb) {
      Serial.println("[STREAM] Camera capture failed");
      res = ESP_FAIL;
      break;
    }

    int64_t ts_us = esp_timer_get_time();
    size_t hlen = snprintf(
        part_buf, sizeof(part_buf), STREAM_PART, (unsigned int)fb->len, ts_us);

    res = httpd_resp_send_chunk(req, STREAM_BOUNDARY, strlen(STREAM_BOUNDARY));
    if (res == ESP_OK) {
      res = httpd_resp_send_chunk(req, part_buf, hlen);
    }
    if (res == ESP_OK) {
      res = httpd_resp_send_chunk(req, (const char *)fb->buf, fb->len);
    }

    esp_camera_fb_return(fb);
    fb = NULL;

    if (res != ESP_OK) {
      Serial.println("[STREAM] Client disconnected");
      break;
    }
  }

  return res;
}

/**
 * Port 80: GET /control
 * Supports:
 *   - /control?res=qvga   -> 320x240 (Auto-Degrade target)
 *   - /control?res=vga    -> 640x480 (Default target)
 *   - /control?var=framesize&val=<int>
 *   - /control?var=quality&val=<10..63>
 *   - /control?var=hmirror&val=<0|1>
 *   - /control?var=vflip&val=<0|1>
 */
static esp_err_t control_handler(httpd_req_t *req) {
  char query[128] = {0};
  char param_res[16] = {0};
  char param_var[32] = {0};
  char param_val[16] = {0};

  httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");

  if (httpd_req_get_url_query_str(req, query, sizeof(query)) != ESP_OK) {
    httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Missing query parameters");
    return ESP_FAIL;
  }

  sensor_t *s = esp_camera_sensor_get();
  if (!s) {
    httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "Camera sensor unavailable");
    return ESP_FAIL;
  }

  int status = 0;

  // Shorthand resolution switch: ?res=qvga or ?res=vga
  if (httpd_query_key_value(query, "res", param_res, sizeof(param_res)) == ESP_OK) {
    if (strcmp(param_res, "qvga") == 0) {
      status = s->set_framesize(s, FRAMESIZE_QVGA);
      Serial.println("[CONTROL] Resolution -> QVGA (320x240)");
    } else if (strcmp(param_res, "vga") == 0) {
      status = s->set_framesize(s, FRAMESIZE_VGA);
      Serial.println("[CONTROL] Resolution -> VGA (640x480)");
    } else {
      httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Unsupported res (use qvga or vga)");
      return ESP_FAIL;
    }
  } else if (httpd_query_key_value(query, "var", param_var, sizeof(param_var)) == ESP_OK &&
             httpd_query_key_value(query, "val", param_val, sizeof(param_val)) == ESP_OK) {
    int val = atoi(param_val);
    if (strcmp(param_var, "framesize") == 0) {
      status = s->set_framesize(s, (framesize_t)val);
    } else if (strcmp(param_var, "quality") == 0) {
      val = constrain(val, 10, 63);
      status = s->set_quality(s, val);
    } else if (strcmp(param_var, "hmirror") == 0) {
      status = s->set_hmirror(s, val ? 1 : 0);
    } else if (strcmp(param_var, "vflip") == 0) {
      status = s->set_vflip(s, val ? 1 : 0);
    } else if (strcmp(param_var, "brightness") == 0) {
      status = s->set_brightness(s, constrain(val, -2, 2));
    } else {
      httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Unknown var parameter");
      return ESP_FAIL;
    }
  } else {
    httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Expected ?res=... or ?var=...&val=...");
    return ESP_FAIL;
  }

  if (status != 0) {
    httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "Sensor update failed");
    return ESP_FAIL;
  }

  httpd_resp_set_type(req, "application/json");
  const char *ok_json = "{\"ok\":true}";
  return httpd_resp_send(req, ok_json, strlen(ok_json));
}

/**
 * Port 80: GET /status
 * Returns camera sensor state, Wi-Fi RSSI, and free PSRAM.
 */
static const char *getSensorName(sensor_t *s) {
  if (!s) return "NONE";
  if (s->id.PID == OV3660_PID) return "OV3660";
  if (s->id.PID == OV2640_PID) return "OV2640";
  return "OTHER";
}

static esp_err_t status_handler(httpd_req_t *req) {
  sensor_t *s = esp_camera_sensor_get();
  char json_buf[288];
  snprintf(
      json_buf,
      sizeof(json_buf),
      "{\"ok\":true,\"sensor\":\"%s\",\"ip\":\"%s\",\"rssi\":%d,\"framesize\":%d,\"quality\":%d,\"free_psram\":%u}",
      getSensorName(s),
      WiFi.localIP().toString().c_str(),
      WiFi.RSSI(),
      s ? (int)s->status.framesize : -1,
      s ? (int)s->status.quality : -1,
      (unsigned int)ESP.getFreePsram());

  httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");
  httpd_resp_set_type(req, "application/json");
  return httpd_resp_send(req, json_buf, strlen(json_buf));
}

// ============================================================================
// 5. SERVER & CAMERA INITIALIZATION
// ============================================================================
static void startCameraServers() {
  // Control Server (Port 80)
  httpd_config_t ctrl_config = HTTPD_DEFAULT_CONFIG();
  ctrl_config.server_port = 80;
  ctrl_config.ctrl_port = 32768;

  httpd_uri_t control_uri = {
      .uri = "/control", .method = HTTP_GET, .handler = control_handler, .user_ctx = NULL};
  httpd_uri_t status_uri = {
      .uri = "/status", .method = HTTP_GET, .handler = status_handler, .user_ctx = NULL};

  if (httpd_start(&control_httpd, &ctrl_config) == ESP_OK) {
    httpd_register_uri_handler(control_httpd, &control_uri);
    httpd_register_uri_handler(control_httpd, &status_uri);
    Serial.println("[HTTP] Control server started on port 80");
  } else {
    Serial.println("[HTTP] Failed to start control server!");
  }

  // Stream Server (Port 81 — isolated so /control is never blocked by MJPEG)
  httpd_config_t stream_config = HTTPD_DEFAULT_CONFIG();
  stream_config.server_port = 81;
  stream_config.ctrl_port = 32769;
  stream_config.send_wait_timeout = 5;
  stream_config.recv_wait_timeout = 5;

  httpd_uri_t stream_uri = {
      .uri = "/stream", .method = HTTP_GET, .handler = stream_handler, .user_ctx = NULL};

  if (httpd_start(&stream_httpd, &stream_config) == ESP_OK) {
    httpd_register_uri_handler(stream_httpd, &stream_uri);
    Serial.println("[HTTP] MJPEG stream server started on port 81");
  } else {
    Serial.println("[HTTP] Failed to start stream server!");
  }
}

static bool initCamera() {
  camera_config_t config;
  config.ledc_channel = LEDC_CHANNEL_0;
  config.ledc_timer = LEDC_TIMER_0;
  config.pin_d0 = Y2_GPIO_NUM;
  config.pin_d1 = Y3_GPIO_NUM;
  config.pin_d2 = Y4_GPIO_NUM;
  config.pin_d3 = Y5_GPIO_NUM;
  config.pin_d4 = Y6_GPIO_NUM;
  config.pin_d5 = Y7_GPIO_NUM;
  config.pin_d6 = Y8_GPIO_NUM;
  config.pin_d7 = Y9_GPIO_NUM;
  config.pin_xclk = XCLK_GPIO_NUM;
  config.pin_pclk = PCLK_GPIO_NUM;
  config.pin_vsync = VSYNC_GPIO_NUM;
  config.pin_href = HREF_GPIO_NUM;
  config.pin_sccb_sda = SIOD_GPIO_NUM;
  config.pin_sccb_scl = SIOC_GPIO_NUM;
  config.pin_pwdn = PWDN_GPIO_NUM;
  config.pin_reset = RESET_GPIO_NUM;

  config.xclk_freq_hz = 20000000;
  config.pixel_format = PIXFORMAT_JPEG;

  // Mandatory AIris requirements: PSRAM, fb_count = 2, CAMERA_GRAB_LATEST, VGA, quality 12-15
  if (psramFound()) {
    config.frame_size = FRAMESIZE_VGA;       // 640x480 default
    config.jpeg_quality = 14;                // 12..15 sweet spot (tuned for OV3660 JPEG size & FPS)
    config.fb_count = 2;                     // Double buffering in PSRAM
    config.fb_location = CAMERA_FB_IN_PSRAM;
    config.grab_mode = CAMERA_GRAB_LATEST;   // Always drop stale frame on-chip
    Serial.printf("[CAM] PSRAM detected (%u bytes free). VGA + fb_count=2 + GRAB_LATEST.\n",
                  (unsigned int)ESP.getFreePsram());
  } else {
    // Graceful fallback if PSRAM was not enabled in board settings
    config.frame_size = FRAMESIZE_QVGA;
    config.jpeg_quality = 15;
    config.fb_count = 1;
    config.fb_location = CAMERA_FB_IN_DRAM;
    config.grab_mode = CAMERA_GRAB_WHEN_EMPTY;
    Serial.println("[CAM] WARNING: PSRAM not found! Falling back to QVGA in DRAM.");
  }

  esp_err_t err = esp_camera_init(&config);
  if (err != ESP_OK) {
    Serial.printf("[CAM] Init failed with error 0x%x\n", err);
    return false;
  }

  // Sensor-specific tuning (OV3660 requires vflip=1, brightness+1, saturation-2)
  sensor_t *s = esp_camera_sensor_get();
  if (s) {
    Serial.printf("[CAM] Detected sensor: %s (PID=0x%04x)\n", getSensorName(s), s->id.PID);
    if (s->id.PID == OV3660_PID) {
      s->set_vflip(s, 1);        // OV3660 image is inverted by default
      s->set_brightness(s, 1);   // Boost indoor brightness slightly
      s->set_saturation(s, -2);  // Reduce OV3660 color oversaturation
      s->set_framesize(s, psramFound() ? FRAMESIZE_VGA : FRAMESIZE_QVGA);
      Serial.println("[CAM] Applied OV3660 tuning (vflip=1, brightness=+1, saturation=-2).");
    }
    s->set_gain_ctrl(s, 1);
    s->set_exposure_ctrl(s, 1);
    s->set_whitebal(s, 1);
    s->set_awb_gain(s, 1);
    s->set_aec2(s, 1);
  }
  return true;
}

static void connectWiFi() {
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);          // Disable modem sleep for lowest MJPEG latency
  WiFi.setAutoReconnect(true);

#ifdef USE_STATIC_IP
  WiFi.config(LOCAL_IP, GATEWAY, SUBNET);
#endif

  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  Serial.printf("[WIFI] Connecting to %s", WIFI_SSID);

  unsigned long start_ms = millis();
  while (WiFi.status() != WL_CONNECTED && (millis() - start_ms) < 15000) {
    delay(300);
    Serial.print(".");
  }
  Serial.println();

  if (WiFi.status() == WL_CONNECTED) {
    Serial.printf("[WIFI] Connected! IP: %s | RSSI: %d dBm\n",
                  WiFi.localIP().toString().c_str(),
                  WiFi.RSSI());
    Serial.printf("[AIRIS] Stream URL : http://%s:81/stream\n",
                  WiFi.localIP().toString().c_str());
    Serial.printf("[AIRIS] Control URL: http://%s/control?res=qvga\n",
                  WiFi.localIP().toString().c_str());
  } else {
    Serial.println("[WIFI] Initial connect timed out. Will retry in loop().");
  }
}

// ============================================================================
// 6. ARDUINO ENTRY POINTS
// ============================================================================
void setup() {
  Serial.begin(115200);
  Serial.setDebugOutput(false);
  delay(500);
  Serial.println("\n=== AIris ESP32-S3 CAM Booting ===");

  if (!initCamera()) {
    Serial.println("[FATAL] Camera init failed. Restarting in 5s...");
    delay(5000);
    ESP.restart();
  }

  connectWiFi();
  startCameraServers();
}

void loop() {
  // Background Wi-Fi reconnect watchdog
  unsigned long now_ms = millis();
  if (now_ms - last_wifi_check_ms >= WIFI_CHECK_INTERVAL_MS) {
    last_wifi_check_ms = now_ms;
    if (WiFi.status() != WL_CONNECTED) {
      Serial.println("[WIFI] Connection lost. Reconnecting...");
      WiFi.disconnect();
      WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    }
  }
  delay(100);
}
