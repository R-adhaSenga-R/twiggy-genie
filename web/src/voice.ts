// Speech in and out, with the browser's own tools. A spoken message goes the same way as a typed
// one, so a spoken "yes" passes the same check on the server.
import { useCallback, useEffect, useRef, useState } from "react";

interface Recognition {
  lang: string;
  interimResults: boolean;
  onresult: (event: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void;
  onerror: (event: { error: string }) => void;
  onend: () => void;
  start(): void;
  stop(): void;
  abort(): void;
}
type Maker = new () => Recognition;

const speechWindow = window as unknown as { SpeechRecognition?: Maker; webkitSpeechRecognition?: Maker };
const Maker = speechWindow.SpeechRecognition ?? speechWindow.webkitSpeechRecognition;
export const canListen = Boolean(Maker);

export type VoiceLanguage = "en-IN" | "hi-IN";
const SAVED = "twiggy-voice-language";

const PROBLEMS: Record<string, string> = {
  "not-allowed": "The microphone is blocked. Allow it in your browser settings, or type instead.",
  "service-not-allowed": "This browser does not allow speech input here. Please type instead.",
  "audio-capture": "No microphone was found. Please type instead.",
  "no-speech": "I did not hear anything. Please try again.",
  network: "Speech input needs an internet connection. Please type instead.",
};

/** Plain sentences, because a voice would read signs such as * and ₹ badly. */
export function speakable(text: string): string[] {
  const rupees = /[\u0900-\u097F]/.test(text) ? "रुपये" : "rupees";
  return text
    .replace(/\*\*/g, "")
    .replace(/^\s*(?:[-*•]|\d+\.)\s+/gm, "")
    .replace(/₹\s*(\d[\d,]*)/g, (_, amount: string) => `${amount.replaceAll(",", "")} ${rupees}`)
    .split(/(?<=[.!?।])\s+|\n+/)
    .map((sentence) => sentence.trim())
    .filter(Boolean);
}

export function hush() {
  window.speechSynthesis?.cancel();
}

export function speak(text: string) {
  if (!window.speechSynthesis) return;
  hush();
  // One sentence at a time, because some browsers stop in the middle of a long text.
  for (const sentence of speakable(text)) {
    const words = new SpeechSynthesisUtterance(sentence);
    words.lang = /[\u0900-\u097F]/.test(sentence) ? "hi-IN" : "en-IN";
    window.speechSynthesis.speak(words);
  }
}

export function useVoice(onWords: (text: string) => void, onSaid: (text: string) => void, onProblem: (text: string) => void) {
  const [listening, setListening] = useState(false);
  const [language, setLanguage] = useState<VoiceLanguage>(() => (localStorage.getItem(SAVED) === "hi-IN" ? "hi-IN" : "en-IN"));
  const active = useRef<Recognition | null>(null);
  const latest = useRef({ onWords, onSaid, onProblem });
  useEffect(() => {
    latest.current = { onWords, onSaid, onProblem };
  });

  const cancel = useCallback(() => {
    const recognition = active.current;
    active.current = null; // its last events no longer count
    recognition?.abort();
    setListening(false);
  }, []);
  useEffect(
    () => () => {
      cancel();
      hush();
    },
    [cancel],
  );

  function toggle() {
    if (active.current) {
      active.current.stop(); // what was said so far still counts
      return;
    }
    if (!Maker) return;
    hush();
    // Phones allow speech only after a tap, so make a silent start now for the reply later.
    window.speechSynthesis?.speak(new SpeechSynthesisUtterance(""));
    const recognition = new Maker();
    let heard = "";
    let failed = false;
    recognition.lang = language;
    recognition.interimResults = true;
    recognition.onresult = (event) => {
      if (active.current !== recognition) return;
      heard = Array.from(event.results, (result) => result[0]?.transcript ?? "").join("").trim();
      latest.current.onWords(heard);
    };
    recognition.onerror = (event) => {
      if (active.current !== recognition || event.error === "aborted") return;
      failed = true;
      latest.current.onProblem(PROBLEMS[event.error] ?? "Speech input did not work. Please type instead.");
    };
    recognition.onend = () => {
      if (active.current !== recognition) return;
      active.current = null;
      setListening(false);
      if (heard && !failed) latest.current.onSaid(heard);
    };
    active.current = recognition;
    try {
      recognition.start();
      setListening(true);
    } catch {
      active.current = null;
      latest.current.onProblem("Speech input did not start. Please try again.");
    }
  }

  function switchLanguage() {
    const next = language === "en-IN" ? "hi-IN" : "en-IN";
    localStorage.setItem(SAVED, next);
    setLanguage(next);
  }

  return { listening, toggle, cancel, language, switchLanguage };
}
