import React, { useEffect, useRef, useState } from 'react';
import { AlertTriangle, Camera, Hand, Target } from 'lucide-react';
import { CameraStatus, GuidanceOutput, SceneOutput, SystemMode } from '../types';

const HAND_CONNECTIONS: [number, number][] = [
  [0, 1], [1, 2], [2, 3], [3, 4],
  [0, 5], [5, 6], [6, 7], [7, 8],
  [5, 9], [9, 10], [10, 11], [11, 12],
  [9, 13], [13, 14], [14, 15], [15, 16],
  [13, 17], [17, 18], [18, 19], [19, 20],
  [0, 17],
];

interface VideoCanvasProps {
  mode: SystemMode;
  camera: CameraStatus;
  guidance: GuidanceOutput | null;
  scene: SceneOutput | null;
}

export const VideoCanvas: React.FC<VideoCanvasProps> = ({
  mode,
  camera,
  guidance,
  scene,
}) => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [resW, resH] = camera.resolution;
  const [feedNonce, setFeedNonce] = useState<number>(() => Date.now());
  const retryTimerRef = useRef<number | null>(null);

  const videoBaseUrl =
    window.location.port === '5173'
      ? `${window.location.protocol}//${window.location.hostname}:8000/video_feed`
      : '/video_feed';

  useEffect(() => {
    setFeedNonce(Date.now());
  }, [camera.source]);

  useEffect(() => {
    return () => {
      if (retryTimerRef.current !== null) {
        window.clearTimeout(retryTimerRef.current);
      }
    };
  }, []);

  const handleStreamError = () => {
    if (retryTimerRef.current !== null) {
      window.clearTimeout(retryTimerRef.current);
    }
    retryTimerRef.current = window.setTimeout(() => {
      setFeedNonce(Date.now());
    }, 1000);
  };

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    canvas.width = resW || 640;
    canvas.height = resH || 480;
    ctx.clearRect(0, 0, canvas.width, canvas.height);

    if (mode !== 'ACTIVE_GUIDANCE' || !guidance) return;

    // 1. Target YOLO Bounding Box
    if (guidance.bbox_object) {
      const [x1, y1, x2, y2] = guidance.bbox_object;
      const color = guidance.touched ? '#facc15' : '#22c55e';
      ctx.strokeStyle = color;
      ctx.lineWidth = guidance.touched ? 4 : 2.5;
      ctx.strokeRect(x1, y1, x2 - x1, y2 - y1);

      const label = `${guidance.target.toUpperCase()}${guidance.touched ? ' • TOUCHED!' : ''}`;
      ctx.font = 'bold 13px Inter, sans-serif';
      const tw = ctx.measureText(label).width;
      ctx.fillStyle = color;
      ctx.fillRect(x1, Math.max(0, y1 - 22), tw + 12, 20);
      ctx.fillStyle = '#0f172a';
      ctx.fillText(label, x1 + 6, Math.max(14, y1 - 7));
    }

    // 2. Hand Bounding Box
    if (guidance.bbox_hand) {
      const [hx1, hy1, hx2, hy2] = guidance.bbox_hand;
      ctx.strokeStyle = '#38bdf8';
      ctx.lineWidth = 2;
      ctx.setLineDash([6, 4]);
      ctx.strokeRect(hx1, hy1, hx2 - hx1, hy2 - hy1);
      ctx.setLineDash([]);
    }

    // 3. 21-point MediaPipe Hand Skeleton
    if (guidance.hand_landmarks && guidance.hand_landmarks.length === 21) {
      ctx.strokeStyle = 'rgba(56, 189, 248, 0.85)';
      ctx.lineWidth = 2;
      for (const [a, b] of HAND_CONNECTIONS) {
        const ptA = guidance.hand_landmarks[a];
        const ptB = guidance.hand_landmarks[b];
        ctx.beginPath();
        ctx.moveTo(ptA[0], ptA[1]);
        ctx.lineTo(ptB[0], ptB[1]);
        ctx.stroke();
      }
      ctx.fillStyle = '#f8fafc';
      for (const [x, y] of guidance.hand_landmarks) {
        ctx.beginPath();
        ctx.arc(x, y, 3, 0, Math.PI * 2);
        ctx.fill();
      }
    }

    // 4. Guidance Vector (Hand center -> Target center)
    if (guidance.bbox_object && guidance.bbox_hand) {
      const ocx = (guidance.bbox_object[0] + guidance.bbox_object[2]) / 2;
      const ocy = (guidance.bbox_object[1] + guidance.bbox_object[3]) / 2;
      const hcx = (guidance.bbox_hand[0] + guidance.bbox_hand[2]) / 2;
      const hcy = (guidance.bbox_hand[1] + guidance.bbox_hand[3]) / 2;

      ctx.strokeStyle = '#facc15';
      ctx.lineWidth = 2.5;
      ctx.beginPath();
      ctx.moveTo(hcx, hcy);
      ctx.lineTo(ocx, ocy);
      ctx.stroke();

      ctx.fillStyle = '#facc15';
      ctx.beginPath();
      ctx.arc(ocx, ocy, 5, 0, Math.PI * 2);
      ctx.fill();
    }
  }, [mode, guidance, resW, resH]);

  return (
    <div className="bg-slate-900 border border-slate-800 rounded-xl overflow-hidden flex flex-col">
      {/* Top Telemetry Bar */}
      <div className="px-4 py-2.5 bg-slate-900/90 border-b border-slate-800 flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex items-center gap-2">
          <Camera className="w-4 h-4 text-sky-400" />
          <span className="font-semibold text-slate-200 uppercase">
            {camera.source === 'esp32_s3' ? 'ESP32-S3 CAM' : 'Laptop Webcam'}
          </span>
          <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-300">
            facing: {camera.camera_facing}
          </span>
          <span className="px-2 py-0.5 rounded bg-slate-800 text-emerald-400 font-mono">
            {camera.fps.toFixed(1)} FPS
          </span>
          <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-400 font-mono">
            {camera.resolution[0]}×{camera.resolution[1]}
          </span>
          {camera.degraded_qvga && (
            <span className="px-2 py-0.5 rounded bg-amber-500/20 text-amber-300 font-medium">
              AUTO-QVGA
            </span>
          )}
        </div>

        <div className="flex items-center gap-2">
          {camera.watchdog_tripped && (
            <span className="flex items-center gap-1 px-2 py-0.5 rounded bg-red-500/20 text-red-400 font-medium">
              <AlertTriangle className="w-3.5 h-3.5" />
              Watchdog Reconnecting
            </span>
          )}
          <span className="text-slate-400 font-mono">Drop: {camera.frames_dropped}</span>
        </div>
      </div>

      {/* Video + Canvas Overlay Stage */}
      <div className="relative w-full aspect-[4/3] bg-black flex items-center justify-center overflow-hidden">
        <img
          src={`${videoBaseUrl}?v=${feedNonce}`}
          alt="AIris Live Camera Feed"
          onError={handleStreamError}
          className="w-full h-full object-contain select-none"
        />
        <canvas
          ref={canvasRef}
          className="absolute inset-0 w-full h-full object-contain pointer-events-none"
        />

        {/* Active Guidance 3D Direction Pill */}
        {mode === 'ACTIVE_GUIDANCE' && guidance && (
          <div className="absolute bottom-3 left-3 right-3 bg-slate-950/85 backdrop-blur border border-slate-700/80 rounded-lg px-3 py-2 flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="flex items-center gap-3">
              <span className="flex items-center gap-1 text-emerald-400 font-semibold">
                <Target className="w-3.5 h-3.5" />
                {guidance.target} ({guidance.object_detected ? 'OK' : 'Searching'})
              </span>
              <span className="flex items-center gap-1 text-sky-400 font-semibold">
                <Hand className="w-3.5 h-3.5" />
                {guidance.hand_detected ? 'Hand OK' : 'No Hand'}
              </span>
            </div>
            <div className="flex items-center gap-2 font-mono">
              <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-200">
                X:{guidance.direction_3d.x}
              </span>
              <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-200">
                Y:{guidance.direction_3d.y}
              </span>
              <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-200">
                Z:{guidance.direction_3d.z}
              </span>
              <span className="px-2 py-0.5 rounded bg-sky-500/20 text-sky-300">
                dist:{guidance.distance_norm.toFixed(2)}
              </span>
            </div>
          </div>
        )}

        {/* Scene Description Banner */}
        {mode === 'SCENE_DESCRIPTION' && scene && (
          <div
            className={`absolute bottom-3 left-3 right-3 backdrop-blur border rounded-lg px-3.5 py-2.5 text-sm ${
              scene.has_hazard
                ? 'bg-red-950/90 border-red-500 text-red-100'
                : 'bg-slate-950/85 border-slate-700 text-slate-100'
            }`}
          >
            <div className="flex items-center justify-between text-xs mb-1 opacity-80">
              <span className="font-semibold">
                {scene.has_hazard ? '⚠️ P0 HAZARD ALERT' : 'Scene Summary'}
              </span>
              <span className="font-mono">
                {scene.latency_ms.toFixed(0)} ms • {scene.used_fallback ? 'Offline Fallback' : 'Groq Llama 3'}
              </span>
            </div>
            <p className="leading-snug">{scene.summary_text}</p>
          </div>
        )}
      </div>
    </div>
  );
};
