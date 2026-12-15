import React from 'react';
import { Sliders } from 'lucide-react';
import { LiveTuningConfig } from '../types';

interface LiveTuningPanelProps {
  tuning: LiveTuningConfig;
  onUpdate: (partial: Partial<LiveTuningConfig>) => void;
}

export const LiveTuningPanel: React.FC<LiveTuningPanelProps> = ({ tuning, onUpdate }) => {
  return (
    <div className="bg-slate-900 border border-slate-800 rounded-xl p-4 space-y-3.5">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Sliders className="w-4 h-4 text-emerald-400" />
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
            Live-Tuning Parameters
          </h2>
        </div>
        <label className="flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
          <input
            type="checkbox"
            checked={tuning.beep_enabled}
            onChange={(e) => onUpdate({ beep_enabled: e.target.checked })}
            className="rounded accent-emerald-500"
          />
          Proximity Beeps
        </label>
      </div>

      {/* EMA Alpha */}
      <div className="space-y-1">
        <div className="flex justify-between text-xs">
          <span className="text-slate-300">EMA Alpha (Làm mượt BBox)</span>
          <span className="font-mono text-emerald-400">{tuning.ema_alpha.toFixed(2)}</span>
        </div>
        <input
          type="range"
          min={0.05}
          max={1.0}
          step={0.05}
          value={tuning.ema_alpha}
          onChange={(e) => onUpdate({ ema_alpha: parseFloat(e.target.value) })}
          className="w-full accent-emerald-500"
        />
      </div>

      {/* Deadzone / Hysteresis */}
      <div className="space-y-1">
        <div className="flex justify-between text-xs">
          <span className="text-slate-300">Deadzone / Hysteresis (Tỉ lệ khung)</span>
          <span className="font-mono text-sky-400">{(tuning.deadzone_ratio * 100).toFixed(0)}%</span>
        </div>
        <input
          type="range"
          min={0.02}
          max={0.20}
          step={0.01}
          value={tuning.deadzone_ratio}
          onChange={(e) => onUpdate({ deadzone_ratio: parseFloat(e.target.value) })}
          className="w-full accent-sky-500"
        />
      </div>

      {/* Depth Heuristic Threshold */}
      <div className="space-y-1">
        <div className="flex justify-between text-xs">
          <span className="text-slate-300">Depth Ratio Threshold (Tiến / Lùi)</span>
          <span className="font-mono text-amber-400">{tuning.depth_ratio_threshold.toFixed(2)}</span>
        </div>
        <input
          type="range"
          min={0.10}
          max={0.60}
          step={0.05}
          value={tuning.depth_ratio_threshold}
          onChange={(e) => onUpdate({ depth_ratio_threshold: parseFloat(e.target.value) })}
          className="w-full accent-amber-500"
        />
      </div>

      {/* WebRTC VAD Aggressiveness */}
      <div className="space-y-1">
        <div className="flex justify-between text-xs">
          <span className="text-slate-300">WebRTC VAD Aggressiveness (0–3)</span>
          <span className="font-mono text-indigo-400">Level {tuning.vad_aggressiveness}</span>
        </div>
        <input
          type="range"
          min={0}
          max={3}
          step={1}
          value={tuning.vad_aggressiveness}
          onChange={(e) => onUpdate({ vad_aggressiveness: parseInt(e.target.value, 10) })}
          className="w-full accent-indigo-500"
        />
      </div>

      {/* Scene Interval */}
      <div className="space-y-1">
        <div className="flex justify-between text-xs">
          <span className="text-slate-300">Chu kỳ mô tả cảnh (Scene Interval)</span>
          <span className="font-mono text-slate-200">{tuning.scene_interval_sec.toFixed(1)}s</span>
        </div>
        <input
          type="range"
          min={2.5}
          max={10.0}
          step={0.5}
          value={tuning.scene_interval_sec}
          onChange={(e) => onUpdate({ scene_interval_sec: parseFloat(e.target.value) })}
          className="w-full accent-slate-400"
        />
      </div>
    </div>
  );
};
