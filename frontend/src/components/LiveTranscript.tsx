import React, { useEffect, useRef } from 'react';
import { MessageSquare, Trash2, Volume2 } from 'lucide-react';
import { TranscriptEntry } from '../types';

interface LiveTranscriptProps {
  entries: TranscriptEntry[];
  onClear: () => void;
}

const formatTime = (tsMs: number) => {
  const d = new Date(tsMs);
  return d.toLocaleTimeString('vi-VN', { hour12: false });
};

export const LiveTranscript: React.FC<LiveTranscriptProps> = ({ entries, onClear }) => {
  const bottomRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [entries]);

  return (
    <div className="bg-slate-900 border border-slate-800 rounded-xl flex flex-col h-[340px]">
      <div className="px-4 py-2.5 border-b border-slate-800 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <MessageSquare className="w-4 h-4 text-sky-400" />
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
            Live Transcript & Audio Queue
          </h2>
        </div>
        <button
          onClick={onClear}
          className="text-xs text-slate-400 hover:text-slate-200 flex items-center gap-1"
        >
          <Trash2 className="w-3.5 h-3.5" />
          Xóa
        </button>
      </div>

      <div className="flex-1 overflow-y-auto p-3 space-y-2 text-xs">
        {entries.length === 0 && (
          <div className="h-full flex items-center justify-center text-slate-500">
            Chưa có lệnh giọng nói hoặc phản hồi AI nào.
          </div>
        )}

        {entries.map((item) => {
          const isUser = item.role === 'user';
          const isP0 = item.priority === 0 || item.role === 'alert';
          const isP1 = item.priority === 1;

          return (
            <div
              key={item.id}
              className={`rounded-lg px-3 py-2 border ${
                isP0
                  ? 'bg-red-950/60 border-red-700/70 text-red-100'
                  : isUser
                    ? 'bg-slate-800/80 border-slate-700 text-slate-100'
                    : isP1
                      ? 'bg-amber-950/40 border-amber-700/50 text-amber-100'
                      : 'bg-slate-950 border-slate-800 text-slate-200'
              }`}
            >
              <div className="flex items-center justify-between gap-2 mb-1 text-[11px] opacity-80">
                <div className="flex items-center gap-1.5 font-semibold">
                  {!isUser && <Volume2 className="w-3 h-3" />}
                  <span>
                    {isUser ? 'USER (Mic PC)' : isP0 ? 'AIris [P0 BARGE-IN]' : `AIris [P${item.priority ?? 2}]`}
                  </span>
                  {item.intent && (
                    <span className="px-1.5 py-0.5 rounded bg-sky-500/20 text-sky-300 font-mono text-[10px]">
                      {item.intent}
                      {item.entity ? `:${item.entity}` : ''}
                    </span>
                  )}
                </div>
                <span className="font-mono text-slate-400">{formatTime(item.timestamp_ms)}</span>
              </div>
              <p className="text-sm leading-snug">{item.text}</p>
            </div>
          );
        })}
        <div ref={bottomRef} />
      </div>
    </div>
  );
};
