/**
 * =====================================================================
 * FILE: frontend/src/components/LiveTuningPanel.tsx
 * OWNER: Thành viên 4 (Frontend Dashboard & UI Integration)
 *
 * INPUT CONTRACT:
 *   - tuning: LiveTuningConfig
 *   - onUpdateTuning: (patch: Partial<LiveTuningConfig>) => void -> PATCH /api/tuning
 *
 * OUTPUT CONTRACT:
 *   - Thanh trượt chỉnh live: EMA alpha, EMA toggle, deadzone X/Y, depth_thresh.
 * =====================================================================
 */

import React from "react";
import { LiveTuningConfig } from "../types/contracts";

interface LiveTuningPanelProps {
  tuning: LiveTuningConfig;
  onUpdateTuning: (patch: Partial<LiveTuningConfig>) => void;
}

// =====================================================================
// [START - THÀNH VIÊN 4 CODE TẠI ĐÂY]
// Hướng dẫn:
//   - Có thể bổ sung nút Reset Defaults và lưu preset cấu hình vào localStorage.
// =====================================================================
export const LiveTuningPanel: React.FC<LiveTuningPanelProps> = ({
  tuning,
  onUpdateTuning,
}) => {
  return (
    <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-900 p-4 shadow-lg text-xs">
      <div className="flex items-center justify-between">
        <span className="font-semibold text-sky-400">LIVE TUNING (EMA & DEPTH)</span>
        <label className="flex items-center gap-2 text-slate-300">
          <input
            type="checkbox"
            checked={tuning.ema_enabled}
            onChange={(e) => onUpdateTuning({ ema_enabled: e.target.checked })}
            className="h-3.5 w-3.5 accent-sky-500"
          />
          EMA Enabled
        </label>
      </div>

      <div className="space-y-2.5">
        <div>
          <div className="flex justify-between text-slate-300">
            <span>EMA Alpha</span>
            <span className="font-mono text-sky-300">{tuning.ema_alpha.toFixed(2)}</span>
          </div>
          <input
            type="range"
            min={0.05}
            max={1.0}
            step={0.05}
            value={tuning.ema_alpha}
            onChange={(e) => onUpdateTuning({ ema_alpha: parseFloat(e.target.value) })}
            className="w-full accent-sky-500"
          />
        </div>

        <div>
          <div className="flex justify-between text-slate-300">
            <span>Deadzone X</span>
            <span className="font-mono text-sky-300">{tuning.deadzone_x.toFixed(2)}</span>
          </div>
          <input
            type="range"
            min={0.0}
            max={0.3}
            step={0.01}
            value={tuning.deadzone_x}
            onChange={(e) => onUpdateTuning({ deadzone_x: parseFloat(e.target.value) })}
            className="w-full accent-sky-500"
          />
        </div>

        <div>
          <div className="flex justify-between text-slate-300">
            <span>Deadzone Y</span>
            <span className="font-mono text-sky-300">{tuning.deadzone_y.toFixed(2)}</span>
          </div>
          <input
            type="range"
            min={0.0}
            max={0.3}
            step={0.01}
            value={tuning.deadzone_y}
            onChange={(e) => onUpdateTuning({ deadzone_y: parseFloat(e.target.value) })}
            className="w-full accent-sky-500"
          />
        </div>

        <div>
          <div className="flex justify-between text-slate-300">
            <span>Depth Threshold (Hand/Obj Area)</span>
            <span className="font-mono text-sky-300">{tuning.depth_thresh.toFixed(2)}</span>
          </div>
          <input
            type="range"
            min={0.3}
            max={1.5}
            step={0.05}
            value={tuning.depth_thresh}
            onChange={(e) => onUpdateTuning({ depth_thresh: parseFloat(e.target.value) })}
            className="w-full accent-sky-500"
          />
        </div>
      </div>
    </div>
  );
};
// [END - THÀNH VIÊN 4 CODE TẠI ĐÂY]
