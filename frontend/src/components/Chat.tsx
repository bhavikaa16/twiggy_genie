import { useEffect, useRef, useState, type FormEvent } from "react";
import {
  CloudRain,
  RotateCcw,
  Send,
  Snowflake,
  Sparkles,
  Sun,
  ThermometerSun,
} from "lucide-react";
import type {
  ChatMessage,
  ContextSuggestions,
  TimelineEntry,
  UserProfile,
  UsualOrder,
} from "../api/types";
import { ConfirmCard } from "./ConfirmCard";
import { Tracker } from "./Tracker";
import { VoiceButton } from "./VoiceButton";

const WEATHER_OPTIONS = [
  { id: "clear", label: "Clear", icon: Sun },
  { id: "rainy", label: "Rainy", icon: CloudRain },
  { id: "hot", label: "Hot", icon: ThermometerSun },
  { id: "cold", label: "Cold", icon: Snowflake },
] as const;

interface ChatProps {
  user: UserProfile;
  messages: ChatMessage[];
  sending: boolean;
  usualOrder: UsualOrder | null;
  weather: string;
  suggestions: ContextSuggestions | null;
  suggestionsLoading?: boolean;
  liveOrder: {
    order_id: string;
    status: string;
    timeline: TimelineEntry[];
    eta_minutes: number;
  } | null;
  ttsEnabled: boolean;
  onToggleTts: () => void;
  onWeatherChange: (weather: string) => void;
  onSend: (text: string) => void;
  onConfirm: (highValue: boolean) => void;
  onCancelOrder: (orderId: string) => Promise<void>;
}

export function Chat({
  user,
  messages,
  sending,
  usualOrder,
  weather,
  suggestions,
  suggestionsLoading,
  liveOrder,
  ttsEnabled,
  onToggleTts,
  onWeatherChange,
  onSend,
  onConfirm,
  onCancelOrder,
}: ChatProps) {
  const [input, setInput] = useState("");
  const inputRef = useRef<HTMLInputElement | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, liveOrder]);

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!input.trim() || sending) return;
    onSend(input);
    setInput("");
  };

  const handleEditFromCard = () => {
    setInput("Wait, make a change: ");
    inputRef.current?.focus();
  };

  return (
    <div className="flex-1 flex flex-col min-w-0 h-full">
      {/* Top context strip: IST meal period + weather selector + quick chips */}
      <div className="px-4 py-2.5 border-b border-stone-200 bg-white/80 backdrop-blur-xs space-y-2">
        <div className="flex items-center justify-between gap-2 flex-wrap">
          <div className="flex items-center gap-1.5 text-xs text-stone-600">
            <Sparkles className="w-3.5 h-3.5 text-brand-600" />
            <span className="font-semibold capitalize">
              {suggestions?.meal_period.replace("_", " ") || "Meal"} picks
            </span>
            <span className="text-stone-400">in {user.city}</span>
          </div>

          <div className="flex items-center gap-1 bg-stone-100 p-0.5 rounded-lg">
            {WEATHER_OPTIONS.map((opt) => {
              const Icon = opt.icon;
              const active = weather === opt.id;
              return (
                <button
                  key={opt.id}
                  type="button"
                  onClick={() => onWeatherChange(opt.id)}
                  className={`inline-flex items-center gap-1 px-2 py-1 rounded-md text-[11px] font-medium transition ${
                    active
                      ? "bg-white text-brand-700 shadow-xs"
                      : "text-stone-500 hover:text-stone-800"
                  }`}
                >
                  <Icon className="w-3 h-3" />
                  <span className="hidden sm:inline">{opt.label}</span>
                </button>
              );
            })}
          </div>
        </div>

        <div
          className={`flex items-center gap-1.5 overflow-x-auto pb-0.5 transition-opacity ${
            suggestionsLoading ? "opacity-60" : "opacity-100"
          }`}
        >
          {usualOrder && (
            <button
              type="button"
              disabled={sending}
              onClick={() =>
                onSend(
                  `Order my usual from ${usualOrder.restaurantName}: ${usualOrder.summary}`,
                )
              }
              className="shrink-0 inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-brand-50 border border-brand-200 text-brand-700 hover:bg-brand-100 text-[11px] font-semibold transition"
            >
              <RotateCcw className="w-3 h-3" />
              Order your usual from {usualOrder.restaurantName}?
            </button>
          )}
          {suggestionsLoading && (!suggestions?.suggestions || suggestions.suggestions.length === 0) ? (
            <span className="text-[11px] text-stone-400 px-1 py-1">
              Loading {weather} picks…
            </span>
          ) : (
            suggestions?.suggestions?.map((item) => (
              <button
                key={`${weather}-${item.dish_id}`}
                type="button"
                disabled={sending}
                onClick={() => onSend(item.prompt)}
                title={`${item.prompt} · ${item.eta_mins}m · spice ${item.spice_level}/5`}
                className="shrink-0 px-2.5 py-1 rounded-full bg-stone-50 border border-stone-200 hover:border-brand-300 hover:bg-brand-50/50 text-stone-700 text-[11px] font-medium transition"
              >
                {item.dish_name} · {item.restaurant_name} · ₹{item.price}
              </button>
            ))
          )}
        </div>
      </div>

      {/* Message stream */}
      <div className="flex-1 overflow-y-auto px-4 py-5 space-y-4">
        {messages.length === 0 && (
          <div className="max-w-lg mx-auto text-center py-8 space-y-4">
            <div className="w-14 h-14 rounded-2xl bg-brand-600 text-white flex items-center justify-center mx-auto shadow-sm">
              <Sparkles className="w-7 h-7" />
            </div>
            <div>
              <h2 className="text-lg font-bold text-stone-900">
                What are you craving, chef?
              </h2>
              <p className="text-xs text-stone-500 mt-1">
                English & Hinglish supported. Your{" "}
                <strong className="text-stone-700">{user.diet}</strong> diet
                {user.allergens.length > 0 && (
                  <>
                    {" "}
                    and{" "}
                    <strong className="text-red-600">
                      {user.allergens.join(", ")}
                    </strong>{" "}
                    allergen blocks
                  </>
                )}{" "}
                are enforced in server code.
              </p>
            </div>
            <div className="flex flex-wrap justify-center gap-2">
              {[
                "Find something spicy under ₹400",
                "Quick lunch under 30 mins",
                "Kuch sweet dikhao",
                "Show me Jain-friendly options",
              ].map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  disabled={sending}
                  onClick={() => onSend(prompt)}
                  className="px-3 py-1.5 rounded-full bg-white border border-stone-200 hover:border-brand-300 hover:text-brand-700 text-xs font-medium text-stone-700 shadow-xs transition"
                >
                  {prompt}
                </button>
              ))}
            </div>
          </div>
        )}

        {messages.map((msg) => (
          <div
            key={msg.id}
            className={`flex flex-col ${
              msg.role === "user" ? "items-end" : "items-start"
            }`}
          >
            <div
              className={`max-w-[85%] sm:max-w-[75%] rounded-2xl px-4 py-2.5 text-sm whitespace-pre-wrap leading-relaxed shadow-xs ${
                msg.role === "user"
                  ? "bg-brand-600 text-white rounded-br-md"
                  : msg.role === "error"
                    ? "bg-red-50 text-red-700 border border-red-200 rounded-bl-md"
                    : "bg-white text-stone-800 border border-stone-200 rounded-bl-md"
              }`}
            >
              {msg.text || (sending && msg.role === "assistant" ? "Thinking..." : "")}
            </div>

            {msg.confirm && (
              <div className="w-full max-w-sm">
                <ConfirmCard
                  confirm={msg.confirm}
                  disabled={sending}
                  onConfirm={onConfirm}
                  onEdit={handleEditFromCard}
                />
              </div>
            )}
          </div>
        ))}

        {liveOrder && (
          <div className="max-w-sm">
            <Tracker
              orderId={liveOrder.order_id}
              status={liveOrder.status}
              timeline={liveOrder.timeline}
              etaMinutes={liveOrder.eta_minutes}
              onCancel={onCancelOrder}
            />
          </div>
        )}

        <div ref={bottomRef} />
      </div>

      {/* Composer */}
      <form
        onSubmit={handleSubmit}
        className="p-3 sm:p-4 border-t border-stone-200 bg-white flex items-center gap-2"
      >
        <VoiceButton
          onTranscript={(text) => {
            const cleaned = text.trim();
            if (!cleaned) return;
            setInput((prev) => {
              const base = prev.trim();
              return base ? `${base} ${cleaned}` : cleaned;
            });
            inputRef.current?.focus();
          }}
          ttsEnabled={ttsEnabled}
          onToggleTts={onToggleTts}
          disabled={sending}
        />
        <input
          ref={inputRef}
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          disabled={sending}
          placeholder="Ask Genie… e.g. 'kuch spicy bina peanut ₹400 ke andar'"
          className="flex-1 px-3.5 py-2.5 rounded-xl border border-stone-300 text-sm focus:outline-none focus:ring-2 focus:ring-brand-500/40 focus:border-brand-600 disabled:bg-stone-50"
        />
        <button
          type="submit"
          disabled={sending || !input.trim()}
          className="p-2.5 rounded-xl bg-brand-600 hover:bg-brand-700 disabled:opacity-40 text-white transition shadow-sm"
          aria-label="Send message"
        >
          <Send className="w-4 h-4" />
        </button>
      </form>
    </div>
  );
}
