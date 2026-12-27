// The fixed chat window with Genie.
import { type FormEvent, useEffect, useRef, useState } from "react";
import { api, ApiError, type Cart, type Dish, type Me, type PlaceResult, type Preview, type SearchResult, type Step } from "./api";
import { DishFacts, GenieMark, Icon, RichText, rupees, VegMark } from "./bits";
import type { Pending } from "./Panel";
import { canListen, hush, speak, useVoice } from "./voice";

interface GenieEntry {
  kind: "genie";
  text: string;
  steps: (Step | { id: string; name: string; running: true })[];
  dishes: Dish[];
  /** The confirmation id that Genie asked about in this reply. */
  ask: string | null;
}
type Entry = { kind: "user" | "note" | "error"; text: string } | GenieEntry;

const RUNNING: Record<string, string> = {
  search_restaurants: "Searching",
  get_menu: "Opening the menu",
  add_to_cart: "Adding to the cart",
  update_cart_item: "Changing the cart",
  preview_order: "Checking the order",
  place_order: "Placing the order",
};

function suggestions(): { label: string; hint: string; icon: string }[] {
  const hour = new Date().getHours();
  const meal =
    hour < 5
      ? { label: "Something quick for a late night", hint: "Open right now", icon: "🌙" }
      : hour < 11
        ? { label: "Idli or dosa for breakfast", hint: "South Indian pick", icon: "☀️" }
        : hour < 16
          ? { label: "A filling lunch under ₹300", hint: "Budget-friendly", icon: "🍱" }
          : hour < 19
            ? { label: "Chaat for an evening snack", hint: "Tangy & crisp", icon: "🥟" }
            : { label: "A good dinner under ₹350", hint: "Evening comfort", icon: "🍛" };
  return [
    meal,
    { label: "Something spicy in 30 minutes", hint: "Fast & bold", icon: "🌶️" },
    { label: "Surprise me under ₹200", hint: "Chef's pick", icon: "✨" },
  ];
}

function Steps({ entry }: { entry: GenieEntry }) {
  return (
    <ul className="steps">
      {entry.steps.map((step) =>
        "running" in step ? (
          <li key={step.id} className="running">
            <span className="step-dot" aria-hidden="true" />
            <span>{RUNNING[step.name] ?? "Working"}…</span>
          </li>
        ) : (
          <li key={step.id} className={step.ok ? "ok" : "refused"}>
            <details>
              <summary>
                <span className="step-dot" aria-hidden="true" />
                <span>{step.summary}</span>
              </summary>
              <pre>
                {step.name}({JSON.stringify(step.args)}){step.error && `\n${step.error}`}
              </pre>
            </details>
          </li>
        ),
      )}
    </ul>
  );
}

export interface ChatProps {
  me: Me;
  cart: Cart | null;
  pending: Pending | null;
  notes: string[];
  open: boolean;
  onResult: (tool: string, result: unknown) => void;
  onTurnEnd: () => void;
  onCutOff: () => void;
  onAdd: (dish: Dish) => Promise<void>;
  onOpenCart: () => void;
  onClose: () => void;
}

export function Chat({ me, cart, pending, notes, open, onResult, onTurnEnd, onCutOff, onAdd, onOpenCart, onClose }: ChatProps) {
  const [entries, setEntries] = useState<Entry[]>([]);
  const [conversation, setConversation] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [voiceProblem, setVoiceProblem] = useState(""); // not in the log, where it would end a waiting question
  const end = useRef<HTMLDivElement>(null);
  const shownNotes = useRef(0);

  useEffect(() => {
    api.history().then(
      ({ conversation_id, messages }) => {
        setConversation((now) => now ?? conversation_id); // a message may already be on its way
        setEntries((now) => [
          ...messages.map((m): Entry => (m.role === "user" ? { kind: "user", text: m.text } : { kind: "genie", text: m.text, steps: m.trace, dishes: [], ask: null })),
          ...now,
        ]);
      },
      () => {}, // an empty chat is a fine starting point
    );
  }, []);

  useEffect(() => {
    const fresh = notes.slice(shownNotes.current);
    shownNotes.current = notes.length;
    if (fresh.length) setEntries((now) => [...now, ...fresh.map((text): Entry => ({ kind: "note", text }))]);
  }, [notes]);

  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [entries, open]);

  /** Change the reply that is being written. */
  const update = (change: (entry: GenieEntry) => GenieEntry) =>
    setEntries((now) => {
      const index = now.findLastIndex((e) => e.kind === "genie");
      return now.map((e, i) => (i === index && e.kind === "genie" ? change(e) : e));
    });

  async function send(message: string, spoken = false) {
    if (busy || !message.trim()) return;
    voice.cancel();
    hush();
    setVoiceProblem("");
    let answer = "";
    setBusy(true);
    setDraft("");
    setEntries((now) => [...now, { kind: "user", text: message }, { kind: "genie", text: "", steps: [], dishes: [], ask: null }]);
    const fail = (text: string) => setEntries((now) => [...now, { kind: "error", text }]);
    const giveBack = () => setDraft((now) => now || message); // so nothing has to be typed again
    try {
      await api.chat(message, conversation, (event) => {
        if (event.type === "start") setConversation(event.conversation_id);
        else if (event.type === "text") {
          answer += event.text;
          update((e) => ({ ...e, text: e.text + event.text }));
        }
        else if (event.type === "tool_start") update((e) => ({ ...e, steps: [...e.steps, { id: event.id, name: event.name, running: true }] }));
        else if (event.type === "tool_end") {
          const { type: _, result, ...step } = event;
          if (step.ok) onResult(step.name, result);
          update((e) => {
            const next = { ...e, steps: e.steps.map((s) => (s.id === step.id ? step : s)) };
            if (!step.ok) return next;
            if (step.name === "search_restaurants") next.dishes = (result as SearchResult).results.flatMap((r) => r.dishes.slice(0, 1)).slice(0, 3);
            if (step.name === "preview_order") next.ask = (result as Preview).confirmation_id;
            if (step.name === "place_order") next.ask = (result as PlaceResult).confirmation_id;
            return next;
          });
        } else if (event.type === "error") {
          fail(event.message);
          giveBack();
          if (event.code === "CHAT_ENDED" || event.code === "CHAT_NOT_FOUND") setConversation(null);
        }
      });
    } catch (e) {
      if (e instanceof ApiError && e.status > 0) {
        fail(e.message);
        giveBack();
      } else {
        // The server may still finish this turn, and even place the order.
        fail("The connection was lost. Check your cart and orders before you try again.");
        onCutOff();
      }
    } finally {
      // Drop a reply that never started, so no empty bubble is left behind.
      setEntries((now) => now.filter((e) => e.kind !== "genie" || e.text || e.steps.length));
      setBusy(false);
      onTurnEnd();
      if (spoken) speak(answer); // answer in the way the user asked
    }
  }

  const voice = useVoice(
    setDraft,
    (said) => void send(said, true),
    setVoiceProblem,
  );

  function submit(event: FormEvent) {
    event.preventDefault();
    void send(draft);
  }

  const count = cart?.items.reduce((n, i) => n + i.quantity, 0) ?? 0;
  // Order updates can arrive at any time. They do not end the talk about the next order.
  const last = entries.findLast((e) => e.kind !== "note");
  return (
    <section className="chat" aria-label="Chat with Genie">
      <header className="chat-head">
        <div className="genie-title">
          <GenieMark size={30} />
          <div>
            <h2>Genie</h2>
            <span className="genie-status">
              <i aria-hidden="true" /> Ready to help
            </span>
          </div>
        </div>
        <div className="chat-actions">
          {canListen && (
            <button
              className="pill-toggle"
              disabled={voice.listening}
              title="The language you speak"
              onClick={voice.switchLanguage}
            >
              Voice: {voice.language === "en-IN" ? "English" : "हिन्दी"}
            </button>
          )}
          <button
            className="pill-toggle"
            disabled={busy || !entries.length}
            onClick={() => {
              hush();
              setEntries([]);
              setConversation(null);
            }}
          >
            New chat
          </button>
          <button className="icon-btn only-small" aria-label="Close" onClick={onClose}>
            <Icon.X size={18} />
          </button>
        </div>
      </header>
      <div className="log" role="log" aria-live="polite" aria-busy={busy}>
        {entries.length === 0 && (
          <div className="hello">
            <div className="hello-hero">
              <GenieMark size={46} />
              <h3>What do you feel like{me.name && `, ${me.name.split(" ")[0]}`}?</h3>
              <p className="muted">
                Tell me in your own words{canListen && ", typed or spoken"}. English, Hinglish, or Hindi all work.
              </p>
            </div>
            <div className="suggest-list">
              {suggestions().map((s) => (
                <button key={s.label} className="suggest" onClick={() => void send(s.label)}>
                  <span className="suggest-emoji" aria-hidden="true">
                    {s.icon}
                  </span>
                  <span className="suggest-copy">
                    <strong>{s.label}</strong>
                    <small>{s.hint}</small>
                  </span>
                  <Icon.ArrowRight size={15} className="suggest-arrow" />
                </button>
              ))}
            </div>
          </div>
        )}
        {entries.map((entry, i) => {
          if (entry.kind !== "genie") return <p key={i} className={`bubble ${entry.kind}`}>{entry.text}</p>;
          const live = entry === last && !busy;
          const isThinking = entry === last && busy && !entry.text && !entry.steps.some((s) => "running" in s);
          return (
            <div key={i} className="reply">
              <div className="reply-who">
                <GenieMark size={20} />
                <span>Genie</span>
              </div>
              {entry.steps.length > 0 && <Steps entry={entry} />}
              {entry.text && (
                <div className="reply-text">
                  <RichText text={entry.text} />
                </div>
              )}
              {isThinking && (
                <p className="thinking" aria-label="Thinking">
                  <i />
                  <i />
                  <i />
                </p>
              )}
              {live && entry.dishes.length > 0 && !entry.ask && (
                <ul className="dishes cards">
                  {entry.dishes.map((d) => (
                    <li key={d.id} className="dish">
                      <VegMark type={d.veg_type} />
                      <div className="dish-main">
                        <h4>{d.name}</h4>
                        <DishFacts dish={d} />
                      </div>
                      <strong className="price">{rupees(d.price)}</strong>
                      <button className="add" aria-label={`Add ${d.name}`} onClick={() => void onAdd(d)}>
                        <Icon.Plus size={13} /> Add
                      </button>
                    </li>
                  ))}
                </ul>
              )}
              {/* Only while this confirmation is the current one: any change to the cart ends it. */}
              {live && cart && entry.ask && entry.ask === pending?.confirmationId && (
                <div className="ask">
                  <div className="ask-info">
                    <span className="ask-label">
                      {pending.second ? "Second confirmation required" : "Ready to order"}
                    </span>
                    <p>
                      {pending.second
                        ? `${rupees(cart.total)} is a large order, so please confirm once more.`
                        : `${rupees(cart.total)}${cart.eta_minutes ? ` · about ${cart.eta_minutes} min` : ""}`}
                    </p>
                  </div>
                  <button className="primary" onClick={() => void send(pending.second ? "Yes, confirm the large order" : "Yes, place the order")}>
                    {pending.second ? "Yes, I am sure" : "Yes, place order"}
                  </button>
                </div>
              )}
            </div>
          );
        })}
        <div ref={end} />
      </div>
      {count > 0 && cart && (
        <button className="cartbar" onClick={onOpenCart}>
          <span className="cartbar-left">
            <Icon.Bag size={16} />
            <span>
              {count} {count === 1 ? "item" : "items"} · <strong>{rupees(cart.total)}</strong>
            </span>
          </span>
          <span className="cartbar-right">
            View cart <Icon.ArrowRight size={15} />
          </span>
        </button>
      )}
      {voiceProblem && (
        <p className="notice bad voice-alert" role="alert">
          <Icon.Alert size={16} className="notice-icon" />
          <span>{voiceProblem}</span>
        </p>
      )}
      <form className="composer" onSubmit={submit}>
        <input
          value={draft}
          maxLength={1000}
          placeholder={voice.listening ? "Listening…" : "Ask for a dish, a mood or a budget…"}
          aria-label="Message to Genie"
          readOnly={voice.listening}
          onChange={(e) => setDraft(e.target.value)}
        />
        {canListen && (
          <button
            type="button"
            className="mic"
            disabled={busy}
            aria-pressed={voice.listening}
            aria-label={voice.listening ? "Stop listening" : "Speak to Genie"}
            onClick={() => {
              setVoiceProblem("");
              voice.toggle();
            }}
          >
            <Icon.Mic size={18} />
          </button>
        )}
        <button className="primary send-btn" disabled={busy || !draft.trim()} aria-label="Send">
          <Icon.Send size={16} />
          <span className="send-label">Send</span>
        </button>
      </form>
    </section>
  );
}
