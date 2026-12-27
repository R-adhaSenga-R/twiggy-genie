// Restaurant list, filters and menus.
import { useDeferredValue, useEffect, useRef, useState } from "react";
import { api, type Dish, type Me, type Menu, type MenuDish, type SearchResult } from "./api";
import { DishFacts, rupees, useBackToClose, VegMark, words } from "./bits";

const CUISINES = ["South Indian", "North Indian", "Biryani", "Chinese", "Street Food", "Seafood", "Healthy", "Desserts"];
const QUICK = [
  { key: "fast", label: "Under 30 min", params: { max_eta_minutes: 30 } },
  { key: "cheap", label: "Under ₹200", params: { max_price: 200 } },
  { key: "top", label: "Rated 4+", params: { min_rating: 4 } },
  { key: "hot", label: "Spicy", params: { min_spice: 3 } },
];

type Add = (dish: Dish) => Promise<void>;

function DishRow({ dish, onAdd }: { dish: Dish | MenuDish; onAdd: Add }) {
  const [busy, setBusy] = useState(false);
  const blocked = "can_order" in dish && !dish.can_order ? dish.blocked_reason : null;
  return (
    <li className={blocked ? "dish blocked" : "dish"}>
      <VegMark type={dish.veg_type} />
      <div>
        <h4>{dish.name}</h4>
        {blocked ? <p className="facts">{blocked}</p> : <DishFacts dish={dish} />}
      </div>
      <strong className="price">{rupees(dish.price)}</strong>
      {!blocked && (
        <button
          className="add"
          disabled={busy}
          aria-label={`Add ${dish.name}, ${rupees(dish.price)}`}
          onClick={() => {
            setBusy(true);
            void onAdd(dish).finally(() => setBusy(false));
          }}
        >
          Add
        </button>
      )}
    </li>
  );
}

function MenuView({ id, me, avoided, onBack, onAdd }: { id: string; me: Me; avoided: string; onBack: () => void; onAdd: Add }) {
  const [menu, setMenu] = useState<Menu | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api.menu(id).then(setMenu, (e: Error) => setError(e.message));
  }, [id, me, avoided]);
  const name = menu?.restaurant.name;
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), [name]); // the button that opened the menu is gone
  const safe = menu?.dishes.filter((d) => d.can_order) ?? [];
  const blocked = menu?.dishes.filter((d) => !d.can_order) ?? [];
  return (
    <section>
      <button className="quiet back" onClick={onBack}>
        ← All restaurants
      </button>
      {error && <p className="notice bad">{error}</p>}
      {menu && (
        <>
          <h1 ref={heading} tabIndex={-1}>
            {name}
          </h1>
          <p className="muted">
            {menu.restaurant.cuisine} · ★ {menu.restaurant.rating} · Hours {menu.restaurant.open_hours}
          </p>
          <ul className="dishes menu">
            {safe.map((d) => (
              <DishRow key={d.id} dish={d} onAdd={onAdd} />
            ))}
          </ul>
          {blocked.length > 0 && (
            <details className="blocked-list">
              <summary>{blocked.length} dishes are blocked for you</summary>
              <ul className="dishes menu">
                {blocked.map((d) => (
                  <DishRow key={d.id} dish={d} onAdd={onAdd} />
                ))}
              </ul>
            </details>
          )}
        </>
      )}
    </section>
  );
}

/** `avoided` lists the allergies in force. It changes when the user tells Genie about one. */
export function Storefront({ me, avoided, onAdd }: { me: Me; avoided: string; onAdd: Add }) {
  const [text, setText] = useState("");
  const [cuisine, setCuisine] = useState("");
  const [quick, setQuick] = useState<string[]>([]);
  const [result, setResult] = useState<SearchResult | null>(null);
  const [error, setError] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const query = useDeferredValue(text.trim());

  useEffect(() => {
    const controller = new AbortController();
    const timer = setTimeout(() => {
      const extra = Object.assign({}, ...QUICK.filter((q) => quick.includes(q.key)).map((q) => q.params));
      api.search({ query, cuisine, ...extra }, controller.signal).then(
        (found) => {
          setResult(found);
          setError("");
        },
        (e: Error) => e.name !== "AbortError" && setError(e.message),
      );
    }, 200);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [query, cuisine, quick, me, avoided]);

  const heading = useRef<HTMLHeadingElement>(null);
  const back = () => {
    setOpen(null);
    requestAnimationFrame(() => heading.current?.focus());
  };
  useBackToClose(open !== null, back);
  if (open) return <MenuView id={open} me={me} avoided={avoided} onBack={back} onAdd={onAdd} />;

  const hidden = result?.hidden;
  return (
    <section>
      <h1 ref={heading} tabIndex={-1}>Open near {me.area === "City centre" ? me.city : me.area}</h1>
      <div className="filters">
        <input type="search" placeholder="Search dishes or restaurants" aria-label="Search dishes or restaurants" value={text} onChange={(e) => setText(e.target.value)} />
        <select aria-label="Cuisine" value={cuisine} onChange={(e) => setCuisine(e.target.value)}>
          <option value="">All cuisines</option>
          {CUISINES.map((c) => (
            <option key={c}>{c}</option>
          ))}
        </select>
        <div className="quick">
          {QUICK.map((q) => (
            <button
              key={q.key}
              className="chip"
              aria-pressed={quick.includes(q.key)}
              onClick={() => setQuick(quick.includes(q.key) ? quick.filter((k) => k !== q.key) : [...quick, q.key])}
            >
              {q.label}
            </button>
          ))}
        </div>
      </div>
      {error && <p className="notice bad">{error}</p>}
      {hidden && hidden.allergen + hidden.diet > 0 && (
        <p className="shield">
          {hidden.allergen + hidden.diet} dishes hidden to match your profile
          {hidden.allergens_involved.length > 0 && ` (${hidden.allergens_involved.map(words).join(", ")})`}
        </p>
      )}
      {result && result.results.length === 0 && (
        <div className="empty">
          <h3>Nothing matches yet</h3>
          <p>Remove a filter, or ask Genie for something close.</p>
        </div>
      )}
      <div className="restaurants">
        {result?.results.map(({ restaurant: r, dishes }) => (
          <article key={r.id}>
            <header>
              <div>
                <h3>{r.name}</h3>
                <p className="muted">
                  {r.cuisine} · from {Math.min(...dishes.map((d) => d.eta_minutes ?? 99))} min
                </p>
              </div>
              <span className="rating">★ {r.rating}</span>
            </header>
            <ul className="dishes">
              {dishes.map((d) => (
                <DishRow key={d.id} dish={d} onAdd={onAdd} />
              ))}
            </ul>
            <button className="quiet" onClick={() => setOpen(r.id)}>
              See full menu
            </button>
          </article>
        ))}
      </div>
    </section>
  );
}
