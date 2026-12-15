import React, { useEffect, useState } from 'react';
import {
  Camera,
  Eye,
  Mic,
  MicOff,
  PauseCircle,
  RefreshCw,
  Send,
  Target,
} from 'lucide-react';
import { CameraStatus, LanguageCode, SystemMode } from '../types';

interface ControlPanelProps {
  mode: SystemMode;
  target: string;
  camera: CameraStatus;
  language: LanguageCode;
  handsfreeEnabled: boolean;
  voiceAvailable: boolean;
  onChangeMode: (mode: SystemMode, target?: string) => void;
  onTriggerSceneNow: () => void;
  onSwitchCamera: (source: 'esp32_s3' | 'webcam', esp32Ip?: string) => void;
  onSetEsp32Resolution: (res: 'vga' | 'qvga') => void;
  onStartPtt: () => void;
  onStopPtt: () => void;
  onToggleHandsfree: (enabled: boolean) => void;
  onChangeLanguage: (lang: LanguageCode) => void;
  onSimulateVoice: (text: string) => void;
}

const QUICK_TARGETS = [
  { label: 'Chai nước', value: 'chai nước' },
  { label: 'Cốc / Ly', value: 'cốc' },
  { label: 'Điện thoại', value: 'điện thoại' },
  { label: 'Sách', value: 'sách' },
];

export const ControlPanel: React.FC<ControlPanelProps> = ({
  mode,
  target,
  camera,
  language,
  handsfreeEnabled,
  voiceAvailable,
  onChangeMode,
  onTriggerSceneNow,
  onSwitchCamera,
  onSetEsp32Resolution,
  onStartPtt,
  onStopPtt,
  onToggleHandsfree,
  onChangeLanguage,
  onSimulateVoice,
}) => {
  const [targetInput, setTargetInput] = useState(target);
  const [esp32Ip, setEsp32Ip] = useState(camera.esp32_ip || '192.168.1.100');
  const [pttHeld, setPttHeld] = useState(false);
  const [simText, setSimText] = useState('');

  useEffect(() => {
    setTargetInput(target);
  }, [target]);

  useEffect(() => {
    if (camera.esp32_ip) setEsp32Ip(camera.esp32_ip);
  }, [camera.esp32_ip]);

  // Global Push-to-Talk Spacebar hotkey (ignored when typing in input fields)
  useEffect(() => {
    const isTyping = (el: EventTarget | null) => {
      if (!(el instanceof HTMLElement)) return false;
      return ['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName);
    };

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.code === 'Space' && !e.repeat && !isTyping(e.target)) {
        e.preventDefault();
        setPttHeld(true);
        onStartPtt();
      }
    };
    const handleKeyUp = (e: KeyboardEvent) => {
      if (e.code === 'Space' && !isTyping(e.target)) {
        e.preventDefault();
        setPttHeld(false);
        onStopPtt();
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    window.addEventListener('keyup', handleKeyUp);
    return () => {
      window.removeEventListener('keydown', handleKeyDown);
      window.removeEventListener('keyup', handleKeyUp);
    };
  }, [onStartPtt, onStopPtt]);

  return (
    <div className="bg-slate-900 border border-slate-800 rounded-xl p-4 space-y-4">
      {/* 1. Core 3-Mode Selector */}
      <div>
        <div className="flex items-center justify-between mb-2">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
            Chế độ hoạt động (3 Core Modes)
          </h2>
          <div className="flex items-center gap-1 bg-slate-800 rounded-lg p-0.5 text-xs">
            <button
              onClick={() => onChangeLanguage('vi')}
              className={`px-2 py-0.5 rounded-md font-medium transition ${
                language === 'vi' ? 'bg-sky-500 text-slate-950' : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              VI
            </button>
            <button
              onClick={() => onChangeLanguage('en')}
              className={`px-2 py-0.5 rounded-md font-medium transition ${
                language === 'en' ? 'bg-sky-500 text-slate-950' : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              EN
            </button>
          </div>
        </div>

        <div className="grid grid-cols-3 gap-2">
          <button
            onClick={() => onChangeMode('IDLE')}
            className={`flex items-center justify-center gap-1.5 py-2.5 px-3 rounded-lg text-sm font-semibold border transition ${
              mode === 'IDLE'
                ? 'bg-slate-700 border-slate-500 text-white'
                : 'bg-slate-950 border-slate-800 text-slate-400 hover:border-slate-700'
            }`}
          >
            <PauseCircle className="w-4 h-4" />
            IDLE
          </button>

          <button
            onClick={() => onChangeMode('ACTIVE_GUIDANCE', targetInput)}
            className={`flex items-center justify-center gap-1.5 py-2.5 px-3 rounded-lg text-sm font-semibold border transition ${
              mode === 'ACTIVE_GUIDANCE'
                ? 'bg-emerald-600/25 border-emerald-500 text-emerald-300'
                : 'bg-slate-950 border-slate-800 text-slate-300 hover:border-slate-700'
            }`}
          >
            <Target className="w-4 h-4" />
            Active Guidance
          </button>

          <button
            onClick={() => onChangeMode('SCENE_DESCRIPTION')}
            className={`flex items-center justify-center gap-1.5 py-2.5 px-3 rounded-lg text-sm font-semibold border transition ${
              mode === 'SCENE_DESCRIPTION'
                ? 'bg-sky-600/25 border-sky-500 text-sky-300'
                : 'bg-slate-950 border-slate-800 text-slate-300 hover:border-slate-700'
            }`}
          >
            <Eye className="w-4 h-4" />
            Scene Mode
          </button>
        </div>

        {/* Target Object Input & Scene Immediate Trigger */}
        <div className="mt-2.5 flex flex-wrap gap-2">
          <input
            type="text"
            value={targetInput}
            onChange={(e) => setTargetInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') onChangeMode('ACTIVE_GUIDANCE', targetInput);
            }}
            placeholder="Vật thể cần tìm (VD: chai nước, bottle)..."
            className="flex-1 min-w-[180px] bg-slate-950 border border-slate-700 rounded-lg px-3 py-1.5 text-sm text-slate-100 focus:outline-none focus:border-emerald-500"
          />
          <button
            onClick={() => onChangeMode('ACTIVE_GUIDANCE', targetInput)}
            className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-xs font-semibold text-white transition"
          >
            Tìm vật
          </button>
          <button
            onClick={onTriggerSceneNow}
            className="px-3 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-xs font-semibold text-white transition"
          >
            Mô tả ngay
          </button>
        </div>

        <div className="mt-2 flex flex-wrap gap-1.5">
          {QUICK_TARGETS.map((qt) => (
            <button
              key={qt.value}
              onClick={() => {
                setTargetInput(qt.value);
                onChangeMode('ACTIVE_GUIDANCE', qt.value);
              }}
              className="px-2.5 py-1 rounded-md bg-slate-800 hover:bg-slate-700 text-xs text-slate-300 transition"
            >
              {qt.label}
            </button>
          ))}
        </div>
      </div>

      {/* 2. Hot-Swap Camera Source */}
      <div className="pt-3 border-t border-slate-800">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-400 mb-2">
          Nguồn Camera (Hot-Swap không cần restart)
        </h2>
        <div className="flex flex-wrap items-center gap-2">
          <button
            onClick={() => onSwitchCamera('webcam')}
            className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold border transition ${
              camera.source === 'webcam'
                ? 'bg-sky-600/25 border-sky-500 text-sky-300'
                : 'bg-slate-950 border-slate-800 text-slate-400 hover:text-slate-200'
            }`}
          >
            <Camera className="w-3.5 h-3.5" />
            Webcam (user)
          </button>

          <button
            onClick={() => onSwitchCamera('esp32_s3', esp32Ip)}
            className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold border transition ${
              camera.source === 'esp32_s3'
                ? 'bg-indigo-600/25 border-indigo-500 text-indigo-300'
                : 'bg-slate-950 border-slate-800 text-slate-400 hover:text-slate-200'
            }`}
          >
            <RefreshCw className="w-3.5 h-3.5" />
            ESP32-S3 (away)
          </button>

          <input
            type="text"
            value={esp32Ip}
            onChange={(e) => setEsp32Ip(e.target.value)}
            placeholder="ESP32 IP"
            className="w-32 bg-slate-950 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs font-mono text-slate-200 focus:outline-none focus:border-indigo-500"
          />

          {camera.source === 'esp32_s3' && (
            <div className="flex items-center gap-1">
              <button
                onClick={() => onSetEsp32Resolution('vga')}
                className="px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-xs text-slate-300"
              >
                VGA
              </button>
              <button
                onClick={() => onSetEsp32Resolution('qvga')}
                className="px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-xs text-amber-300"
              >
                QVGA
              </button>
            </div>
          )}
        </div>
      </div>

      {/* 3. Voice Controls (Push-to-Talk Space + Handsfree VAD + Text Simulator) */}
      <div className="pt-3 border-t border-slate-800 space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <button
            onMouseDown={() => {
              setPttHeld(true);
              onStartPtt();
            }}
            onMouseUp={() => {
              setPttHeld(false);
              onStopPtt();
            }}
            onMouseLeave={() => {
              if (pttHeld) {
                setPttHeld(false);
                onStopPtt();
              }
            }}
            className={`flex-1 flex items-center justify-center gap-2 py-2.5 px-4 rounded-lg text-sm font-semibold border select-none transition ${
              pttHeld
                ? 'bg-rose-600 border-rose-400 text-white shadow-lg shadow-rose-900/40'
                : 'bg-slate-800 hover:bg-slate-700 border-slate-700 text-slate-100'
            }`}
          >
            <Mic className="w-4 h-4" />
            {pttHeld ? 'Đang thu âm... (Thả để gửi)' : 'Giữ phím [Space] hoặc Nhấn giữ để nói (PTT)'}
          </button>

          <button
            onClick={() => onToggleHandsfree(!handsfreeEnabled)}
            className={`flex items-center gap-1.5 px-3 py-2.5 rounded-lg text-xs font-semibold border transition ${
              handsfreeEnabled
                ? 'bg-emerald-600/20 border-emerald-500/60 text-emerald-300'
                : 'bg-slate-950 border-slate-800 text-slate-400'
            }`}
            title={voiceAvailable ? 'PC Microphone active' : 'PC Microphone unavailable'}
          >
            {handsfreeEnabled ? <Mic className="w-3.5 h-3.5" /> : <MicOff className="w-3.5 h-3.5" />}
            VAD {handsfreeEnabled ? 'ON' : 'OFF'}
          </button>
        </div>

        {/* Simulated Voice Command Input (useful for quick testing without speaking) */}
        <div className="flex gap-2">
          <input
            type="text"
            value={simText}
            onChange={(e) => setSimText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && simText.trim()) {
                onSimulateVoice(simText);
                setSimText('');
              }
            }}
            placeholder='Gõ lệnh giọng nói test (VD: "tìm chai nước", "mô tả cảnh", "đổi camera")...'
            className="flex-1 bg-slate-950 border border-slate-800 rounded-lg px-3 py-1.5 text-xs text-slate-200 focus:outline-none focus:border-sky-500"
          />
          <button
            onClick={() => {
              if (simText.trim()) {
                onSimulateVoice(simText);
                setSimText('');
              }
            }}
            className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 flex items-center gap-1 text-xs font-medium"
          >
            <Send className="w-3.5 h-3.5" />
            Gửi
          </button>
        </div>
      </div>
    </div>
  );
};
