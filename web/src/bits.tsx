// Small shared pieces.
import { Fragment, type ReactNode, useEffect, useRef } from "react";
import type { Dish, Issue } from "./api";

export const rupees = (n: number) => `₹${n.toLocaleString("en-IN")}`;
export const words = (s: string) => s.replaceAll("_", " ").toLowerCase();
export const DIET_LABEL = { veg: "Veg", jain: "Jain", eggetarian: "Eggetarian", nonveg: "Non-veg" };

const VEG_LABEL = { veg: "Vegetarian", egg: "Contains egg", nonveg: "Non-vegetarian" };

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
      <span>★ {dish.rating}</span>
      {dish.eta_minutes !== null && <span>{dish.eta_minutes} min</span>}
      <Spice level={dish.spice_level} />
      {dish.allergens.length > 0 && <span className="contains">Contains {dish.allergens.map(words).join(", ")}</span>}
    </p>
  );
}

export function Issues({ items, tone }: { items: Issue[]; tone: "bad" | "warn" }) {
  return items.map((issue) => (
    <p key={issue.code + issue.message} className={`notice ${tone}`}>
      {issue.message}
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

export function Dialog({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    ref.current?.showModal();
  }, []);
  return (
    <dialog ref={ref} onClose={onClose} aria-label={title}>
      <header>
        <h2>{title}</h2>
        <button className="quiet" onClick={() => ref.current?.close()}>
          Close
        </button>
      </header>
      {children}
    </dialog>
  );
}
