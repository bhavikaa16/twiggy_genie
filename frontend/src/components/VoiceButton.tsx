import { useEffect, useRef, useState } from "react";
import { Mic, Volume2, VolumeX } from "lucide-react";

interface SpeechRecognitionResultLike {
  readonly isFinal?: boolean;
  readonly length: number;
  readonly [index: number]: { readonly transcript: string };
}

interface SpeechRecognitionEventLike {
  readonly resultIndex?: number;
  readonly results: ArrayLike<SpeechRecognitionResultLike>;
}

interface SpeechRecognitionLike {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  maxAlternatives: number;
  onresult: ((ev: SpeechRecognitionEventLike) => void) | null;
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
 * Gracefully hides the mic button when the browser does not support SpeechRecognition.
 */
export function VoiceButton({
  onTranscript,
  ttsEnabled,
  onToggleTts,
  disabled,
}: VoiceButtonProps) {
  const [listening, setListening] = useState(false);
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);
  const emittedRef = useRef(false);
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
    rec.continuous = false;
    rec.interimResults = false;
    rec.maxAlternatives = 1;
    emittedRef.current = false;

    rec.onresult = (ev) => {
      if (emittedRef.current) return;
      const startIdx = ev.resultIndex ?? 0;
      const finalChunks: string[] = [];
      for (let i = startIdx; i < ev.results.length; i += 1) {
        const res = ev.results[i];
        // Guard against browsers that emit interim results even when interimResults=false.
        if (res.isFinal === false) continue;
        const transcript = res[0]?.transcript?.trim();
        if (transcript) {
          finalChunks.push(transcript);
        }
      }
      const combined = finalChunks.join(" ").trim();
      if (combined) {
        emittedRef.current = true;
        onTranscript(combined);
      }
    };
    rec.onerror = () => setListening(false);
    rec.onend = () => {
      recognitionRef.current = null;
      setListening(false);
    };
    recognitionRef.current = rec;
    setListening(true);
    try {
      rec.start();
    } catch {
      recognitionRef.current = null;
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
          title={listening ? "Listening… click to stop" : "Click to speak"}
          aria-label={listening ? "Stop listening" : "Click to speak"}
          aria-pressed={listening}
          className={`inline-flex items-center gap-1.5 rounded-xl border transition ${
            listening
              ? "px-2.5 py-2 bg-red-50 border-red-300 text-red-600"
              : "p-2 bg-stone-50 border-stone-200 text-stone-600 hover:bg-stone-100"
          }`}
        >
          <Mic className={`w-4 h-4 ${listening ? "animate-pulse" : ""}`} />
          {listening && (
            <span className="inline-flex items-center gap-1 text-xs font-medium whitespace-nowrap">
              <span className="w-2 h-2 rounded-full bg-red-500 animate-pulse" />
              Listening...
            </span>
          )}
        </button>
      )}
      {hasTTS && (
        <button
          type="button"
          onClick={onToggleTts}
          title={ttsEnabled ? "Voice replies on" : "Voice replies off"}
          aria-label={ttsEnabled ? "Voice replies on" : "Voice replies off"}
          aria-pressed={ttsEnabled}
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
