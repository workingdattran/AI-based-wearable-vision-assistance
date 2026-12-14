/**
 * =====================================================================
 * FILE: frontend/src/components/VideoCanvas.tsx
 * OWNER: Thành viên 4 (Frontend Dashboard & UI Integration)
 *
 * INPUT CONTRACT:
 *   - frameJpegB64: string | null (JPEG base64 từ /ws/stream)
 *   - frameMeta: FramePacket | null (width, height, fps, camera_facing)
 *   - guidance: GuidanceOutput | null (target_bbox, hand_bbox, hand_landmarks)
 *
 * OUTPUT CONTRACT:
 *   - Render video real-time + overlay BBox YOLO, Hand Skeleton & HUD chỉ dẫn 3D.
 * =====================================================================
 */

import React, { useEffect, useRef } from "react";
import { FramePacket, GuidanceOutput } from "../types/contracts";

interface VideoCanvasProps {
  frameJpegB64: string | null;
  frameMeta: FramePacket | null;
  guidance: GuidanceOutput | null;
}

// =====================================================================
// [START - THÀNH VIÊN 4 CODE TẠI ĐÂY]
// Hướng dẫn:
//   - Nâng cấp vẽ 21 khớp tay MediaPipe chuẩn (nối đường xương giữa các khớp).
//   - Bổ sung mũi tên định hướng 3D trực quan theo dx/dy/depth_ratio.
// =====================================================================
export const VideoCanvas: React.FC<VideoCanvasProps> = ({
  frameJpegB64,
  frameMeta,
  guidance,
}) => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const width = frameMeta?.width ?? 640;
  const height = frameMeta?.height ?? 480;

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    ctx.clearRect(0, 0, canvas.width, canvas.height);

    if (!guidance) return;

    // 1. Vẽ YOLO Target Bounding Box
    if (guidance.target_bbox) {
      const [x1, y1, x2, y2] = guidance.target_bbox;
      ctx.strokeStyle = guidance.is_grasped ? "#22c55e" : "#38bdf8";
      ctx.lineWidth = 3;
      ctx.strokeRect(x1, y1, x2 - x1, y2 - y1);

      ctx.fillStyle = guidance.is_grasped ? "#22c55e" : "#38bdf8";
      ctx.font = "bold 14px sans-serif";
      ctx.fillText(
        `${guidance.target_label.toUpperCase()} (${guidance.direction_hint})`,
        x1,
        Math.max(16, y1 - 8)
      );
    }

    // 2. Vẽ Hand Bounding Box
    if (guidance.hand_bbox) {
      const [hx1, hy1, hx2, hy2] = guidance.hand_bbox;
      ctx.strokeStyle = "#f59e0b";
      ctx.lineWidth = 2;
      ctx.setLineDash([6, 4]);
      ctx.strokeRect(hx1, hy1, hx2 - hx1, hy2 - hy1);
      ctx.setLineDash([]);
    }

    // 3. Vẽ Hand Skeleton Landmarks
    if (guidance.hand_landmarks.length > 0) {
      const pts = guidance.hand_landmarks.map(([nx, ny]) => [nx * width, ny * height]);
      ctx.strokeStyle = "#34d399";
      ctx.lineWidth = 2;
      for (let i = 1; i < pts.length; i++) {
        ctx.beginPath();
        ctx.moveTo(pts[0][0], pts[0][1]);
        ctx.lineTo(pts[i][0], pts[i][1]);
        ctx.stroke();
      }
      ctx.fillStyle = "#fde047";
      for (const [px, py] of pts) {
        ctx.beginPath();
        ctx.arc(px, py, 4, 0, Math.PI * 2);
        ctx.fill();
      }
    }
  }, [guidance, width, height]);

  return (
    <div className="relative overflow-hidden rounded-xl border border-slate-800 bg-slate-900 shadow-lg">
      <div className="flex items-center justify-between border-b border-slate-800 px-4 py-2 text-xs text-slate-300">
        <span className="font-semibold text-sky-400">LIVE VISION FEED</span>
        <div className="flex items-center gap-3">
          <span>
            Source:{" "}
            <strong className="text-slate-100">{frameMeta?.source ?? "—"}</strong>
          </span>
          <span>
            Facing:{" "}
            <strong className="text-slate-100">{frameMeta?.camera_facing ?? "—"}</strong>
          </span>
          <span>
            FPS: <strong className="text-emerald-400">{frameMeta?.fps ?? 0}</strong>
          </span>
        </div>
      </div>

      <div className="relative aspect-[4/3] w-full bg-black">
        {frameJpegB64 ? (
          <img
            src={`data:image/jpeg;base64,${frameJpegB64}`}
            alt="AIris Stream"
            className="h-full w-full object-contain"
          />
        ) : (
          <div className="flex h-full items-center justify-center text-sm text-slate-500">
            Đang chờ khung hình từ Backend (/ws/stream)...
          </div>
        )}

        <canvas
          ref={canvasRef}
          width={width}
          height={height}
          className="pointer-events-none absolute inset-0 h-full w-full"
        />
      </div>

      {guidance && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-800 bg-slate-950/90 px-4 py-2.5 text-xs">
          <span className="font-medium text-emerald-300">
            {guidance.instruction_text}
          </span>
          <div className="flex gap-3 font-mono text-slate-400">
            <span>dx: {guidance.dx.toFixed(2)}</span>
            <span>dy: {guidance.dy.toFixed(2)}</span>
            <span>depth: {guidance.depth_ratio.toFixed(2)}</span>
            <span>{guidance.latency_ms.toFixed(1)} ms</span>
          </div>
        </div>
      )}
    </div>
  );
};
// [END - THÀNH VIÊN 4 CODE TẠI ĐÂY]
