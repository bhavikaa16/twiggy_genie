import { AlertTriangle, Clock, Minus, Plus, ShoppingBag, Trash2, X } from "lucide-react";
import type { CartState } from "../api/types";

interface CartPanelProps {
  cart: CartState;
  error: string | null;
  sending: boolean;
  onSetQuantity: (dishId: string, quantity: number) => void;
  onClear: () => void;
  onPreview: () => void;
  onCloseSheet?: () => void;
}

export function CartPanel({
  cart,
  error,
  sending,
  onSetQuantity,
  onClear,
  onPreview,
  onCloseSheet,
}: CartPanelProps) {
  const isEmpty = cart.items.length === 0;

  return (
    <div className="h-full flex flex-col bg-white">
      <div className="px-4 py-3.5 border-b border-stone-200 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <ShoppingBag className="w-4 h-4 text-brand-600" />
          <h2 className="text-sm font-bold text-stone-900">Your Cart</h2>
          {!isEmpty && (
            <span className="px-1.5 py-0.5 text-[11px] font-semibold rounded-full bg-brand-100 text-brand-700">
              {cart.items.reduce((acc, i) => acc + i.quantity, 0)}
            </span>
          )}
        </div>
        <div className="flex items-center gap-1">
          {!isEmpty && (
            <button
              type="button"
              onClick={onClear}
              className="p-1.5 rounded-lg text-stone-400 hover:text-red-600 hover:bg-red-50 transition"
              title="Clear cart"
              aria-label="Clear cart"
            >
              <Trash2 className="w-4 h-4" />
            </button>
          )}
          {onCloseSheet && (
            <button
              type="button"
              onClick={onCloseSheet}
              className="p-1.5 rounded-lg text-stone-500 hover:bg-stone-100 lg:hidden"
              aria-label="Close cart"
            >
              <X className="w-4 h-4" />
            </button>
          )}
        </div>
      </div>

      <div className="flex-1 overflow-y-auto p-4 space-y-3">
        {error && (
          <div className="text-xs text-red-700 bg-red-50 border border-red-200 rounded-xl px-3 py-2">
            {error}
          </div>
        )}

        {isEmpty ? (
          <div className="h-full flex flex-col items-center justify-center text-center py-10 px-4">
            <div className="w-12 h-12 rounded-2xl bg-stone-100 text-stone-400 flex items-center justify-center mb-3">
              <ShoppingBag className="w-6 h-6" />
            </div>
            <p className="text-sm font-medium text-stone-700">Cart is empty</p>
            <p className="text-xs text-stone-400 mt-1">
              Ask Genie for something spicy, Jain-friendly, or quick!
            </p>
          </div>
        ) : (
          <>
            {cart.restaurant && (
              <div className="pb-2 border-b border-stone-100">
                <p className="text-sm font-semibold text-stone-900">
                  {cart.restaurant.name}
                </p>
                <div className="flex items-center gap-2 text-xs text-stone-500 mt-0.5">
                  <span>{cart.restaurant.cuisine}</span>
                  {cart.eta_minutes !== null && (
                    <>
                      <span>•</span>
                      <span className="inline-flex items-center gap-1">
                        <Clock className="w-3 h-3" />
                        {cart.eta_minutes} mins
                      </span>
                    </>
                  )}
                </div>
              </div>
            )}

            <div className="space-y-2.5">
              {cart.items.map((item) => (
                <div
                  key={item.dish_id}
                  className="p-2.5 rounded-xl border border-stone-100 bg-stone-50/60 flex items-center justify-between gap-2"
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5">
                      <span
                        className={`w-2 h-2 rounded-full shrink-0 ${
                          item.veg_type === "veg"
                            ? "bg-emerald-600"
                            : item.veg_type === "egg"
                              ? "bg-amber-500"
                              : "bg-red-600"
                        }`}
                      />
                      <p className="text-xs font-medium text-stone-900 truncate">
                        {item.name}
                      </p>
                    </div>
                    <p className="text-[11px] text-stone-500 mt-0.5">
                      ₹{item.unit_price} each · ₹{item.subtotal}
                    </p>
                  </div>

                  <div className="flex items-center gap-1 shrink-0 bg-white border border-stone-200 rounded-lg px-1 py-0.5">
                    <button
                      type="button"
                      onClick={() => onSetQuantity(item.dish_id, item.quantity - 1)}
                      className="p-1 text-stone-600 hover:text-brand-600"
                      aria-label={`Decrease quantity of ${item.name}`}
                    >
                      <Minus className="w-3 h-3" />
                    </button>
                    <span className="text-xs font-semibold w-5 text-center tabular-nums">
                      {item.quantity}
                    </span>
                    <button
                      type="button"
                      onClick={() => onSetQuantity(item.dish_id, item.quantity + 1)}
                      className="p-1 text-stone-600 hover:text-brand-600"
                      aria-label={`Increase quantity of ${item.name}`}
                    >
                      <Plus className="w-3 h-3" />
                    </button>
                  </div>
                </div>
              ))}
            </div>

            {cart.warnings.length > 0 && (
              <div className="rounded-xl bg-amber-50 border border-amber-200 p-2.5 space-y-1">
                {cart.warnings.map((w, i) => (
                  <div
                    key={i}
                    className="flex items-start gap-1.5 text-[11px] text-amber-800"
                  >
                    <AlertTriangle className="w-3.5 h-3.5 mt-0.5 shrink-0" />
                    <span>{w}</span>
                  </div>
                ))}
              </div>
            )}
          </>
        )}
      </div>

      {!isEmpty && (
        <div className="p-4 border-t border-stone-200 space-y-2.5 bg-white">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-stone-600">Total</span>
            <span className="text-base font-bold text-stone-900">
              ₹{cart.total}
            </span>
          </div>
          <button
            type="button"
            disabled={sending}
            onClick={onPreview}
            className="w-full py-2.5 rounded-xl bg-brand-600 hover:bg-brand-700 disabled:opacity-50 text-white text-xs font-semibold transition shadow-sm"
          >
            {sending ? "Working..." : "Preview Order & Confirm"}
          </button>
        </div>
      )}
    </div>
  );
}
