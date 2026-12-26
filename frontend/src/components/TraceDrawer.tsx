import { Brain, CheckCircle2, Clock, Trash2, X, XCircle } from "lucide-react";
import type { TraceEvent } from "../api/types";

interface TraceDrawerProps {
  open: boolean;
  traces: TraceEvent[];
  onClose: () => void;
  onClear: () => void;
}

/**
 * Collapsible "Agent Brain" panel showing real MCP tool calls, arguments,
 * result summaries, and durations (no private model reasoning).
 */
export function TraceDrawer({
  open,
  traces,
  onClose,
  onClear,
}: TraceDrawerProps) {
  if (!open) return null;

  return (
    <div className="fixed inset-0 z-40 flex justify-end">
      <div
        className="absolute inset-0 bg-stone-900/25 backdrop-blur-[1px]"
        onClick={onClose}
      />
      <aside className="relative z-10 w-full max-w-md bg-white h-full border-l border-stone-200 shadow-xl flex flex-col">
        <div className="px-4 py-3.5 border-b border-stone-200 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Brain className="w-4 h-4 text-brand-600" />
            <div>
              <h2 className="text-sm font-bold text-stone-900">Agent Brain</h2>
              <p className="text-[11px] text-stone-500">
                Live MCP tool trace (no private reasoning)
              </p>
            </div>
          </div>
          <div className="flex items-center gap-1">
            {traces.length > 0 && (
              <button
                type="button"
                onClick={onClear}
                className="p-1.5 rounded-lg text-stone-400 hover:text-red-600 hover:bg-red-50"
                title="Clear trace"
                aria-label="Clear trace"
              >
                <Trash2 className="w-4 h-4" />
              </button>
            )}
            <button
              type="button"
              onClick={onClose}
              className="p-1.5 rounded-lg text-stone-500 hover:bg-stone-100"
              aria-label="Close Agent Brain"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        <div className="flex-1 overflow-y-auto p-4 space-y-3 bg-stone-50/50">
          {traces.length === 0 ? (
            <div className="text-center py-12 px-4">
              <Brain className="w-8 h-8 text-stone-300 mx-auto mb-2" />
              <p className="text-sm font-medium text-stone-600">
                No tool calls yet
              </p>
              <p className="text-xs text-stone-400 mt-1">
                Every MCP search, menu, cart, preview, and approval call will
                appear here with timing and safety outcomes.
              </p>
            </div>
          ) : (
            traces.map((t) => (
              <div
                key={t.id}
                className="rounded-xl bg-white border border-stone-200 p-3 space-y-2 shadow-xs"
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5 min-w-0">
                    {t.ok === undefined ? (
                      <Clock className="w-3.5 h-3.5 text-amber-500 shrink-0 animate-spin" />
                    ) : t.ok ? (
                      <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600 shrink-0" />
                    ) : (
                      <XCircle className="w-3.5 h-3.5 text-red-500 shrink-0" />
                    )}
                    <code className="text-xs font-bold text-stone-900 truncate">
                      {t.name}
                    </code>
                  </div>
                  <div className="flex items-center gap-2 shrink-0 text-[11px] text-stone-400 tabular-nums">
                    {typeof t.duration_ms === "number" && (
                      <span>{t.duration_ms}ms</span>
                    )}
                    <span>{t.timestamp}</span>
                  </div>
                </div>

                {Object.keys(t.args || {}).length > 0 && (
                  <div>
                    <p className="text-[10px] font-semibold uppercase tracking-wide text-stone-400 mb-0.5">
                      Arguments
                    </p>
                    <pre className="text-[11px] bg-stone-50 border border-stone-100 rounded-lg p-2 overflow-x-auto text-stone-700">
                      {JSON.stringify(t.args, null, 2)}
                    </pre>
                  </div>
                )}

                {t.summary && (
                  <p
                    className={`text-xs rounded-lg px-2 py-1.5 ${
                      t.ok === false
                        ? "bg-red-50 text-red-700"
                        : "bg-emerald-50 text-emerald-800"
                    }`}
                  >
                    {t.summary}
                  </p>
                )}
              </div>
            ))
          )}
        </div>
      </aside>
    </div>
  );
}
