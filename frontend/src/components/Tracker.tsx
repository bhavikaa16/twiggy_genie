import { useState } from "react";
import { CheckCircle2, Circle, Clock, XCircle } from "lucide-react";
import type { TimelineEntry } from "../api/types";

const STAGE_LABELS: Record<string, string> = {
  PLACED: "Order placed",
  ACCEPTED: "Accepted by kitchen",
  PREPARING: "Preparing your food",
  OUT_FOR_DELIVERY: "Out for delivery",
  DELIVERED: "Delivered",
  CANCELLED: "Cancelled",
};

interface TrackerProps {
  orderId: string;
  status: string;
  timeline: TimelineEntry[];
  etaMinutes: number;
  onCancel?: (orderId: string) => Promise<void>;
}

export function Tracker({
  orderId,
  status,
  timeline,
  etaMinutes,
  onCancel,
}: TrackerProps) {
  const [cancelling, setCancelling] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const canCancel = status === "PLACED" || status === "ACCEPTED";

  const handleCancel = async () => {
    if (!onCancel) return;
    setCancelling(true);
    setError(null);
    try {
      await onCancel(orderId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not cancel order");
    } finally {
      setCancelling(false);
    }
  };

  return (
    <div className="rounded-2xl border border-stone-200 bg-white shadow-sm p-4 space-y-3">
      <div className="flex items-center justify-between gap-2">
        <div>
          <p className="text-[11px] uppercase tracking-wide font-semibold text-stone-500">
            Live Order Tracker
          </p>
          <p className="text-sm font-bold text-stone-900">
            {STAGE_LABELS[status] || status}
          </p>
          <p className="text-[11px] font-mono text-stone-400">
            #{orderId.slice(0, 8)}
          </p>
        </div>
        {status !== "CANCELLED" && status !== "DELIVERED" && (
          <div className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-brand-50 text-brand-700 text-xs font-semibold">
            <Clock className="w-3.5 h-3.5" />
            {etaMinutes} min
          </div>
        )}
      </div>

      <ol className="space-y-2">
        {timeline.map((step) => {
          const isCancelled = step.status === "CANCELLED";
          return (
            <li
              key={step.status}
              className="flex items-center justify-between text-xs"
            >
              <div className="flex items-center gap-2">
                {isCancelled ? (
                  <XCircle className="w-4 h-4 text-red-500 shrink-0" />
                ) : step.reached ? (
                  <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
                ) : (
                  <Circle className="w-4 h-4 text-stone-300 shrink-0" />
                )}
                <span
                  className={
                    step.reached
                      ? isCancelled
                        ? "font-semibold text-red-600"
                        : "font-medium text-stone-900"
                      : "text-stone-400"
                  }
                >
                  {STAGE_LABELS[step.status] || step.status}
                </span>
              </div>
              <span className="text-[11px] text-stone-400 tabular-nums">
                {new Date(step.at).toLocaleTimeString([], {
                  hour: "2-digit",
                  minute: "2-digit",
                })}
              </span>
            </li>
          );
        })}
      </ol>

      {error && (
        <p className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-lg px-2.5 py-1.5">
          {error}
        </p>
      )}

      {canCancel && onCancel && (
        <button
          type="button"
          onClick={handleCancel}
          disabled={cancelling}
          className="w-full py-1.5 rounded-xl border border-red-200 text-red-600 hover:bg-red-50 text-xs font-semibold transition disabled:opacity-50"
        >
          {cancelling ? "Cancelling..." : "Cancel Order"}
        </button>
      )}
    </div>
  );
}
