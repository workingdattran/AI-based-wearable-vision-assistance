export type CameraSource = 'esp32_s3' | 'webcam';
export type CameraFacing = 'away' | 'user';
export type SystemMode = 'IDLE' | 'ACTIVE_GUIDANCE' | 'SCENE_DESCRIPTION';
export type LanguageCode = 'vi' | 'en';

export interface CameraStatus {
  source: CameraSource;
  camera_facing: CameraFacing;
  connected: boolean;
  fps: number;
  resolution: [number, number];
  degraded_qvga: boolean;
  frames_received: number;
  frames_dropped: number;
  watchdog_tripped: boolean;
  esp32_ip: string;
  last_error?: string | null;
}

export interface Direction3D {
  x: 'left' | 'right' | 'center';
  y: 'up' | 'down' | 'center';
  z: 'forward' | 'backward' | 'hold';
}

export interface GuidanceOutput {
  timestamp_ms: number;
  target: string;
  object_detected: boolean;
  hand_detected: boolean;
  bbox_object?: [number, number, number, number] | null;
  bbox_hand?: [number, number, number, number] | null;
  direction_3d: Direction3D;
  distance_norm: number;
  touched: boolean;
  spoken_text: string;
  priority: 0 | 1 | 2;
  hand_landmarks?: [number, number][] | null;
  ema_enabled?: boolean;
}

export interface SceneOutput {
  timestamp_ms: number;
  raw_caption: string;
  has_hazard: boolean;
  summary_text: string;
  used_fallback: boolean;
  latency_ms: number;
  priority: 0 | 1 | 2;
  detected_objects: string[];
}

export interface LiveTuningConfig {
  ema_alpha: number;
  deadzone_ratio: number;
  depth_ratio_threshold: number;
  touch_iou_threshold: number;
  touch_center_dist_threshold: number;
  touch_consecutive_frames: number;
  yolo_conf_threshold: number;
  scene_interval_sec: number;
  language: LanguageCode;
  vad_aggressiveness: number;
  vad_silence_ms: number;
  beep_enabled: boolean;
}

export interface TranscriptEntry {
  id: string;
  role: 'user' | 'assistant' | 'alert';
  timestamp_ms: number;
  text: string;
  priority?: 0 | 1 | 2;
  intent?: string | null;
  entity?: string | null;
}

export interface SystemStateSnapshot {
  mode: SystemMode;
  target: string;
  active_yolo_model: string;
  handsfree_enabled: boolean;
  voice_available: boolean;
  camera: CameraStatus;
  tuning: LiveTuningConfig;
  groq_configured: boolean;
}
