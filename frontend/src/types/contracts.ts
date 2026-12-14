/**
 * =====================================================================
 * FILE: frontend/src/types/contracts.ts
 * OWNER: Thành viên 4 (Đồng bộ 100% với backend/schemas.py)
 * =====================================================================
 */

export type SystemMode = "IDLE" | "ACTIVE_GUIDANCE" | "SCENE_DESCRIPTION";
export type CameraSource = "esp32" | "webcam" | "mock";
export type CameraFacing = "away" | "user";

export interface FramePacket {
  frame_id: number;
  timestamp: number;
  width: number;
  height: number;
  source: CameraSource;
  camera_facing: CameraFacing;
  fps: number;
  is_stale: boolean;
}

export interface GuidanceOutput {
  timestamp: number;
  target_label: string;
  target_detected: boolean;
  hand_detected: boolean;
  target_bbox: [number, number, number, number] | null;
  hand_bbox: [number, number, number, number] | null;
  hand_landmarks: [number, number][];
  dx: number;
  dy: number;
  depth_ratio: number;
  direction_hint: string;
  instruction_text: string;
  is_grasped: boolean;
  ema_applied: boolean;
  latency_ms: number;
}

export interface SceneOutput {
  timestamp: number;
  raw_caption: string;
  summary_text: string;
  safety_alert: string | null;
  used_offline_fallback: boolean;
  latency_ms: number;
}

export interface VoiceCommandEvent {
  timestamp: number;
  speaker: "user" | "ai" | "system";
  transcript: string;
  intent: string;
  target_object: string | null;
  confidence: number;
  language: string;
}

export interface SystemStateSnapshot {
  mode: SystemMode;
  target_object: string;
  camera_source: CameraSource;
  camera_facing: CameraFacing;
  camera_connected: boolean;
  fps: number;
  voice_listening: boolean;
  mock_mode: boolean;
}

export interface LiveTuningConfig {
  ema_alpha: number;
  ema_enabled: boolean;
  deadzone_x: number;
  deadzone_y: number;
  depth_thresh: number;
  confidence_thresh: number;
  watchdog_timeout_s: number;
  groq_timeout_s: number;
  flip_x_webcam: boolean;
}

export interface StreamPayload {
  state: SystemStateSnapshot;
  frame_jpeg_b64: string | null;
  frame_meta: FramePacket | null;
  guidance: GuidanceOutput | null;
  scene: SceneOutput | null;
  transcripts: VoiceCommandEvent[];
  tuning: LiveTuningConfig;
}
