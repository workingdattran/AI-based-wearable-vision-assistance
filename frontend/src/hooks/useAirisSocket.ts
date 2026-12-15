import { useCallback, useEffect, useRef, useState } from 'react';
import {
  CameraSource,
  CameraStatus,
  GuidanceOutput,
  LiveTuningConfig,
  SceneOutput,
  SystemMode,
  SystemStateSnapshot,
  TranscriptEntry,
} from '../types';

const DEFAULT_CAMERA: CameraStatus = {
  source: 'webcam',
  camera_facing: 'user',
  connected: false,
  fps: 0,
  resolution: [640, 480],
  degraded_qvga: false,
  frames_received: 0,
  frames_dropped: 0,
  watchdog_tripped: false,
  esp32_ip: '192.168.1.100',
  last_error: null,
};

const DEFAULT_TUNING: LiveTuningConfig = {
  ema_alpha: 0.3,
  deadzone_ratio: 0.08,
  depth_ratio_threshold: 0.25,
  touch_iou_threshold: 0.15,
  touch_center_dist_threshold: 0.08,
  touch_consecutive_frames: 3,
  yolo_conf_threshold: 0.35,
  scene_interval_sec: 4.0,
  language: 'vi',
  vad_aggressiveness: 2,
  vad_silence_ms: 750,
  beep_enabled: true,
};

export function useAirisSocket() {
  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimer = useRef<number | null>(null);

  const [connected, setConnected] = useState(false);
  const [mode, setMode] = useState<SystemMode>('IDLE');
  const [target, setTarget] = useState('bottle');
  const [activeYoloModel, setActiveYoloModel] = useState('yolo26s.pt');
  const [handsfreeEnabled, setHandsfreeEnabled] = useState(true);
  const [voiceAvailable, setVoiceAvailable] = useState(false);
  const [groqConfigured, setGroqConfigured] = useState(false);
  const [camera, setCamera] = useState<CameraStatus>(DEFAULT_CAMERA);
  const [tuning, setTuning] = useState<LiveTuningConfig>(DEFAULT_TUNING);
  const [guidance, setGuidance] = useState<GuidanceOutput | null>(null);
  const [scene, setScene] = useState<SceneOutput | null>(null);
  const [transcripts, setTranscripts] = useState<TranscriptEntry[]>([]);

  const sendAction = useCallback((action: string, data: Record<string, unknown> = {}) => {
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ action, data }));
    }
  }, []);

  const connect = useCallback(() => {
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = `${protocol}//${window.location.host}/ws`;
    const ws = new WebSocket(wsUrl);
    wsRef.current = ws;

    ws.onopen = () => {
      setConnected(true);
    };

    ws.onclose = () => {
      setConnected(false);
      reconnectTimer.current = window.setTimeout(connect, 1500);
    };

    ws.onerror = () => {
      ws.close();
    };

    ws.onmessage = (event) => {
      try {
        const msg = JSON.parse(event.data);
        const { type, data } = msg;

        if (type === 'state') {
          const snap = data as SystemStateSnapshot;
          setMode(snap.mode);
          setTarget(snap.target);
          setActiveYoloModel(snap.active_yolo_model);
          setHandsfreeEnabled(snap.handsfree_enabled);
          setVoiceAvailable(snap.voice_available);
          setGroqConfigured(snap.groq_configured);
          setCamera(snap.camera);
          setTuning(snap.tuning);
          if (snap.mode !== 'ACTIVE_GUIDANCE') {
            setGuidance(null);
          }
        } else if (type === 'camera_status') {
          setCamera(data as CameraStatus);
        } else if (type === 'guidance') {
          setGuidance(data as GuidanceOutput);
        } else if (type === 'scene') {
          setScene(data as SceneOutput);
        } else if (type === 'tuning') {
          setTuning(data as LiveTuningConfig);
        } else if (type === 'transcript') {
          const entry: TranscriptEntry = {
            id: `${data.timestamp_ms}-${Math.random().toString(36).slice(2, 7)}`,
            role: data.role,
            timestamp_ms: data.timestamp_ms,
            text: data.text,
            priority: data.priority,
            intent: data.intent,
            entity: data.entity,
          };
          setTranscripts((prev) => [...prev.slice(-60), entry]);
        } else if (type === 'alert') {
          const entry: TranscriptEntry = {
            id: `alert-${data.timestamp_ms}-${Math.random().toString(36).slice(2, 6)}`,
            role: 'alert',
            timestamp_ms: data.timestamp_ms,
            text: data.message,
            priority: 0,
          };
          setTranscripts((prev) => [...prev.slice(-60), entry]);
        }
      } catch {
        // Ignore malformed frames
      }
    };
  }, []);

  useEffect(() => {
    connect();
    return () => {
      if (reconnectTimer.current !== null) {
        window.clearTimeout(reconnectTimer.current);
      }
      wsRef.current?.close();
    };
  }, [connect]);

  // Action wrappers
  const changeMode = useCallback(
    (nextMode: SystemMode, nextTarget?: string) => {
      sendAction('set_mode', { mode: nextMode, target: nextTarget });
    },
    [sendAction],
  );

  const triggerSceneNow = useCallback(() => {
    sendAction('trigger_scene');
  }, [sendAction]);

  const switchCamera = useCallback(
    (source: CameraSource, esp32Ip?: string) => {
      sendAction('switch_camera', { source, esp32_ip: esp32Ip });
    },
    [sendAction],
  );

  const toggleCamera = useCallback(() => {
    sendAction('toggle_camera');
  }, [sendAction]);

  const setEsp32Resolution = useCallback(async (resMode: 'vga' | 'qvga') => {
    try {
      await fetch(`/api/camera/esp32/resolution/${resMode}`, { method: 'POST' });
    } catch {
      // Handled via camera_status telemetry
    }
  }, []);

  const updateTuning = useCallback(
    (partial: Partial<LiveTuningConfig>) => {
      setTuning((prev) => ({ ...prev, ...partial }));
      sendAction('update_tuning', partial as Record<string, unknown>);
    },
    [sendAction],
  );

  const startPtt = useCallback(() => sendAction('ptt_start'), [sendAction]);
  const stopPtt = useCallback(() => sendAction('ptt_stop'), [sendAction]);

  const toggleHandsfree = useCallback(
    (enabled: boolean) => {
      setHandsfreeEnabled(enabled);
      sendAction('set_handsfree', { enabled });
    },
    [sendAction],
  );

  const simulateVoice = useCallback(
    (text: string) => {
      if (!text.trim()) return;
      sendAction('simulate_voice', { text: text.trim() });
    },
    [sendAction],
  );

  const clearTranscripts = useCallback(() => setTranscripts([]), []);

  return {
    connected,
    mode,
    target,
    activeYoloModel,
    handsfreeEnabled,
    voiceAvailable,
    groqConfigured,
    camera,
    tuning,
    guidance,
    scene,
    transcripts,
    changeMode,
    triggerSceneNow,
    switchCamera,
    toggleCamera,
    setEsp32Resolution,
    updateTuning,
    startPtt,
    stopPtt,
    toggleHandsfree,
    simulateVoice,
    clearTranscripts,
  };
}
