/**
 * =====================================================================
 * FILE: frontend/src/components/LiveTranscript.tsx
 * OWNER: Thành viên 4 (Frontend Dashboard & UI Integration)
 *
 * INPUT CONTRACT:
 *   - transcripts: VoiceCommandEvent[] (từ Backend /ws/stream)
 *   - onSendCommand: (text: string) => void (gửi tới POST /api/voice/command)
 *
 * OUTPUT CONTRACT:
 *   - Hiển thị luồng Live Transcription (User nói & AI phản hồi) + ô nhập lệnh nhanh.
 * =====================================================================
 */

import React, { useState } from "react";
import { VoiceCommandEvent } from "../types/contracts";

interface LiveTranscriptProps {
  transcripts: VoiceCommandEvent[];
  onSendCommand: (text: string) => void;
}

// =====================================================================
// [START - THÀNH VIÊN 4 CODE TẠI ĐÂY]
// Hướng dẫn:
//   - Bổ sung auto-scroll xuống tin nhắn mới nhất và bộ lọc speaker (user/ai/system).
// =====================================================================
export const LiveTranscript: React.FC<LiveTranscriptProps> = ({
  transcripts,
  onSendCommand,
}) => {
  const [input, setInput] = useState("");

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = input.trim();
    if (!trimmed) return;
    onSendCommand(trimmed);
    setInput("");
  };

  return (
    <div className="flex h-full flex-col rounded-xl border border-slate-800 bg-slate-900 shadow-lg">
      <div className="border-b border-slate-800 px-4 py-2.5 text-xs font-semibold text-sky-400">
        LIVE TRANSCRIPTION (PC MIC & AI TTS)
      </div>

      <div className="flex-1 space-y-2 overflow-y-auto p-3 text-xs max-h-72">
        {transcripts.length === 0 ? (
          <p className="text-slate-500">Chưa có hội thoại nào...</p>
        ) : (
          transcripts.map((item, idx) => (
            <div
              key={`${item.timestamp}-${idx}`}
              className={`rounded-lg px-3 py-2 ${
                item.speaker === "user"
                  ? "bg-sky-950/70 text-sky-100 border border-sky-800/50"
                  : item.speaker === "ai"
                  ? "bg-emerald-950/60 text-emerald-100 border border-emerald-800/40"
                  : "bg-slate-800/70 text-slate-300"
              }`}
            >
              <div className="mb-0.5 flex items-center justify-between text-[10px] uppercase tracking-wider opacity-75">
                <span>
                  {item.speaker === "user"
                    ? "User (PC Mic)"
                    : item.speaker === "ai"
                    ? "AIris Audio"
                    : "System"}
                </span>
                <span>{item.intent}</span>
              </div>
              <p>{item.transcript}</p>
            </div>
          ))
        )}
      </div>

      <form
        onSubmit={handleSubmit}
        className="flex gap-2 border-t border-slate-800 p-2.5"
      >
        <input
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder='VD: "tìm chai nước", "mô tả trước mặt", "dừng"...'
          className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100 placeholder-slate-500 focus:border-sky-500 focus:outline-none"
        />
        <button
          type="submit"
          className="rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-500"
        >
          Gửi
        </button>
      </form>
    </div>
  );
};
// [END - THÀNH VIÊN 4 CODE TẠI ĐÂY]
