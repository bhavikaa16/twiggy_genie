import { History, MessageSquarePlus, X } from "lucide-react";
import type { ChatSessionSummary } from "../api/types";

interface ChatHistoryDrawerProps {
  open: boolean;
  sessions: ChatSessionSummary[];
  activeSessionId: string | null;
  loading: boolean;
  onClose: () => void;
  onNewChat: () => void;
  onSelectSession: (sessionId: string) => void;
}

export function ChatHistoryDrawer({
  open,
  sessions,
  activeSessionId,
  loading,
  onClose,
  onNewChat,
  onSelectSession,
}: ChatHistoryDrawerProps) {
  if (!open) return null;

  return (
    <div className="fixed inset-0 z-40 flex justify-start">
      <div
        className="absolute inset-0 bg-stone-900/25 backdrop-blur-[1px]"
        onClick={onClose}
      />
      <aside className="relative z-10 w-full max-w-xs bg-white h-full border-r border-stone-200 shadow-xl flex flex-col">
        <div className="px-4 py-3.5 border-b border-stone-200 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <History className="w-4 h-4 text-brand-600" />
            <h2 className="text-sm font-bold text-stone-900">Chats</h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-stone-500 hover:bg-stone-100"
            aria-label="Close chats drawer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="p-3 border-b border-stone-100">
          <button
            type="button"
            onClick={() => {
              onNewChat();
              onClose();
            }}
            className="w-full inline-flex items-center justify-center gap-1.5 py-2 px-3 rounded-xl bg-brand-600 hover:bg-brand-700 text-white text-xs font-semibold transition shadow-sm"
          >
            <MessageSquarePlus className="w-3.5 h-3.5" />
            New Chat
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-3 space-y-1.5">
          {loading && sessions.length === 0 ? (
            <p className="text-xs text-stone-400 text-center py-8">
              Loading chats…
            </p>
          ) : sessions.length === 0 ? (
            <p className="text-xs text-stone-400 text-center py-8 px-4">
              No past chats yet. Start a conversation with Genie!
            </p>
          ) : (
            sessions.map((s) => {
              const active = s.id === activeSessionId;
              return (
                <button
                  key={s.id}
                  type="button"
                  onClick={() => {
                    onSelectSession(s.id);
                    onClose();
                  }}
                  className={`w-full text-left px-3 py-2.5 rounded-xl border transition ${
                    active
                      ? "bg-brand-50 border-brand-200 text-brand-900"
                      : "bg-white border-transparent hover:bg-stone-50 hover:border-stone-200 text-stone-800"
                  }`}
                >
                  <p className="text-xs font-medium truncate">{s.title}</p>
                  <p className="text-[10px] text-stone-400 mt-0.5 tabular-nums">
                    {new Date(s.created_at).toLocaleString([], {
                      month: "short",
                      day: "numeric",
                      hour: "2-digit",
                      minute: "2-digit",
                    })}
                  </p>
                </button>
              );
            })
          )}
        </div>
      </aside>
    </div>
  );
}
