/**
 * =====================================================================
 * FILE: frontend/src/components/ControlPanel.tsx
 * OWNER: Thành viên 4 (Frontend Dashboard & UI Integration)
 *
 * INPUT CONTRACT:
 *   - state: SystemStateSnapshot
 *   - Callbacks điều khiển mode, hot-swap camera, push-to-talk, describe scene
 *
 * OUTPUT CONTRACT:
 *   - Nút chuyển 3 chế độ (IDLE / ACTIVE_GUIDANCE / SCENE_DESCRIPTION)
 *   - Hot-swap ESP32-S3 CAM (away) / Webcam Laptop (user) / Mock
 *   - Nút Push-to-Talk (Mic PC) & Chụp mô tả bối cảnh ngay
 * =====================================================================
 */

import React, { useState } from "react";
import { CameraSource, SystemMode, SystemStateSnapshot } from "../types/contracts";

interface ControlPanelProps {
  state: SystemStateSnapshot;
  onChangeMode: (mode: SystemMode, targetObject?: string) => void;
  onSwitchCamera: (source: CameraSource, streamUrl?: string) => void;
  onToggleVoice: () => void;
  onDescribeScene: () => void;
}

// =====================================================================
// [START - THÀNH VIÊN 4 CODE TẠI ĐÂY]
// Hướng dẫn:
//   - Bổ sung phím tắt (Space cho Push-to-Talk, 1/2/3 chuyển nhanh 3 chế độ).
// =====================================================================
export const ControlPanel: React.FC<ControlPanelProps> = ({
  state,
  onChangeMode,
  onSwitchCamera,
  onToggleVoice,
  onDescribeScene,
}) => {
  const [targetObject, setTargetObject] = useState(state.target_object || "bottle");
  const [esp32Url, setEsp32Url] = useState("http://192.168.4.1:81/stream");

  const modes: { id: SystemMode; label: string }[] = [
    { id: "IDLE", label: "IDLE (Chờ)" },
    { id: "ACTIVE_GUIDANCE", label: "Active Guidance" },
    { id: "SCENE_DESCRIPTION", label: "Scene Description" },
  ];

  return (
    <div className="space-y-4 rounded-xl border border-slate-800 bg-slate-900 p-4 shadow-lg">
      <div className="text-xs font-semibold text-sky-400">CONTROL PANEL</div>

      {/* 3 Core Modes */}
      <div className="space-y-2">
        <label className="text-xs text-slate-400">Chế độ hoạt động (3 Modes)</label>
        <div className="grid grid-cols-3 gap-2">
          {modes.map((m) => (
            <button
              key={m.id}
              onClick={() => onChangeMode(m.id, targetObject)}
              className={`rounded-lg px-2.5 py-2 text-xs font-semibold transition ${
                state.mode === m.id
                  ? "bg-sky-600 text-white shadow"
                  : "bg-slate-800 text-slate-300 hover:bg-slate-700"
              }`}
            >
              {m.label}
            </button>
          ))}
        </div>
      </div>

      {/* Target Object for Active Guidance */}
      <div className="flex items-center gap-2">
        <label className="text-xs text-slate-400 whitespace-nowrap">Vật cần tìm:</label>
        <input
          type="text"
          value={targetObject}
          onChange={(e) => setTargetObject(e.target.value)}
          className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
        />
        <button
          onClick={() => onChangeMode("ACTIVE_GUIDANCE", targetObject)}
          className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500"
        >
          Dẫn đường
        </button>
      </div>

      {/* Hot-swap Camera */}
      <div className="space-y-2 border-t border-slate-800 pt-3">
        <label className="text-xs text-slate-400">Hot-swap Camera Source</label>
        <div className="grid grid-cols-3 gap-2">
          {(["esp32", "webcam", "mock"] as CameraSource[]).map((src) => (
            <button
              key={src}
              onClick={() => onSwitchCamera(src, src === "esp32" ? esp32Url : undefined)}
              className={`rounded-lg px-2 py-1.5 text-xs font-semibold uppercase transition ${
                state.camera_source === src
                  ? "bg-amber-500 text-slate-950"
                  : "bg-slate-800 text-slate-300 hover:bg-slate-700"
              }`}
            >
              {src === "esp32" ? "ESP32-S3" : src}
            </button>
          ))}
        </div>
        <input
          type="text"
          value={esp32Url}
          onChange={(e) => setEsp32Url(e.target.value)}
          placeholder="http://192.168.4.1:81/stream"
          className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-[11px] text-slate-300"
        />
      </div>

      {/* Voice & Scene Actions */}
      <div className="grid grid-cols-2 gap-2 border-t border-slate-800 pt-3">
        <button
          onClick={onToggleVoice}
          className={`rounded-lg px-3 py-2 text-xs font-semibold transition ${
            state.voice_listening
              ? "bg-rose-600 text-white"
              : "bg-slate-800 text-slate-200 hover:bg-slate-700"
          }`}
        >
          {state.voice_listening ? "Đang nghe Mic PC..." : "Bật Handsfree Mic"}
        </button>
        <button
          onClick={onDescribeScene}
          className="rounded-lg bg-indigo-600 px-3 py-2 text-xs font-semibold text-white hover:bg-indigo-500"
        >
          Mô tả bối cảnh ngay
        </button>
      </div>
    </div>
  );
};
// [END - THÀNH VIÊN 4 CODE TẠI ĐÂY]
