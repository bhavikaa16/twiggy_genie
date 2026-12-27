import { streamSSE, type SSEEvent } from "./sse";
import type {
  CartState,
  ChatSessionSummary,
  ContextSuggestions,
  OrderSummary,
  UserProfile,
} from "./types";

export class ApiError extends Error {
  status: number;
  code?: string;
  constructor(message: string, status: number, code?: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

async function apiFetch<T>(
  path: string,
  token: string | null,
  init: RequestInit = {},
): Promise<T> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(init.headers as Record<string, string> | undefined),
  };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  const resp = await fetch(path, { ...init, headers });
  const data = (await resp.json().catch(() => ({}))) as Record<string, unknown>;
  if (!resp.ok) {
    const errObj = data.error as { code?: string; message?: string } | undefined;
    const msg =
      errObj?.message ||
      (typeof data.message === "string" ? data.message : `HTTP ${resp.status}`);
    const code =
      errObj?.code || (typeof data.code === "string" ? data.code : undefined);
    throw new ApiError(msg, resp.status, code);
  }
  return data as T;
}

export interface AuthResponse {
  token: string;
  user: UserProfile;
}

export function signup(payload: {
  email: string;
  password: string;
  diet: string;
  allergens: string[];
  city: string;
  address?: string | null;
  default_budget?: number | null;
}): Promise<AuthResponse> {
  return apiFetch<AuthResponse>("/api/auth/signup", null, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function login(email: string, password: string): Promise<AuthResponse> {
  return apiFetch<AuthResponse>("/api/auth/login", null, {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
}

export function fetchProfile(token: string): Promise<UserProfile> {
  return apiFetch<UserProfile>("/api/profile", token);
}

export function updateProfile(
  token: string,
  payload: {
    address?: string | null;
    diet?: string;
    allergens?: string[];
    default_budget?: number | null;
    city?: string;
  },
): Promise<UserProfile> {
  return apiFetch<UserProfile>("/api/profile", token, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function fetchCart(token: string): Promise<CartState> {
  return apiFetch<CartState>("/api/cart", token);
}

export function updateCartItem(
  token: string,
  payload: {
    dish_id: string;
    quantity: number;
    mode?: "add" | "set";
    replace_cart?: boolean;
  },
): Promise<CartState> {
  return apiFetch<CartState>("/api/cart/items", token, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function clearCartApi(token: string): Promise<CartState> {
  return apiFetch<CartState>("/api/cart", token, { method: "DELETE" });
}

export function fetchOrders(
  token: string,
): Promise<{ ok: boolean; orders: OrderSummary[] }> {
  return apiFetch<{ ok: boolean; orders: OrderSummary[] }>("/api/orders", token);
}

export function fetchOrder(
  token: string,
  orderId: string,
): Promise<{ ok: boolean; order: OrderSummary }> {
  return apiFetch<{ ok: boolean; order: OrderSummary }>(
    `/api/orders/${encodeURIComponent(orderId)}`,
    token,
  );
}

export function cancelOrderApi(
  token: string,
  orderId: string,
): Promise<{ ok: boolean; order_id: string; status: string }> {
  return apiFetch(`/api/orders/${encodeURIComponent(orderId)}/cancel`, token, {
    method: "POST",
  });
}

export function fetchContextSuggestions(
  token: string,
  weather: string,
): Promise<ContextSuggestions> {
  return apiFetch<ContextSuggestions>(
    `/api/context/suggestions?weather=${encodeURIComponent(weather)}`,
    token,
  );
}

export function fetchChatSessions(
  token: string,
): Promise<{ ok: boolean; sessions: ChatSessionSummary[] }> {
  return apiFetch<{ ok: boolean; sessions: ChatSessionSummary[] }>(
    "/api/chat/sessions",
    token,
  );
}

export function fetchSessionMessages(
  token: string,
  sessionId: string,
): Promise<{
  ok: boolean;
  session_id: string;
  messages: Array<{ id: string; role: "user" | "assistant"; text: string }>;
}> {
  return apiFetch(
    `/api/chat/sessions/${encodeURIComponent(sessionId)}/messages`,
    token,
  );
}

export function streamChat(
  token: string,
  payload: { session_id: string | null; message: string },
  onEvent: (ev: SSEEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  return streamSSE(
    "/api/chat",
    {
      method: "POST",
      headers: {
        Authorization: `Bearer ${token}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify(payload),
    },
    onEvent,
    signal,
  );
}

export function streamChatConfirm(
  token: string,
  payload: { session_id: string; high_value: boolean },
  onEvent: (ev: SSEEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  return streamSSE(
    "/api/chat/confirm",
    {
      method: "POST",
      headers: {
        Authorization: `Bearer ${token}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify(payload),
    },
    onEvent,
    signal,
  );
}

export function streamOrderStatus(
  token: string,
  orderId: string,
  onEvent: (ev: SSEEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  return streamSSE(
    `/api/orders/${encodeURIComponent(orderId)}/events?poll_seconds=1.5`,
    {
      method: "GET",
      headers: { Authorization: `Bearer ${token}` },
    },
    onEvent,
    signal,
  );
}
