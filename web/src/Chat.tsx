// The fixed chat window with Genie.
import { type FormEvent, useEffect, useRef, useState } from "react";
import { api, ApiError, type Cart, type Dish, type Me, type PlaceResult, type Preview, type SearchResult, type Step } from "./api";
import { DishFacts, RichText, rupees, VegMark } from "./bits";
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

function suggestions(): string[] {
  const hour = new Date().getHours();
  const meal =
    hour < 5 ? "Something quick for a late night"
    : hour < 11 ? "Idli or dosa for breakfast"
    : hour < 16 ? "A filling lunch under ₹300"
    : hour < 19 ? "Chaat for an evening snack"
    : "A good dinner under ₹350";
  return [meal, "Something spicy in 30 minutes", "Surprise me under ₹200"];
}

function Steps({ entry }: { entry: GenieEntry }) {
  return (
    <ul className="steps">
      {entry.steps.map((step) =>
        "running" in step ? (
          <li key={step.id} className="running">
            {RUNNING[step.name] ?? "Working"}…
          </li>
        ) : (
          <li key={step.id} className={step.ok ? "ok" : "refused"}>
            <details>
              <summary>{step.summary}</summary>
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
      <header>
        <h2>Genie</h2>
        {canListen && (
          <button className="quiet" disabled={voice.listening} title="The language you speak" onClick={voice.switchLanguage}>
            Voice: {voice.language === "en-IN" ? "English" : "हिन्दी"}
          </button>
        )}
        <button className="quiet" disabled={busy || !entries.length} onClick={() => { hush(); setEntries([]); setConversation(null); }}>
          New chat
        </button>
        <button className="quiet only-small" onClick={onClose}>
          Close
        </button>
      </header>
      <div className="log" role="log" aria-live="polite" aria-busy={busy}>
        {entries.length === 0 && (
          <div className="hello">
            <h3>What do you feel like{me.name && `, ${me.name.split(" ")[0]}`}?</h3>
            <p>Tell me in your own words{canListen && ", typed or spoken"}. Hinglish is fine too.</p>
            {suggestions().map((s) => (
              <button key={s} className="suggest" onClick={() => void send(s)}>
                {s}
              </button>
            ))}
          </div>
        )}
        {entries.map((entry, i) => {
          if (entry.kind !== "genie") return <p key={i} className={`bubble ${entry.kind}`}>{entry.text}</p>;
          const live = entry === last && !busy;
          return (
            <div key={i} className="reply">
              {entry.steps.length > 0 && <Steps entry={entry} />}
              {entry.text && <RichText text={entry.text} />}
              {entry === last && busy && !entry.text && !entry.steps.some((s) => "running" in s) && <p className="thinking">Thinking…</p>}
              {live && entry.dishes.length > 0 && !entry.ask && (
                <ul className="dishes cards">
                  {entry.dishes.map((d) => (
                    <li key={d.id} className="dish">
                      <VegMark type={d.veg_type} />
                      <div>
                        <h4>{d.name}</h4>
                        <DishFacts dish={d} />
                      </div>
                      <strong className="price">{rupees(d.price)}</strong>
                      <button className="add" aria-label={`Add ${d.name}`} onClick={() => void onAdd(d)}>
                        Add
                      </button>
                    </li>
                  ))}
                </ul>
              )}
              {/* Only while this confirmation is the current one: any change to the cart ends it. */}
              {live && cart && entry.ask && entry.ask === pending?.confirmationId && (
                <div className="ask">
                  <p>
                    {pending.second
                      ? `${rupees(cart.total)} is a large order, so please confirm once more.`
                      : `${rupees(cart.total)}${cart.eta_minutes ? `, about ${cart.eta_minutes} min` : ""}`}
                  </p>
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
          <span>
            {count} {count === 1 ? "item" : "items"} · {rupees(cart.total)}
          </span>
          <span>View cart</span>
        </button>
      )}
      {voiceProblem && <p className="notice bad" role="alert">{voiceProblem}</p>}
      <form onSubmit={submit}>
        <input value={draft} maxLength={1000} placeholder={voice.listening ? "Listening…" : "Ask for a dish, a mood or a budget"} aria-label="Message to Genie" readOnly={voice.listening} onChange={(e) => setDraft(e.target.value)} />
        {canListen && (
          <button type="button" className="mic" disabled={busy} aria-pressed={voice.listening} aria-label={voice.listening ? "Stop listening" : "Speak to Genie"} onClick={() => { setVoiceProblem(""); voice.toggle(); }}>
            <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
              <rect x="9" y="3" width="6" height="11" rx="3" />
              <path d="M5 11a7 7 0 0 0 14 0M12 18v3" />
            </svg>
          </button>
        )}
        <button className="primary" disabled={busy || !draft.trim()}>
          Send
        </button>
      </form>
    </section>
  );
}
