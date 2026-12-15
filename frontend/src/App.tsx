import React from 'react';
import { Activity, Cpu, Wifi, WifiOff } from 'lucide-react';
import { ControlPanel } from './components/ControlPanel';
import { LiveTranscript } from './components/LiveTranscript';
import { LiveTuningPanel } from './components/LiveTuningPanel';
import { VideoCanvas } from './components/VideoCanvas';
import { useAirisSocket } from './hooks/useAirisSocket';

export default function App() {
  const airis = useAirisSocket();

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col">
      {/* Header */}
      <header className="border-b border-slate-800 bg-slate-900/80 backdrop-blur px-6 py-3 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="w-9 h-9 rounded-lg bg-gradient-to-br from-sky-500 to-emerald-500 flex items-center justify-center font-bold text-slate-950 text-lg">
            A
          </div>
          <div>
            <h1 className="text-base font-bold tracking-tight">
              AIris <span className="text-sky-400 font-normal">Wearable Vision Assistance</span>
            </h1>
            <p className="text-xs text-slate-400">
              Thin-Edge ESP32-S3 CAM + Fat-PC Real-Time Vision & Voice
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-slate-800 text-slate-300 font-mono">
            <Cpu className="w-3.5 h-3.5 text-emerald-400" />
            {airis.activeYoloModel}
          </span>
          <span className="flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-slate-800 text-slate-300">
            <Activity className="w-3.5 h-3.5 text-sky-400" />
            {airis.groqConfigured ? 'Groq Llama 3 Ready' : 'Offline Fallback'}
          </span>
          <span
            className={`flex items-center gap-1.5 px-2.5 py-1 rounded-full font-semibold ${
              airis.connected
                ? 'bg-emerald-500/20 text-emerald-300'
                : 'bg-red-500/20 text-red-300'
            }`}
          >
            {airis.connected ? <Wifi className="w-3.5 h-3.5" /> : <WifiOff className="w-3.5 h-3.5" />}
            {airis.connected ? 'WS Connected' : 'Reconnecting...'}
          </span>
        </div>
      </header>

      {/* Main 2-Column Dashboard Grid */}
      <main className="flex-1 max-w-[1440px] w-full mx-auto p-4 lg:p-6 grid grid-cols-1 lg:grid-cols-12 gap-5">
        {/* Left Column: Video Stream Overlay + Controls */}
        <div className="lg:col-span-7 space-y-5">
          <VideoCanvas
            mode={airis.mode}
            camera={airis.camera}
            guidance={airis.guidance}
            scene={airis.scene}
          />
          <ControlPanel
            mode={airis.mode}
            target={airis.target}
            camera={airis.camera}
            language={airis.tuning.language}
            handsfreeEnabled={airis.handsfreeEnabled}
            voiceAvailable={airis.voiceAvailable}
            onChangeMode={airis.changeMode}
            onTriggerSceneNow={airis.triggerSceneNow}
            onSwitchCamera={airis.switchCamera}
            onSetEsp32Resolution={airis.setEsp32Resolution}
            onStartPtt={airis.startPtt}
            onStopPtt={airis.stopPtt}
            onToggleHandsfree={airis.toggleHandsfree}
            onChangeLanguage={(lang) => airis.updateTuning({ language: lang })}
            onSimulateVoice={airis.simulateVoice}
          />
        </div>

        {/* Right Column: Live Transcript + Live-Tuning Sliders */}
        <div className="lg:col-span-5 space-y-5">
          <LiveTranscript entries={airis.transcripts} onClear={airis.clearTranscripts} />
          <LiveTuningPanel tuning={airis.tuning} onUpdate={airis.updateTuning} />
        </div>
      </main>
    </div>
  );
}
