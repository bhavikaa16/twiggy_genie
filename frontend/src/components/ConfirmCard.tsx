import { AlertTriangle, Clock, MapPin, ShieldCheck } from "lucide-react";
import type { ConfirmPayload } from "../api/types";

interface ConfirmCardProps {
  confirm: ConfirmPayload;
  disabled?: boolean;
  onConfirm: (highValue: boolean) => void;
  onEdit: () => void;
}

export function ConfirmCard({
  confirm,
  disabled,
  onConfirm,
  onEdit,
}: ConfirmCardProps) {
  const highValue = Boolean(confirm.requires_confirm_high_value);

  return (
    <div className="mt-2.5 rounded-2xl border border-brand-200 bg-white shadow-sm overflow-hidden">
      <div className="px-4 py-2.5 bg-brand-50 border-b border-brand-100 flex items-center justify-between">
        <div className="flex items-center gap-2 text-xs font-semibold text-brand-700">
          <ShieldCheck className="w-4 h-4" />
          <span>
            {highValue ? "Extra Approval Required" : "Confirm Your Order"}
          </span>
        </div>
        {confirm.eta_minutes ? (
          <span className="inline-flex items-center gap-1 text-[11px] font-medium text-stone-600">
            <Clock className="w-3.5 h-3.5" />
            {confirm.eta_minutes} mins
          </span>
        ) : null}
      </div>

      <div className="p-4 space-y-3">
        {confirm.restaurant && (
          <p className="text-sm font-semibold text-stone-900">
            {confirm.restaurant.name}
            <span className="text-xs font-normal text-stone-500 ml-1.5">
              {confirm.restaurant.city}
            </span>
          </p>
        )}

        {confirm.items && confirm.items.length > 0 && (
          <div className="divide-y divide-stone-100 text-xs">
            {confirm.items.map((item) => (
              <div
                key={item.dish_id}
                className="py-1.5 flex items-center justify-between"
              >
                <span className="text-stone-700">
                  {item.quantity} × {item.name}
                </span>
                <span className="font-medium text-stone-900">
                  ₹{item.subtotal}
                </span>
              </div>
            ))}
          </div>
        )}

        {confirm.delivery_address && (
          <div className="flex items-start gap-1.5 text-xs text-stone-600">
            <MapPin className="w-3.5 h-3.5 mt-0.5 shrink-0 text-stone-400" />
            <span>{confirm.delivery_address}</span>
          </div>
        )}

        {confirm.reasons && confirm.reasons.length > 0 && (
          <div className="rounded-xl bg-amber-50 border border-amber-200 p-2.5 space-y-1">
            {confirm.reasons.map((r, idx) => (
              <div
                key={idx}
                className="flex items-start gap-1.5 text-xs text-amber-800"
              >
                <AlertTriangle className="w-3.5 h-3.5 mt-0.5 shrink-0" />
                <span>{r}</span>
              </div>
            ))}
          </div>
        )}

        {typeof confirm.total === "number" && (
          <div className="flex items-center justify-between pt-1 border-t border-stone-100">
            <span className="text-xs font-medium text-stone-600">Total</span>
            <span className="text-base font-bold text-stone-900">
              ₹{confirm.total}
            </span>
          </div>
        )}

        <div className="flex items-center gap-2 pt-1">
          <button
            type="button"
            disabled={disabled}
            onClick={() => onConfirm(highValue)}
            className={`flex-1 py-2 px-3 rounded-xl text-xs font-semibold text-white transition disabled:opacity-50 ${
              highValue
                ? "bg-amber-600 hover:bg-amber-700"
                : "bg-brand-600 hover:bg-brand-700"
            }`}
          >
            {highValue ? "Confirm High-Value Order" : "Confirm Order"}
          </button>
          <button
            type="button"
            disabled={disabled}
            onClick={onEdit}
            className="py-2 px-3.5 rounded-xl text-xs font-semibold text-stone-700 bg-stone-100 hover:bg-stone-200 transition disabled:opacity-50"
          >
            Edit
          </button>
        </div>
      </div>
    </div>
  );
}
