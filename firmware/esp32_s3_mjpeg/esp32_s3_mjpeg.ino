/*
 * =====================================================================
 * FILE: firmware/esp32_s3_mjpeg/esp32_s3_mjpeg.ino
 * OWNER: Thành viên 1 (ESP32-S3 CAM & Camera Pipeline)
 *
 * ARCHITECTURE CONSTRAINT (Thin-Edge / Fat-PC):
 *   - Thiết bị đeo CHỈ chạy ESP32-S3 CAM stream HTTP MJPEG qua Wi-Fi LAN.
 *   - KHÔNG gắn micro hoặc loa trên ESP32.
 *
 * INPUT CONTRACT:
 *   - HTTP GET  http://<ESP32_IP>:81/stream           -> Multipart MJPEG video
 *   - HTTP GET  http://<ESP32_IP>/control?var=...&val=... -> Live camera tuning
 *
 * OUTPUT CONTRACT:
 *   - Luồng JPEG VGA (640x480) hoặc QVGA (320x240), FPS ổn định >= 15-25 FPS.
 * =====================================================================
 */

#include "esp_camera.h"
#include <WiFi.h>
#include "esp_http_server.h"

// --- Wi-Fi Credentials (Cập nhật theo mạng LAN của nhóm) ---
const char* WIFI_SSID = "YOUR_WIFI_SSID";
const char* WIFI_PASS = "YOUR_WIFI_PASSWORD";

// --- ESP32-S3 CAM Pinout (Mặc định cho XIAO ESP32S3 Sense / Freenove ESP32-S3 WROOM) ---
// Thành viên 1 điều chỉnh lại pinout cho đúng board thực tế của nhóm.
#define PWDN_GPIO_NUM     -1
#define RESET_GPIO_NUM    -1
#define XCLK_GPIO_NUM     15
#define SIOD_GPIO_NUM     4
#define SIOC_GPIO_NUM     5
#define Y9_GPIO_NUM       16
#define Y8_GPIO_NUM       17
#define Y7_GPIO_NUM       18
#define Y6_GPIO_NUM       12
#define Y5_GPIO_NUM       10
#define Y4_GPIO_NUM       8
#define Y3_GPIO_NUM       9
#define Y2_GPIO_NUM       11
#define VSYNC_GPIO_NUM    6
#define HREF_GPIO_NUM     7
#define PCLK_GPIO_NUM     13

#define PART_BOUNDARY "123456789000000000000987654321"
static const char* _STREAM_CONTENT_TYPE = "multipart/x-mixed-replace;boundary=" PART_BOUNDARY;
static const char* _STREAM_BOUNDARY = "\r\n--" PART_BOUNDARY "\r\n";
static const char* _STREAM_PART = "Content-Type: image/jpeg\r\nContent-Length: %u\r\n\r\n";

httpd_handle_t stream_httpd = NULL;
httpd_handle_t control_httpd = NULL;

// =====================================================================
// [START - THÀNH VIÊN 1 CODE TẠI ĐÂY]
// Hướng dẫn:
//   1. Kiểm tra lại định nghĩa chân GPIO cho đúng board ESP32-S3 CAM sử dụng.
//   2. Tối ưu cấu hình PSRAM (fb_count = 2, CAMERA_GRAB_LATEST) và JPEG quality
//      (12-18) để đạt 20-25 FPS ổn định qua Wi-Fi LAN.
//   3. Bổ sung thêm các tham số điều khiển tại control_handler (/control) nếu cần
//      (hmirror, vflip, framesize, quality, brightness).
// =====================================================================

static esp_err_t stream_handler(httpd_req_t *req) {
  camera_fb_t *fb = NULL;
  esp_err_t res = ESP_OK;
  char part_buf[64];

  res = httpd_resp_set_type(req, _STREAM_CONTENT_TYPE);
  if (res != ESP_OK) return res;

  httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");

  while (true) {
    fb = esp_camera_fb_get();
    if (!fb) {
      Serial.println("[ESP32-S3] Camera capture failed");
      res = ESP_FAIL;
    } else {
      size_t hlen = snprintf(part_buf, 64, _STREAM_PART, fb->len);
      res = httpd_resp_send_chunk(req, _STREAM_BOUNDARY, strlen(_STREAM_BOUNDARY));
      if (res == ESP_OK) res = httpd_resp_send_chunk(req, part_buf, hlen);
      if (res == ESP_OK) res = httpd_resp_send_chunk(req, (const char *)fb->buf, fb->len);
      esp_camera_fb_return(fb);
    }
    if (res != ESP_OK) break;
  }
  return res;
}

static esp_err_t control_handler(httpd_req_t *req) {
  char buf[128];
  char variable[32] = {0};
  char value[32] = {0};

  if (httpd_req_get_url_query_str(req, buf, sizeof(buf)) == ESP_OK) {
    if (httpd_query_key_value(buf, "var", variable, sizeof(variable)) == ESP_OK &&
        httpd_query_key_value(buf, "val", value, sizeof(value)) == ESP_OK) {
      int val = atoi(value);
      sensor_t *s = esp_camera_sensor_get();
      int res = 0;

      if (!strcmp(variable, "framesize")) {
        res = s->set_framesize(s, (framesize_t)val); // 5=QVGA, 8=VGA
      } else if (!strcmp(variable, "quality")) {
        res = s->set_quality(s, val);                // 10..63 (lower = better)
      } else if (!strcmp(variable, "hmirror")) {
        res = s->set_hmirror(s, val);
      } else if (!strcmp(variable, "vflip")) {
        res = s->set_vflip(s, val);
      } else {
        res = -1;
      }

      if (res == 0) {
        httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");
        return httpd_resp_send(req, "OK", 2);
      }
    }
  }
  httpd_resp_send_500(req);
  return ESP_FAIL;
}

void startCameraServers() {
  httpd_config_t config = HTTPD_DEFAULT_CONFIG();
  config.server_port = 80;
  httpd_uri_t control_uri = {
    .uri = "/control",
    .method = HTTP_GET,
    .handler = control_handler,
    .user_ctx = NULL
  };
  if (httpd_start(&control_httpd, &config) == ESP_OK) {
    httpd_register_uri_handler(control_httpd, &control_uri);
  }

  config.server_port = 81;
  config.ctrl_port += 1;
  httpd_uri_t stream_uri = {
    .uri = "/stream",
    .method = HTTP_GET,
    .handler = stream_handler,
    .user_ctx = NULL
  };
  if (httpd_start(&stream_httpd, &config) == ESP_OK) {
    httpd_register_uri_handler(stream_httpd, &stream_uri);
  }
}

void setup() {
  Serial.begin(115200);
  Serial.println("\n[AIris] Booting ESP32-S3 CAM MJPEG Node...");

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

  if (psramFound()) {
    config.frame_size = FRAMESIZE_VGA;   // 640x480
    config.jpeg_quality = 14;
    config.fb_count = 2;
    config.grab_mode = CAMERA_GRAB_LATEST;
    config.fb_location = CAMERA_FB_IN_PSRAM;
  } else {
    config.frame_size = FRAMESIZE_QVGA;  // 320x240 fallback
    config.jpeg_quality = 18;
    config.fb_count = 1;
  }

  esp_err_t err = esp_camera_init(&config);
  if (err != ESP_OK) {
    Serial.printf("[AIris] Camera init failed with error 0x%x\n", err);
    return;
  }

  WiFi.begin(WIFI_SSID, WIFI_PASS);
  WiFi.setSleep(false); // Giảm độ trễ stream MJPEG
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
  }

  Serial.println("\n[AIris] Wi-Fi connected!");
  Serial.print("[AIris] Stream URL : http://");
  Serial.print(WiFi.localIP());
  Serial.println(":81/stream");
  Serial.print("[AIris] Control URL: http://");
  Serial.print(WiFi.localIP());
  Serial.println("/control");

  startCameraServers();
}

void loop() {
  delay(10000);
}
// [END - THÀNH VIÊN 1 CODE TẠI ĐÂY]
