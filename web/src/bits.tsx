// Small shared pieces: typography helpers, icons, brand marks and cuisine artwork.
import { Fragment, type ReactNode, useEffect, useLayoutEffect, useRef } from "react";
import type { Dish, Issue } from "./api";

export const rupees = (n: number) => `₹${n.toLocaleString("en-IN")}`;
export const words = (s: string) => s.replaceAll("_", " ").toLowerCase();
export const DIET_LABEL = { veg: "Veg", jain: "Jain", eggetarian: "Eggetarian", nonveg: "Non-veg" };
export const priceBand = (band: number) => "₹".repeat(Math.max(1, Math.min(4, band)));

const VEG_LABEL = { veg: "Vegetarian", egg: "Contains egg", nonveg: "Non-vegetarian" };

/** Compact crisp SVG icons (24x24 viewBox, stroke-based). */
type IconProps = { size?: number; className?: string };
function Svg({ size = 18, className, children }: IconProps & { children: ReactNode }) {
  return (
    <svg
      viewBox="0 0 24 24"
      width={size}
      height={size}
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={className}
    >
      {children}
    </svg>
  );
}

export const Icon = {
  Search: (p: IconProps) => (
    <Svg {...p}>
      <circle cx="11" cy="11" r="7" />
      <path d="m20 20-3.5-3.5" />
    </Svg>
  ),
  Pin: (p: IconProps) => (
    <Svg {...p}>
      <path d="M20 10c0 6-8 12-8 12s-8-6-8-12a8 8 0 0 1 16 0Z" />
      <circle cx="12" cy="10" r="3" />
    </Svg>
  ),
  Shield: (p: IconProps) => (
    <Svg {...p}>
      <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10Z" />
      <path d="m9 12 2 2 4-4" />
    </Svg>
  ),
  Clock: (p: IconProps) => (
    <Svg {...p}>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 7v5l3 2" />
    </Svg>
  ),
  Star: (p: IconProps) => (
    <svg
      viewBox="0 0 24 24"
      width={p.size ?? 14}
      height={p.size ?? 14}
      fill="currentColor"
      aria-hidden="true"
      className={p.className}
    >
      <path d="m12 2.5 2.9 5.9 6.5.95-4.7 4.58 1.1 6.47L12 17.35 6.2 20.4l1.1-6.47-4.7-4.58 6.5-.95L12 2.5Z" />
    </svg>
  ),
  Sparkle: (p: IconProps) => (
    <svg
      viewBox="0 0 24 24"
      width={p.size ?? 16}
      height={p.size ?? 16}
      fill="currentColor"
      aria-hidden="true"
      className={p.className}
    >
      <path d="M12 2c.6 5 2 6.4 7 7-5 .6-6.4 2-7 7-.6-5-2-6.4-7-7 5-.6 6.4-2 7-7Z" />
      <path d="M19 15c.25 2 .75 2.5 2.75 2.75-2 .25-2.5.75-2.75 2.75-.25-2-.75-2.5-2.75-2.75 2-.25 2.5-.75 2.75-2.75Z" opacity=".75" />
    </svg>
  ),
  Send: (p: IconProps) => (
    <Svg {...p}>
      <path d="m5 12 14-7-7 14-1.5-5.5L5 12Z" />
    </Svg>
  ),
  Bag: (p: IconProps) => (
    <Svg {...p}>
      <path d="M6 8h12l1.2 12a1 1 0 0 1-1 1.1H5.8a1 1 0 0 1-1-1.1L6 8Z" />
      <path d="M9 8V6a3 3 0 0 1 6 0v2" />
    </Svg>
  ),
  Check: (p: IconProps) => (
    <Svg {...p}>
      <path d="m5 12 5 5 9-9" />
    </Svg>
  ),
  ArrowLeft: (p: IconProps) => (
    <Svg {...p}>
      <path d="m15 18-6-6 6-6" />
    </Svg>
  ),
  ArrowRight: (p: IconProps) => (
    <Svg {...p}>
      <path d="m9 18 6-6-6-6" />
    </Svg>
  ),
  Plus: (p: IconProps) => (
    <Svg {...p}>
      <path d="M12 5v14M5 12h14" />
    </Svg>
  ),
  Key: (p: IconProps) => (
    <Svg {...p}>
      <circle cx="8" cy="15" r="4" />
      <path d="m10.8 12.2 8.2-8.2M16 7l3 3" />
    </Svg>
  ),
  Copy: (p: IconProps) => (
    <Svg {...p}>
      <rect x="9" y="9" width="11" height="11" rx="2" />
      <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
    </Svg>
  ),
  Mic: (p: IconProps) => (
    <Svg {...p}>
      <rect x="9" y="3" width="6" height="11" rx="3" />
      <path d="M5 11a7 7 0 0 0 14 0M12 18v3" />
    </Svg>
  ),
  LogOut: (p: IconProps) => (
    <Svg {...p}>
      <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9" />
    </Svg>
  ),
  Flame: (p: IconProps) => (
    <Svg {...p}>
      <path d="M12 3s4 3.5 4 8a4 4 0 0 1-8 0c0-1.5.5-2.5 1.2-3.4.3 1.2 1 1.9 2 1.9C11.4 7.5 12 5.4 12 3Z" />
      <path d="M12 21a7 7 0 0 0 7-7c0-4-2.5-7.5-7-11-4.5 3.5-7 7-7 11a7 7 0 0 0 7 7Z" opacity=".4" />
    </Svg>
  ),
  User: (p: IconProps) => (
    <Svg {...p}>
      <circle cx="12" cy="8" r="4" />
      <path d="M4 20a8 8 0 0 1 16 0" />
    </Svg>
  ),
  Alert: (p: IconProps) => (
    <Svg {...p}>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 8v4M12 16h.01" />
    </Svg>
  ),
  X: (p: IconProps) => (
    <Svg {...p}>
      <path d="m18 6-12 12M6 6l12 12" />
    </Svg>
  ),
};

/** Brand mark paired with wordmark. */
export function BrandLogo({ inverted = false }: { inverted?: boolean }) {
  return (
    <span className={`brand ${inverted ? "inverted" : ""}`}>
      <svg viewBox="0 0 36 36" width="30" height="30" aria-hidden="true" className="brand-mark">
        <defs>
          <linearGradient id={inverted ? "tw-inv" : "tw-grad"} x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor={inverted ? "#ffffff" : "#f07c1d"} />
            <stop offset="100%" stopColor={inverted ? "#ffe8cf" : "#b84304"} />
          </linearGradient>
        </defs>
        <rect width="36" height="36" rx="11" fill={`url(#${inverted ? "tw-inv" : "tw-grad"})`} />
        <path
          d="M9.5 11.5h17M18 11.5V26"
          stroke={inverted ? "#b84304" : "#ffffff"}
          strokeWidth="3.8"
          strokeLinecap="round"
        />
        <path
          d="M18 20.5c4.6 0 6.8-2.4 7.3-5.8"
          stroke={inverted ? "#e26710" : "#fde3c3"}
          strokeWidth="2.4"
          fill="none"
          strokeLinecap="round"
        />
        <circle cx="26.5" cy="10.5" r="2" fill={inverted ? "#e26710" : "#ffe7a8"} />
      </svg>
      <span className="logo">twiggy</span>
    </span>
  );
}

/** Genie avatar emblem. */
export function GenieMark({ size = 28 }: { size?: number }) {
  return (
    <span className="genie-mark" style={{ width: size, height: size }} aria-hidden="true">
      <Icon.Sparkle size={Math.round(size * 0.56)} />
    </span>
  );
}

/** Palette and subtle decorative motif per cuisine. */
export const CUISINE_META: Record<string, { slug: string; emoji: string; tagline: string }> = {
  "South Indian": { slug: "south", emoji: "🥞", tagline: "Crisp dosas & filter kaapi" },
  "North Indian": { slug: "north", emoji: "🍛", tagline: "Rich curries & warm tandoor" },
  Biryani: { slug: "biryani", emoji: "🍚", tagline: "Slow-cooked aromatic pots" },
  Chinese: { slug: "chinese", emoji: "🍜", tagline: "Wok-tossed noodles & bowls" },
  "Street Food": { slug: "street", emoji: "🥟", tagline: "Tangy chaats & bold crunch" },
  Seafood: { slug: "seafood", emoji: "🦐", tagline: "Coastal spices & fresh catch" },
  Healthy: { slug: "healthy", emoji: "🥗", tagline: "Light, bright & nourishing" },
  Desserts: { slug: "desserts", emoji: "🍮", tagline: "Sweet mithai & warm treats" },
};

export function cuisineSlug(cuisine: string) {
  return CUISINE_META[cuisine]?.slug ?? "default";
}

/** Decorative geometric illustration badge used on restaurant cards and menu heroes. */
export function CuisineArt({ cuisine, large = false }: { cuisine: string; large?: boolean }) {
  const meta = CUISINE_META[cuisine];
  return (
    <div className={`cuisine-art c-${cuisineSlug(cuisine)} ${large ? "large" : ""}`} aria-hidden="true">
      <svg className="cuisine-pattern" viewBox="0 0 220 90" preserveAspectRatio="xMidYMid slice">
        <circle cx="195" cy="18" r="46" fill="currentColor" opacity="0.14" />
        <circle cx="165" cy="78" r="28" fill="currentColor" opacity="0.10" />
        <path d="M-10 72 Q 55 32 130 68 T 240 42" fill="none" stroke="currentColor" strokeWidth="1.5" opacity="0.18" />
        <circle cx="28" cy="22" r="3" fill="currentColor" opacity="0.22" />
        <circle cx="118" cy="18" r="2" fill="currentColor" opacity="0.22" />
      </svg>
      <span className="cuisine-badge-icon">{meta?.emoji ?? "🍽️"}</span>
    </div>
  );
}

/** The square-and-dot mark used on Indian food labels. */
export function VegMark({ type }: { type: Dish["veg_type"] }) {
  return <span className={`vegmark ${type}`} role="img" aria-label={VEG_LABEL[type]} title={VEG_LABEL[type]} />;
}

export function Spice({ level }: { level: number }) {
  if (!level) return null;
  return (
    <span className="spice" role="img" aria-label={`Spice level ${level} of 5`} title={`Spice level ${level} of 5`}>
      {[1, 2, 3, 4, 5].map((n) => (
        <i key={n} className={n <= level ? "on" : ""} />
      ))}
    </span>
  );
}

export function DishFacts({ dish }: { dish: Dish }) {
  return (
    <p className="facts">
      <span className="fact-rating">
        <Icon.Star size={12} /> {dish.rating}
      </span>
      {dish.eta_minutes !== null && (
        <span className="fact-eta">
          <Icon.Clock size={12} /> {dish.eta_minutes} min
        </span>
      )}
      {dish.jain_friendly && <span className="jain-pill">Jain</span>}
      <Spice level={dish.spice_level} />
      {dish.allergens.length > 0 && <span className="contains">Contains {dish.allergens.map(words).join(", ")}</span>}
    </p>
  );
}

export function Issues({ items, tone }: { items: Issue[]; tone: "bad" | "warn" }) {
  return items.map((issue) => (
    <p key={issue.code + issue.message} className={`notice ${tone}`}>
      <Icon.Alert size={16} className="notice-icon" />
      <span>{issue.message}</span>
    </p>
  ));
}

function bold(line: string): ReactNode {
  return line.split(/\*\*(.+?)\*\*/g).map((part, i) => (i % 2 ? <strong key={i}>{part}</strong> : <Fragment key={i}>{part}</Fragment>));
}

/** Shows paragraphs, bullets and bold only. Everything else stays plain text. */
export function RichText({ text }: { text: string }) {
  return text
    .split(/\n{2,}/)
    .filter((block) => block.trim())
    .map((block, i) => {
      const lines = block.split("\n").filter((line) => line.trim());
      const bullet = /^\s*(?:[-*•]|\d+\.)\s+/;
      const groups: { list: boolean; lines: string[] }[] = [];
      for (const line of lines) {
        const list = bullet.test(line);
        const last = groups.at(-1);
        if (last?.list === list) last.lines.push(line.replace(bullet, ""));
        else groups.push({ list, lines: [line.replace(bullet, "")] });
      }
      return (
        <Fragment key={i}>
          {groups.map((group, j) =>
            group.list ? (
              <ul key={j}>
                {group.lines.map((line, k) => (
                  <li key={k}>{bold(line)}</li>
                ))}
              </ul>
            ) : (
              <p key={j}>{bold(group.lines.join("\n"))}</p>
            ),
          )}
        </Fragment>
      );
    });
}

const layer = () => (history.state as { layer?: number } | null)?.layer ?? 0;

/** The Back button closes what was opened last, instead of leaving the site. */
export function useBackToClose(open: boolean, close: () => void) {
  const latest = useRef(close);
  const leaving = useRef(0);
  useEffect(() => {
    latest.current = close;
  });
  useEffect(() => {
    if (!open) return;
    if (leaving.current) {
      clearTimeout(leaving.current); // opened again at once, so the history entry is still there
      leaving.current = 0;
    } else history.pushState({ layer: layer() + 1 }, "");
    const mine = layer();
    const onBack = () => layer() < mine && latest.current();
    addEventListener("popstate", onBack);
    return () => {
      removeEventListener("popstate", onBack);
      // Closed with a button: remove the history entry as well.
      leaving.current = window.setTimeout(() => {
        leaving.current = 0;
        if (layer() >= mine) history.back();
      });
    };
  }, [open]);
}

export function Dialog({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    return () => dialog.close(); // gives the focus back to the button that opened it
  }, []);
  useBackToClose(true, () => ref.current?.close());
  return (
    <dialog ref={ref} onClose={() => !ref.current?.open && onClose()} aria-label={title}>
      <header>
        <h2>{title}</h2>
        <button className="icon-btn" aria-label="Close" onClick={() => ref.current?.close()}>
          <Icon.X size={18} />
        </button>
      </header>
      {children}
    </dialog>
  );
}
