// Restaurant list, filters and menus.
import { useDeferredValue, useEffect, useRef, useState } from "react";
import { api, type Dish, type Me, type Menu, type MenuDish, type SearchResult } from "./api";
import {
  CUISINE_META,
  CuisineArt,
  cuisineSlug,
  DishFacts,
  Icon,
  priceBand,
  rupees,
  useBackToClose,
  VegMark,
  words,
} from "./bits";

const CUISINES = ["South Indian", "North Indian", "Biryani", "Chinese", "Street Food", "Seafood", "Healthy", "Desserts"];
const QUICK = [
  { key: "fast", label: "Under 30 min", params: { max_eta_minutes: 30 } },
  { key: "cheap", label: "Under ₹200", params: { max_price: 200 } },
  { key: "top", label: "Rated 4+", params: { min_rating: 4 } },
  { key: "hot", label: "Spicy", params: { min_spice: 3 } },
];

type Add = (dish: Dish) => Promise<void>;

function greeting(): { label: string; sub: string } {
  const hour = new Date().getHours();
  if (hour < 5) return { label: "Late-night cravings", sub: "Open kitchens ready to deliver right now" };
  if (hour < 11) return { label: "Good morning", sub: "Fresh breakfasts, crisp dosas & warm picks nearby" };
  if (hour < 16) return { label: "Lunch time", sub: "Wholesome meals & fast bowls tailored to your diet" };
  if (hour < 19) return { label: "Evening bites", sub: "Tangy chaats, light snacks & sweet pairings" };
  return { label: "Dinner plans", sub: "Cozy curries, biryani & safe favourites delivered warm" };
}

function DishRow({ dish, onAdd }: { dish: Dish | MenuDish; onAdd: Add }) {
  const [busy, setBusy] = useState(false);
  const blocked = "can_order" in dish && !dish.can_order ? dish.blocked_reason : null;
  return (
    <li className={blocked ? "dish blocked" : "dish"}>
      <VegMark type={dish.veg_type} />
      <div className="dish-main">
        <h4>{dish.name}</h4>
        {blocked ? <p className="facts blocked-text">{blocked}</p> : <DishFacts dish={dish} />}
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
          <Icon.Plus size={14} /> {busy ? "Adding" : "Add"}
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
    <section className="menu-page">
      <button className="back-pill" onClick={onBack}>
        <Icon.ArrowLeft size={16} /> All restaurants
      </button>
      {error && (
        <p className="notice bad">
          <Icon.Alert size={16} className="notice-icon" />
          <span>{error}</span>
        </p>
      )}
      {menu && (
        <>
          <div className={`menu-hero c-${cuisineSlug(menu.restaurant.cuisine)}`}>
            <CuisineArt cuisine={menu.restaurant.cuisine} large />
            <div className="menu-hero-body">
              <span className="cuisine-kicker">{menu.restaurant.cuisine}</span>
              <h1 ref={heading} tabIndex={-1}>
                {name}
              </h1>
              <div className="menu-meta">
                <span className="rating-pill">
                  <Icon.Star size={13} /> {menu.restaurant.rating}
                </span>
                <span className="meta-pill">{priceBand(menu.restaurant.price_band)}</span>
                <span className="meta-pill">
                  <Icon.Clock size={13} /> {menu.restaurant.open_hours}
                </span>
                <span className="meta-pill">
                  {safe.length} safe {safe.length === 1 ? "dish" : "dishes"}
                </span>
              </div>
            </div>
          </div>
          <ul className="dishes menu">
            {safe.map((d) => (
              <DishRow key={d.id} dish={d} onAdd={onAdd} />
            ))}
          </ul>
          {blocked.length > 0 && (
            <details className="blocked-list">
              <summary>
                <Icon.Shield size={15} /> {blocked.length} dishes blocked for your diet &amp; allergies
              </summary>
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
  const placeName = me.area === "City centre" ? me.city : me.area;
  const greet = greeting();
  const hasFilters = Boolean(text || cuisine || quick.length);
  const firstName = me.name ? me.name.split(" ")[0] : "";

  return (
    <section className="storefront">
      <div className="hero-banner">
        <div className="hero-orb" aria-hidden="true" />
        <span className="hero-eyebrow">
          <Icon.Pin size={13} /> Open near {placeName}
        </span>
        <h1 ref={heading} tabIndex={-1}>
          {greet.label}
          {firstName && `, ${firstName}`}
        </h1>
        <p className="hero-sub">{greet.sub}</p>
        <div className="search-wrap">
          <Icon.Search size={18} className="search-icon" />
          <input
            type="search"
            placeholder="Search biryani, dosa, paneer, or a restaurant…"
            aria-label="Search dishes or restaurants"
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
          {text && (
            <button type="button" className="clear-search" aria-label="Clear search" onClick={() => setText("")}>
              <Icon.X size={15} />
            </button>
          )}
        </div>
      </div>

      <div className="filter-bar">
        <div className="cuisine-strip" role="group" aria-label="Cuisine">
          <button
            type="button"
            className={`cuisine-chip ${cuisine === "" ? "active" : ""}`}
            aria-pressed={cuisine === ""}
            onClick={() => setCuisine("")}
          >
            <span aria-hidden="true">✨</span> All
          </button>
          {CUISINES.map((c) => {
            const meta = CUISINE_META[c];
            const active = cuisine === c;
            return (
              <button
                key={c}
                type="button"
                className={`cuisine-chip ${active ? "active" : ""}`}
                aria-pressed={active}
                onClick={() => setCuisine(active ? "" : c)}
              >
                <span aria-hidden="true">{meta?.emoji}</span> {c}
              </button>
            );
          })}
        </div>

        <div className="quick">
          {QUICK.map((q) => (
            <button
              key={q.key}
              className="chip"
              aria-pressed={quick.includes(q.key)}
              onClick={() => setQuick(quick.includes(q.key) ? quick.filter((k) => k !== q.key) : [...quick, q.key])}
            >
              {q.key === "hot" && <Icon.Flame size={14} />}
              {q.key === "fast" && <Icon.Clock size={14} />}
              {q.key === "top" && <Icon.Star size={12} />}
              {q.label}
            </button>
          ))}
          {hasFilters && (
            <button
              type="button"
              className="quiet reset-filters"
              onClick={() => {
                setText("");
                setCuisine("");
                setQuick([]);
              }}
            >
              Reset all
            </button>
          )}
        </div>
      </div>

      {error && (
        <p className="notice bad">
          <Icon.Alert size={16} className="notice-icon" />
          <span>{error}</span>
        </p>
      )}

      {hidden && hidden.allergen + hidden.diet > 0 && (
        <p className="safety-strip">
          <Icon.Shield size={15} />
          <span>
            <strong>{hidden.allergen + hidden.diet} dishes hidden</strong> to match your profile
            {hidden.allergens_involved.length > 0 && ` (${hidden.allergens_involved.map(words).join(", ")})`}
          </span>
        </p>
      )}

      {result && result.results.length === 0 && (
        <div className="empty-card">
          <span className="empty-emoji" aria-hidden="true">
            🍲
          </span>
          <h3>Nothing matches yet</h3>
          <p className="muted">Try removing a filter, or ask Genie for something close that fits your diet.</p>
          {hasFilters && (
            <button
              type="button"
              className="secondary"
              onClick={() => {
                setText("");
                setCuisine("");
                setQuick([]);
              }}
            >
              Clear filters
            </button>
          )}
        </div>
      )}

      <div className="restaurants">
        {result?.results.map(({ restaurant: r, dishes }) => {
          const bestEta = Math.min(...dishes.map((d) => d.eta_minutes ?? 99));
          return (
            <article key={r.id} className="rest-card">
              <div className={`rest-banner c-${cuisineSlug(r.cuisine)}`}>
                <CuisineArt cuisine={r.cuisine} />
                <span className="rating-pill">
                  <Icon.Star size={12} /> {r.rating}
                </span>
                <div className="rest-banner-meta">
                  <span className="cuisine-tag">{r.cuisine}</span>
                  <span className="eta-pill">
                    <Icon.Clock size={12} /> {bestEta} min
                  </span>
                </div>
              </div>
              <div className="rest-body">
                <header className="rest-head">
                  <h3>{r.name}</h3>
                  <span className="price-band" aria-label={`Price level ${r.price_band} of 4`}>
                    {priceBand(r.price_band)}
                  </span>
                </header>
                <ul className="dishes">
                  {dishes.map((d) => (
                    <DishRow key={d.id} dish={d} onAdd={onAdd} />
                  ))}
                </ul>
                <button className="menu-cta" onClick={() => setOpen(r.id)}>
                  <span>See full menu</span>
                  <Icon.ArrowRight size={15} />
                </button>
              </div>
            </article>
          );
        })}
      </div>
    </section>
  );
}
