import { useCallback, useEffect, useRef, useState } from "react";
import {
  fetchChatSessions,
  fetchSessionMessages,
  streamChat,
  streamChatConfirm,
} from "../api/client";
import type { SSEEvent } from "../api/sse";
import type {
  CartState,
  ChatMessage,
  ChatSessionSummary,
  ConfirmPayload,
  TraceEvent,
} from "../api/types";

interface UseChatOptions {
  token: string | null;
  onCartUpdate: (cart: CartState) => void;
  onOrderPlaced: (orderId: string) => void;
  onSpeak?: (text: string) => void;
}

export function useChat({
  token,
  onCartUpdate,
  onOrderPlaced,
  onSpeak,
}: UseChatOptions) {
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [sessions, setSessions] = useState<ChatSessionSummary[]>([]);
  const [sessionsLoading, setSessionsLoading] = useState(false);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [traces, setTraces] = useState<TraceEvent[]>([]);
  const [sending, setSending] = useState(false);
  const [pendingConfirm, setPendingConfirm] = useState<ConfirmPayload | null>(
    null,
  );
  const pendingCallsRef = useRef<TraceEvent[]>([]);
  const abortRef = useRef<AbortController | null>(null);

  const refreshSessions = useCallback(async () => {
    if (!token) {
      setSessions([]);
      return;
    }
    setSessionsLoading(true);
    try {
      const res = await fetchChatSessions(token);
      setSessions(res.sessions || []);
    } catch {
      // Keep existing sessions list on transient failure.
    } finally {
      setSessionsLoading(false);
    }
  }, [token]);

  useEffect(() => {
    if (!token) {
      setSessionId(null);
      setSessions([]);
      setMessages([]);
      setTraces([]);
      setPendingConfirm(null);
      return;
    }
    void refreshSessions();
  }, [token, refreshSessions]);

  const handleSSEEvent = useCallback(
    (ev: SSEEvent, assistantId: string) => {
      switch (ev.event) {
        case "session": {
          if (typeof ev.data.session_id === "string") {
            setSessionId(ev.data.session_id);
          }
          break;
        }
        case "tool_call": {
          const entry: TraceEvent = {
            id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
            name: String(ev.data.name ?? "tool"),
            args:
              (ev.data.args as Record<string, unknown> | undefined) ?? {},
            timestamp: new Date().toLocaleTimeString(),
          };
          pendingCallsRef.current = [...pendingCallsRef.current, entry];
          setTraces((prev) => [...prev, entry]);
          break;
        }
        case "tool_result": {
          const name = String(ev.data.name ?? "tool");
          const ok = Boolean(ev.data.ok);
          const summary = String(ev.data.summary ?? "");
          const duration_ms =
            typeof ev.data.duration_ms === "number"
              ? ev.data.duration_ms
              : undefined;
          setTraces((prev) => {
            const idx = [...prev]
              .reverse()
              .findIndex((t) => t.name === name && t.ok === undefined);
            if (idx === -1) {
              return [
                ...prev,
                {
                  id: `${Date.now()}-res`,
                  name,
                  args: {},
                  ok,
                  summary,
                  duration_ms,
                  result: ev.data.result,
                  timestamp: new Date().toLocaleTimeString(),
                },
              ];
            }
            const realIdx = prev.length - 1 - idx;
            const copy = [...prev];
            copy[realIdx] = {
              ...copy[realIdx],
              ok,
              summary,
              duration_ms,
              result: ev.data.result,
            };
            return copy;
          });
          break;
        }
        case "cart": {
          onCartUpdate(ev.data as unknown as CartState);
          // Any cart change clears the active confirm card in UI.
          setPendingConfirm(null);
          break;
        }
        case "confirm_required": {
          const payload = ev.data as unknown as ConfirmPayload;
          setPendingConfirm((prev) => ({
            ...prev,
            ...payload,
            requires_confirm_high_value: Boolean(
              payload.requires_confirm_high_value,
            ),
            reasons: Array.isArray(payload.reasons) ? payload.reasons : [],
          }));
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantId
                ? {
                    ...m,
                    confirm: {
                      ...(m.confirm || {}),
                      ...payload,
                      requires_confirm_high_value: Boolean(
                        payload.requires_confirm_high_value,
                      ),
                      reasons: Array.isArray(payload.reasons)
                        ? payload.reasons
                        : [],
                    },
                  }
                : m,
            ),
          );
          break;
        }
        case "order": {
          const orderId = String(ev.data.order_id ?? "");
          setPendingConfirm(null);
          if (orderId) {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId ? { ...m, orderId } : m,
              ),
            );
            onOrderPlaced(orderId);
          }
          break;
        }
        case "token": {
          const chunk = String(ev.data.text ?? "");
          if (chunk) {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId
                  ? { ...m, text: m.text ? `${m.text}\n${chunk}` : chunk }
                  : m,
              ),
            );
            onSpeak?.(chunk);
          }
          break;
        }
        case "error": {
          const errMsg = String(ev.data.message ?? "Something went wrong.");
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantId
                ? { ...m, role: "error", text: m.text || errMsg }
                : m,
            ),
          );
          break;
        }
        case "done":
          break;
      }
    },
    [onCartUpdate, onOrderPlaced, onSpeak],
  );

  const sendMessage = useCallback(
    async (text: string) => {
      if (!token || !text.trim() || sending) return;
      const userText = text.trim();
      const userId = `u-${Date.now()}`;
      const assistantId = `a-${Date.now() + 1}`;
      setMessages((prev) => [
        ...prev,
        { id: userId, role: "user", text: userText },
        { id: assistantId, role: "assistant", text: "" },
      ]);
      setSending(true);
      const controller = new AbortController();
      abortRef.current = controller;

      try {
        await streamChat(
          token,
          { session_id: sessionId, message: userText },
          (ev) => handleSSEEvent(ev, assistantId),
          controller.signal,
        );
      } catch (err) {
        const msg = err instanceof Error ? err.message : "Network error";
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantId ? { ...m, role: "error", text: msg } : m,
          ),
        );
      } finally {
        setSending(false);
        setMessages((prev) =>
          prev.filter(
            (m) =>
              m.id !== assistantId ||
              Boolean(m.text) ||
              Boolean(m.confirm) ||
              Boolean(m.orderId),
          ),
        );
        void refreshSessions();
      }
    },
    [token, sessionId, sending, handleSSEEvent, refreshSessions],
  );

  const confirmOrder = useCallback(
    async (highValue: boolean) => {
      if (!token || !sessionId || sending) return;
      const assistantId = `c-${Date.now()}`;
      setMessages((prev) => [
        ...prev,
        { id: assistantId, role: "assistant", text: "" },
      ]);
      setSending(true);
      const controller = new AbortController();
      abortRef.current = controller;
      try {
        await streamChatConfirm(
          token,
          { session_id: sessionId, high_value: highValue },
          (ev) => handleSSEEvent(ev, assistantId),
          controller.signal,
        );
      } catch (err) {
        const msg = err instanceof Error ? err.message : "Confirmation failed";
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantId ? { ...m, role: "error", text: msg } : m,
          ),
        );
      } finally {
        setSending(false);
      }
    },
    [token, sessionId, sending, handleSSEEvent],
  );

  const clearTrace = useCallback(() => setTraces([]), []);

  const startNewChat = useCallback(() => {
    abortRef.current?.abort();
    abortRef.current = null;
    setSending(false);
    setSessionId(null);
    setMessages([]);
    setTraces([]);
    pendingCallsRef.current = [];
    setPendingConfirm(null);
  }, []);

  const loadSession = useCallback(
    async (targetSessionId: string) => {
      if (!token) return;
      abortRef.current?.abort();
      abortRef.current = null;
      setSending(false);
      setPendingConfirm(null);
      setTraces([]);
      pendingCallsRef.current = [];
      try {
        const res = await fetchSessionMessages(token, targetSessionId);
        setSessionId(res.session_id);
        setMessages(
          res.messages.map((m) => ({
            id: m.id,
            role: m.role,
            text: m.text,
          })),
        );
      } catch (err) {
        const msg =
          err instanceof Error ? err.message : "Could not load chat session";
        setMessages([{ id: `err-${Date.now()}`, role: "error", text: msg }]);
      }
    },
    [token],
  );

  return {
    sessionId,
    sessions,
    sessionsLoading,
    messages,
    traces,
    sending,
    pendingConfirm,
    sendMessage,
    confirmOrder,
    clearTrace,
    refreshSessions,
    startNewChat,
    loadSession,
  };
}
