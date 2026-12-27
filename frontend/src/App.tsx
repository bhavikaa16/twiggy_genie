import { useCallback, useEffect, useState } from "react";
import {
  Brain,
  History,
  MessageSquarePlus,
  ShieldCheck,
  ShoppingBag,
  Sparkles,
  User as UserIcon,
} from "lucide-react";
import { fetchContextSuggestions } from "./api/client";
import type { ContextSuggestions } from "./api/types";
import { AuthScreen, ProfileModal } from "./components/Auth";
import { CartPanel } from "./components/CartPanel";
import { Chat } from "./components/Chat";
import { ChatHistoryDrawer } from "./components/ChatHistoryDrawer";
import { TraceDrawer } from "./components/TraceDrawer";
import { useAuth } from "./hooks/useAuth";
import { useCartAndOrders } from "./hooks/useCartAndOrders";
import { useChat } from "./hooks/useChat";

export default function App() {
  const { token, user, setUser, setAuth, logout, loading } = useAuth();
  const {
    cart,
    setCart,
    cartError,
    setItemQuantity,
    clearCart,
    setActiveOrderId,
    liveStatus,
    cancelOrder,
    usualOrder,
  } = useCartAndOrders(token);

  const [traceOpen, setTraceOpen] = useState(false);
  const [chatsOpen, setChatsOpen] = useState(false);
  const [cartSheetOpen, setCartSheetOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  const [weather, setWeather] = useState("clear");
  const [suggestions, setSuggestions] = useState<ContextSuggestions | null>(
    null,
  );
  const [suggestionsLoading, setSuggestionsLoading] = useState(false);
  const [ttsEnabled, setTtsEnabled] = useState(false);

  const speak = useCallback(
    (text: string) => {
      if (!ttsEnabled || typeof window === "undefined" || !("speechSynthesis" in window)) {
        return;
      }
      try {
        window.speechSynthesis.cancel();
        const utter = new SpeechSynthesisUtterance(text);
        utter.lang = "en-IN";
        window.speechSynthesis.speak(utter);
      } catch {
        // Ignore TTS playback errors silently.
      }
    },
    [ttsEnabled],
  );

  const {
    sessionId,
    sessions,
    sessionsLoading,
    messages,
    traces,
    sending,
    sendMessage,
    confirmOrder,
    clearTrace,
    refreshSessions,
    startNewChat,
    loadSession,
  } = useChat({
    token,
    onCartUpdate: setCart,
    onOrderPlaced: (orderId) => {
      setActiveOrderId(orderId);
      setCart({
        ok: true,
        items: [],
        restaurant: null,
        total: 0,
        eta_minutes: null,
        warnings: [],
      });
    },
    onSpeak: speak,
  });

  useEffect(() => {
    if (!token || !user) return;
    let cancelled = false;
    setSuggestionsLoading(true);
    fetchContextSuggestions(token, weather)
      .then((res) => {
        if (!cancelled) setSuggestions(res);
      })
      .catch(() => {
        if (!cancelled) setSuggestions(null);
      })
      .finally(() => {
        if (!cancelled) setSuggestionsLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [token, user, weather]);

  if (loading) {
    return (
      <div className="h-screen bg-canvas flex items-center justify-center text-sm text-stone-500">
        Loading Twiggy Genie…
      </div>
    );
  }

  if (!token || !user) {
    return <AuthScreen onAuthenticated={setAuth} />;
  }

  const cartCount = cart.items.reduce((acc, i) => acc + i.quantity, 0);

  return (
    <div className="h-screen flex flex-col bg-canvas overflow-hidden">
      {/* Header */}
      <header className="h-14 shrink-0 px-4 bg-white border-b border-stone-200 flex items-center justify-between gap-2">
        <div className="flex items-center gap-2.5 min-w-0">
          <div className="w-8 h-8 rounded-xl bg-brand-600 text-white flex items-center justify-center shrink-0">
            <Sparkles className="w-4 h-4" />
          </div>
          <div className="min-w-0">
            <h1 className="text-sm font-bold text-stone-900 leading-tight truncate">
              Twiggy Genie
            </h1>
            <div className="hidden sm:flex items-center gap-1.5 text-[11px] text-stone-500">
              <ShieldCheck className="w-3 h-3 text-emerald-600" />
              <span className="capitalize">{user.diet}</span>
              <span>•</span>
              <span>{user.city}</span>
              {user.allergens.length > 0 && (
                <>
                  <span>•</span>
                  <span className="text-red-600 font-medium">
                    No {user.allergens.join(", ")}
                  </span>
                </>
              )}
            </div>
          </div>
        </div>

        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => {
              void refreshSessions();
              setChatsOpen(true);
            }}
            className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl border border-stone-200 bg-stone-50 hover:bg-stone-100 text-xs font-medium text-stone-700 transition"
            aria-label="Open chat history"
          >
            <History className="w-3.5 h-3.5 text-brand-600" />
            <span className="hidden sm:inline">Chats</span>
          </button>

          <button
            type="button"
            onClick={startNewChat}
            className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl border border-brand-200 bg-brand-50 hover:bg-brand-100 text-xs font-semibold text-brand-700 transition"
            aria-label="Start a new chat"
          >
            <MessageSquarePlus className="w-3.5 h-3.5" />
            <span className="hidden sm:inline">+ New Chat</span>
          </button>

          <button
            type="button"
            onClick={() => setTraceOpen(true)}
            className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl border border-stone-200 bg-stone-50 hover:bg-stone-100 text-xs font-medium text-stone-700 transition"
          >
            <Brain className="w-3.5 h-3.5 text-brand-600" />
            <span className="hidden sm:inline">Agent Brain</span>
            {traces.length > 0 && (
              <span className="px-1.5 py-0.5 text-[10px] rounded-full bg-brand-100 text-brand-700 font-semibold">
                {traces.length}
              </span>
            )}
          </button>

          <button
            type="button"
            onClick={() => setCartSheetOpen(true)}
            className="lg:hidden inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl border border-stone-200 bg-stone-50 hover:bg-stone-100 text-xs font-medium text-stone-700 transition"
          >
            <ShoppingBag className="w-3.5 h-3.5 text-brand-600" />
            {cartCount > 0 && (
              <span className="px-1.5 py-0.5 text-[10px] rounded-full bg-brand-600 text-white font-semibold">
                {cartCount}
              </span>
            )}
          </button>

          <button
            type="button"
            onClick={() => setProfileOpen(true)}
            className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl border border-stone-200 bg-white hover:bg-stone-50 text-xs font-medium text-stone-700 transition"
            aria-label="Open profile settings"
          >
            <UserIcon className="w-3.5 h-3.5" />
            <span className="hidden md:inline">Profile</span>
          </button>
        </div>
      </header>

      {/* Main layout: Chat center + Cart right (sheet on mobile) */}
      <div className="flex-1 flex min-h-0 overflow-hidden">
        <main className="flex-1 min-w-0 h-full">
          <Chat
            user={user}
            messages={messages}
            sending={sending}
            usualOrder={usualOrder}
            weather={weather}
            suggestions={suggestions}
            suggestionsLoading={suggestionsLoading}
            liveOrder={liveStatus}
            ttsEnabled={ttsEnabled}
            onToggleTts={() => setTtsEnabled((v) => !v)}
            onWeatherChange={setWeather}
            onSend={sendMessage}
            onConfirm={confirmOrder}
            onCancelOrder={cancelOrder}
          />
        </main>

        <aside className="hidden lg:block w-[340px] shrink-0 border-l border-stone-200 h-full">
          <CartPanel
            cart={cart}
            error={cartError}
            sending={sending}
            onSetQuantity={setItemQuantity}
            onClear={clearCart}
            onPreview={() => sendMessage("Preview my cart for checkout")}
          />
        </aside>
      </div>

      {/* Mobile Cart sheet */}
      {cartSheetOpen && (
        <div className="fixed inset-0 z-40 lg:hidden flex justify-end">
          <div
            className="absolute inset-0 bg-stone-900/30"
            onClick={() => setCartSheetOpen(false)}
          />
          <div className="relative z-10 w-full max-w-sm h-full shadow-xl">
            <CartPanel
              cart={cart}
              error={cartError}
              sending={sending}
              onSetQuantity={setItemQuantity}
              onClear={clearCart}
              onPreview={() => {
                setCartSheetOpen(false);
                void sendMessage("Preview my cart for checkout");
              }}
              onCloseSheet={() => setCartSheetOpen(false)}
            />
          </div>
        </div>
      )}

      <ChatHistoryDrawer
        open={chatsOpen}
        sessions={sessions}
        activeSessionId={sessionId}
        loading={sessionsLoading}
        onClose={() => setChatsOpen(false)}
        onNewChat={startNewChat}
        onSelectSession={(id) => void loadSession(id)}
      />

      <TraceDrawer
        open={traceOpen}
        traces={traces}
        onClose={() => setTraceOpen(false)}
        onClear={clearTrace}
      />

      {profileOpen && (
        <ProfileModal
          token={token}
          user={user}
          onClose={() => setProfileOpen(false)}
          onUpdated={setUser}
          onLogout={logout}
        />
      )}
    </div>
  );
}
