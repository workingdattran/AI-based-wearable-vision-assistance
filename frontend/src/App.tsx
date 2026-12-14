/**
 * =====================================================================
 * FILE: frontend/src/App.tsx
 * OWNER: Thành viên 4 (Frontend Dashboard & UI Integration)
 *
 * DESCRIPTION:
 *   Dashboard chính đã nối sẵn WebSocket (/ws/stream) và REST API (/api/*)
 *   với Backend FastAPI để chạy thông suốt ngay từ bản khung.
 * =====================================================================
 */

import React, { useEffect, useState } from "react";
import { ControlPanel } from "./components/ControlPanel";
import { LiveTranscript } from "./components/LiveTranscript";
import { LiveTuningPanel } from "./components/LiveTuningPanel";
import { VideoCanvas } from "./components/VideoCanvas";
import {
  CameraSource,
  LiveTuningConfig,
  StreamPayload,
  SystemMode,
  SystemStateSnapshot,
} from "./types/contracts";

const DEFAULT_STATE: SystemStateSnapshot = {
  mode: "IDLE",
  target_object: "bottle",
  camera_source: "mock",
  camera_facing: "away",
  camera_connected: false,
  fps: 0,
  voice_listening: false,
  mock_mode: true,
};

const DEFAULT_TUNING: LiveTuningConfig = {
  ema_alpha: 0.35,
  ema_enabled: true,
  deadzone_x: 0.08,
  deadzone_y: 0.08,
  depth_thresh: 0.85,
  confidence_thresh: 0.45,
  watchdog_timeout_s: 2.5,
  groq_timeout_s: 3.0,
  flip_x_webcam: true,
};

const API_BASE = "http://localhost:8000";
const WS_URL = "ws://localhost:8000/ws/stream";

export default function App() {
  const [wsConnected, setWsConnected] = useState(false);
  const [payload, setPayload] = useState<StreamPayload>({
    state: DEFAULT_STATE,
    frame_jpeg_b64: null,
    frame_meta: null,
    guidance: null,
    scene: null,
    transcripts: [],
    tuning: DEFAULT_TUNING,
  });

  useEffect(() => {
    let ws: WebSocket | null = null;
    let reconnectTimer: number | undefined;

    const connect = () => {
      ws = new WebSocket(WS_URL);
      ws.onopen = () => setWsConnected(true);
      ws.onmessage = (event) => {
        try {
          const data: StreamPayload = JSON.parse(event.data);
          setPayload(data);
        } catch {
          // ignore malformed frames
        }
      };
      ws.onclose = () => {
        setWsConnected(false);
        reconnectTimer = window.setTimeout(connect, 1500);
      };
      ws.onerror = () => ws?.close();
    };

    connect();
    return () => {
      if (reconnectTimer) window.clearTimeout(reconnectTimer);
      ws?.close();
    };
  }, []);

  const handleChangeMode = async (mode: SystemMode, targetObject?: string) => {
    await fetch(`${API_BASE}/api/mode`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode, target_object: targetObject }),
    });
  };

  const handleSwitchCamera = async (source: CameraSource, streamUrl?: string) => {
    await fetch(`${API_BASE}/api/camera/switch`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ source, stream_url: streamUrl }),
    });
  };

  const handleToggleVoice = async () => {
    await fetch(`${API_BASE}/api/voice/toggle`, { method: "POST" });
  };

  const handleDescribeScene = async () => {
    await fetch(`${API_BASE}/api/scene/describe`, { method: "POST" });
  };

  const handleSendCommand = async (text: string) => {
    await fetch(`${API_BASE}/api/voice/command`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, language: "vi" }),
    });
  };

  const handleUpdateTuning = async (patch: Partial<LiveTuningConfig>) => {
    setPayload((prev) => ({
      ...prev,
      tuning: { ...prev.tuning, ...patch },
    }));
    await fetch(`${API_BASE}/api/tuning`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
    });
  };

  return (
    <div className="min-h-screen bg-slate-950 p-4 text-slate-100 md:p-6">
      <header className="mb-5 flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 pb-4">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-white">
            AIris — Wearable Vision Assistance
          </h1>
          <p className="text-xs text-slate-400">
            Thin-Edge (ESP32-S3 CAM) + Fat-PC AI Hub | 4-Member Slot-in Architecture
          </p>
        </div>

        <div className="flex items-center gap-3 text-xs">
          <span
            className={`rounded-full px-3 py-1 font-semibold ${
              wsConnected
                ? "bg-emerald-950 text-emerald-300 border border-emerald-700/50"
                : "bg-rose-950 text-rose-300 border border-rose-700/50"
            }`}
          >
            {wsConnected ? "WS Connected" : "WS Disconnected"}
          </span>
          <span className="rounded-full bg-slate-800 px-3 py-1 font-mono text-sky-300">
            MODE: {payload.state.mode}
          </span>
        </div>
      </header>

      <main className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <section className="space-y-4 lg:col-span-7">
          <VideoCanvas
            frameJpegB64={payload.frame_jpeg_b64}
            frameMeta={payload.frame_meta}
            guidance={payload.guidance}
          />

          {payload.scene && (
            <div className="rounded-xl border border-slate-800 bg-slate-900 p-4 text-xs shadow-lg">
              <div className="mb-1 flex items-center justify-between">
                <span className="font-semibold text-indigo-400">
                  SCENE DESCRIPTION (SAFETY-FIRST)
                </span>
                <span className="font-mono text-slate-400">
                  {payload.scene.used_offline_fallback ? "Offline Fallback" : "Groq LLM"} •{" "}
                  {payload.scene.latency_ms} ms
                </span>
              </div>
              {payload.scene.safety_alert && (
                <div className="mb-2 rounded-lg border border-rose-700/60 bg-rose-950/60 px-3 py-1.5 font-semibold text-rose-200">
                  {payload.scene.safety_alert}
                </div>
              )}
              <p className="text-slate-200">{payload.scene.summary_text}</p>
            </div>
          )}
        </section>

        <aside className="space-y-4 lg:col-span-5">
          <ControlPanel
            state={payload.state}
            onChangeMode={handleChangeMode}
            onSwitchCamera={handleSwitchCamera}
            onToggleVoice={handleToggleVoice}
            onDescribeScene={handleDescribeScene}
          />
          <LiveTuningPanel
            tuning={payload.tuning}
            onUpdateTuning={handleUpdateTuning}
          />
          <LiveTranscript
            transcripts={payload.transcripts}
            onSendCommand={handleSendCommand}
          />
        </aside>
      </main>
    </div>
  );
}
