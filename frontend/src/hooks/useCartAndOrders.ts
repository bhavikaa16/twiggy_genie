import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  cancelOrderApi,
  clearCartApi,
  fetchCart,
  fetchOrders,
  streamOrderStatus,
  updateCartItem,
} from "../api/client";
import type {
  CartState,
  OrderSummary,
  TimelineEntry,
  UsualOrder,
} from "../api/types";

const EMPTY_CART: CartState = {
  ok: true,
  items: [],
  restaurant: null,
  total: 0,
  eta_minutes: null,
  warnings: [],
};

export function useCartAndOrders(token: string | null) {
  const [cart, setCart] = useState<CartState>(EMPTY_CART);
  const [orders, setOrders] = useState<OrderSummary[]>([]);
  const [activeOrderId, setActiveOrderId] = useState<string | null>(null);
  const [liveStatus, setLiveStatus] = useState<{
    order_id: string;
    status: string;
    timeline: TimelineEntry[];
    eta_minutes: number;
  } | null>(null);
  const [cartError, setCartError] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  const refreshCart = useCallback(async () => {
    if (!token) return;
    try {
      const next = await fetchCart(token);
      setCart(next);
      setCartError(null);
    } catch (err) {
      setCartError(err instanceof Error ? err.message : "Failed to load cart");
    }
  }, [token]);

  const refreshOrders = useCallback(async () => {
    if (!token) return;
    try {
      const res = await fetchOrders(token);
      setOrders(res.orders || []);
    } catch {
      // Keep previous list on transient error.
    }
  }, [token]);

  useEffect(() => {
    if (!token) {
      setCart(EMPTY_CART);
      setOrders([]);
      setActiveOrderId(null);
      setLiveStatus(null);
      return;
    }
    void refreshCart();
    void refreshOrders();
  }, [token, refreshCart, refreshOrders]);

  // Live SSE tracker for the currently selected/most recent order.
  useEffect(() => {
    abortRef.current?.abort();
    if (!token || !activeOrderId) return;

    const controller = new AbortController();
    abortRef.current = controller;

    streamOrderStatus(
      token,
      activeOrderId,
      (ev) => {
        if (ev.event === "status") {
          setLiveStatus({
            order_id: String(ev.data.order_id ?? activeOrderId),
            status: String(ev.data.status ?? "PLACED"),
            timeline: Array.isArray(ev.data.timeline)
              ? (ev.data.timeline as TimelineEntry[])
              : [],
            eta_minutes: Number(ev.data.eta_minutes ?? 0),
          });
          void refreshOrders();
        }
      },
      controller.signal,
    ).catch(() => {
      // Ignore abort errors on unmount / order switch.
    });

    return () => {
      controller.abort();
    };
  }, [token, activeOrderId, refreshOrders]);

  const setItemQuantity = useCallback(
    async (dishId: string, quantity: number) => {
      if (!token) return;
      try {
        const next = await updateCartItem(token, {
          dish_id: dishId,
          quantity,
          mode: "set",
        });
        setCart(next);
        setCartError(null);
      } catch (err) {
        setCartError(
          err instanceof Error ? err.message : "Could not update cart",
        );
      }
    },
    [token],
  );

  const clearCart = useCallback(async () => {
    if (!token) return;
    try {
      const next = await clearCartApi(token);
      setCart(next);
      setCartError(null);
    } catch (err) {
      setCartError(err instanceof Error ? err.message : "Could not clear cart");
    }
  }, [token]);

  const cancelOrder = useCallback(
    async (orderId: string) => {
      if (!token) return;
      await cancelOrderApi(token, orderId);
      await refreshOrders();
    },
    [token, refreshOrders],
  );

  // Preference memory: derive most frequent non-cancelled past order.
  const usualOrder = useMemo<UsualOrder | null>(() => {
    const valid = orders.filter((o) => o.status !== "CANCELLED" && o.items.length > 0);
    if (valid.length === 0) return null;
    const counts = new Map<
      string,
      { order: OrderSummary; count: number }
    >();
    for (const o of valid) {
      const sig = `${o.restaurant.id}::${[...o.items]
        .sort((a, b) => a.dish_id.localeCompare(b.dish_id))
        .map((i) => `${i.dish_id}x${i.quantity}`)
        .join(",")}`;
      const existing = counts.get(sig);
      if (existing) {
        existing.count += 1;
      } else {
        counts.set(sig, { order: o, count: 1 });
      }
    }
    let best: { order: OrderSummary; count: number } | null = null;
    for (const entry of counts.values()) {
      if (!best || entry.count > best.count) best = entry;
    }
    if (!best) return null;
    const itemsText = best.order.items
      .map((i) => `${i.quantity}x ${i.name}`)
      .join(", ");
    return {
      restaurantId: best.order.restaurant.id,
      restaurantName: best.order.restaurant.name,
      count: best.count,
      summary: itemsText,
      items: best.order.items.map((i) => ({
        dish_id: i.dish_id,
        name: i.name,
        quantity: i.quantity,
      })),
    };
  }, [orders]);

  return {
    cart,
    setCart,
    cartError,
    refreshCart,
    setItemQuantity,
    clearCart,
    orders,
    refreshOrders,
    activeOrderId,
    setActiveOrderId,
    liveStatus,
    cancelOrder,
    usualOrder,
  };
}
