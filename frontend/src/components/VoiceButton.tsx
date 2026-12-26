import { useEffect, useRef, useState } from "react";
import { Mic, MicOff, Volume2, VolumeX } from "lucide-react";

interface SpeechRecognitionLike {
  lang: string;
  interimResults: boolean;
  maxAlternatives: number;
  onresult: ((ev: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
  onerror: (() => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
}

type SpeechRecognitionCtor = new () => SpeechRecognitionLike;

function getSpeechRecognitionCtor(): SpeechRecognitionCtor | null {
  if (typeof window === "undefined") return null;
  const w = window as unknown as {
    SpeechRecognition?: SpeechRecognitionCtor;
    webkitSpeechRecognition?: SpeechRecognitionCtor;
  };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

interface VoiceButtonProps {
  onTranscript: (text: string) => void;
  ttsEnabled: boolean;
  onToggleTts: () => void;
  disabled?: boolean;
}

/**
 * Web Speech API (`en-IN`) voice input + optional speech output toggle.
 * Gracefully hides mic button when the browser does not support SpeechRecognition.
 */
export function VoiceButton({
  onTranscript,
  ttsEnabled,
  onToggleTts,
  disabled,
}: VoiceButtonProps) {
  const [listening, setListening] = useState(false);
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);
  const ctor = getSpeechRecognitionCtor();
  const hasTTS =
    typeof window !== "undefined" && "speechSynthesis" in window;

  useEffect(() => {
    return () => {
      recognitionRef.current?.stop();
    };
  }, []);

  if (!ctor && !hasTTS) {
    return null;
  }

  const handleToggleMic = () => {
    if (!ctor || disabled) return;
    if (listening) {
      recognitionRef.current?.stop();
      setListening(false);
      return;
    }
    const rec = new ctor();
    rec.lang = "en-IN";
    rec.interimResults = false;
    rec.maxAlternatives = 1;
    rec.onresult = (ev) => {
      const first = ev.results?.[0]?.[0]?.transcript;
      if (first) onTranscript(first);
    };
    rec.onerror = () => setListening(false);
    rec.onend = () => setListening(false);
    recognitionRef.current = rec;
    setListening(true);
    try {
      rec.start();
    } catch {
      setListening(false);
    }
  };

  return (
    <div className="flex items-center gap-1">
      {ctor && (
        <button
          type="button"
          onClick={handleToggleMic}
          disabled={disabled}
          title={listening ? "Stop voice input" : "Speak (en-IN / Hinglish)"}
          aria-label={listening ? "Stop voice input" : "Start voice input"}
          className={`p-2 rounded-xl border transition ${
            listening
              ? "bg-red-50 border-red-300 text-red-600 animate-pulse"
              : "bg-stone-50 border-stone-200 text-stone-600 hover:bg-stone-100"
          }`}
        >
          {listening ? <MicOff className="w-4 h-4" /> : <Mic className="w-4 h-4" />}
        </button>
      )}
      {hasTTS && (
        <button
          type="button"
          onClick={onToggleTts}
          title={ttsEnabled ? "Disable voice replies" : "Enable voice replies"}
          aria-label={ttsEnabled ? "Disable voice replies" : "Enable voice replies"}
          className={`p-2 rounded-xl border transition ${
            ttsEnabled
              ? "bg-brand-50 border-brand-200 text-brand-700"
              : "bg-stone-50 border-stone-200 text-stone-500 hover:bg-stone-100"
          }`}
        >
          {ttsEnabled ? (
            <Volume2 className="w-4 h-4" />
          ) : (
            <VolumeX className="w-4 h-4" />
          )}
        </button>
      )}
    </div>
  );
}
