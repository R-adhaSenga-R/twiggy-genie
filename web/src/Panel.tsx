// The live panel: cart, then confirmation, then tracking.
import { useCallback, useEffect, useRef, useState } from "react";
import { api, type Cart, type Order, type OrderStatus } from "./api";
import { Icon, Issues, rupees, VegMark, words } from "./bits";

export interface Pending {
  confirmationId: string;
  second: boolean;
}

export const finished = (o: Order) => o.status === "DELIVERED" || o.status === "CANCELLED";

export const STATUS_TEXT: Record<OrderStatus, string> = {
  PLACED: "Order placed",
  ACCEPTED: "Restaurant accepted",
  PREPARING: "Being prepared",
  OUT_FOR_DELIVERY: "Out for delivery",
  DELIVERED: "Delivered",
  CANCELLED: "Cancelled",
};
const JOURNEY: OrderStatus[] = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];
const clock = (at: string) => new Date(at).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" });

function Tracking({ order, onCancel, onDismiss }: { order: Order; onCancel: () => void; onDismiss: () => void }) {
  const over = finished(order);
  const steps = order.status === "CANCELLED" ? order.history.map((h) => h.status) : JOURNEY;
  return (
    <section className={`tracking ${order.status === "CANCELLED" ? "is-cancelled" : over ? "is-delivered" : ""}`} aria-live="polite">
      <div className="tracking-head">
        <span className="tracking-badge">
          {order.status === "CANCELLED" ? "Cancelled" : over ? "Completed" : "Live order"}
        </span>
        <h2>{STATUS_TEXT[order.status]}</h2>
        <p className="tracking-meta">
          <strong>{order.restaurant}</strong> · {rupees(order.total)}
          {!over && (
            <span className="eta-inline">
              <Icon.Clock size={12} /> {order.eta_minutes} min
            </span>
          )}
        </p>
      </div>
      <ol>
        {steps.map((status) => {
          const at = order.history.find((h) => h.status === status)?.at;
          return (
            <li key={status} className={status === order.status ? "now" : at ? "past" : ""}>
              <span className="track-label">{STATUS_TEXT[status]}</span>
              {at && <time>{clock(at)}</time>}
            </li>
          );
        })}
      </ol>
      {order.can_cancel && (
        <button className="secondary" onClick={onCancel}>
          Cancel order
        </button>
      )}
      {over && (
        <button className="secondary" onClick={onDismiss}>
          Done
        </button>
      )}
    </section>
  );
}

function Orders({ latest, onTrack }: { latest: string; onTrack: (order: Order) => void }) {
  const [orders, setOrders] = useState<Order[]>([]);
  const load = useCallback(() => void api.orders().then((r) => setOrders(r.orders), () => {}), []);
  useEffect(load, [load, latest]);
  if (!orders.length) return null;
  return (
    <details className="past" onToggle={(e) => e.currentTarget.open && load()}>
      <summary>
        <span>Your orders</span>
        <span className="count-badge">{orders.length}</span>
      </summary>
      <ul>
        {orders.map((o) => (
          <li key={o.order_id}>
            <span className="past-main">
              <strong>{o.restaurant}</strong>
              <small>{o.items.map((i) => `${i.quantity} × ${i.name}`).join(", ")}</small>
              <small className="past-status">
                {STATUS_TEXT[o.status]} · {new Date(o.placed_at).toLocaleDateString("en-IN", { day: "numeric", month: "short" })}
              </small>
            </span>
            <span className="end">
              <strong>{rupees(o.total)}</strong>
              {!finished(o) && (
                <button className="small" aria-label={`Track the order from ${o.restaurant}`} onClick={() => onTrack(o)}>
                  Track
                </button>
              )}
            </span>
          </li>
        ))}
      </ul>
    </details>
  );
}

export interface PanelProps {
  address: string;
  area: string;
  cart: Cart | null;
  pending: Pending | null;
  order: Order | null;
  busy: boolean;
  onQuantity: (dishId: string, quantity: number) => void;
  onClear: () => void;
  onStopChecking: () => void;
  onReview: (newLimit?: number) => void;
  onConfirm: () => void;
  onBack: () => void;
  onProfile: () => void;
  onTrack: (order: Order) => void;
  onCancel: () => void;
  onDismiss: () => void;
  onClose: () => void;
}

export function Panel(p: PanelProps) {
  const { cart, pending, order } = p;
  const empty = !cart?.items.length;
  const blocked = cart?.blocking_issues ?? [];
  const onlyLimit = blocked.length === 1 && blocked[0]?.code === "OVER_STATED_LIMIT";

  // The button that was pressed disappears, so move the focus to the heading of what replaced it.
  // Not when Genie opens the review: the user may be typing in the chat.
  const heading = useRef<HTMLHeadingElement>(null);
  const pressed = useRef(false);
  const press = (work: () => void) => () => {
    pressed.current = true;
    work();
  };
  useEffect(() => {
    if (p.busy || !pressed.current) return;
    pressed.current = false;
    heading.current?.focus();
  }, [pending, p.busy]);

  return (
    <aside id="panel" tabIndex={-1} className="panel" aria-label="Cart and orders">
      <button className="icon-btn only-small close" aria-label="Close" onClick={p.onClose}>
        <Icon.X size={18} />
      </button>
      {order && <Tracking order={order} onCancel={p.onCancel} onDismiss={p.onDismiss} />}
      {cart && empty && !order && (
        <div className="empty-cart">
          <span className="empty-cart-icon" aria-hidden="true">
            <Icon.Bag size={28} />
          </span>
          <h2>Your cart is empty</h2>
          <p className="muted">Add a dish from the menu, or tell Genie what you feel like eating.</p>
        </div>
      )}
      {!empty && (
        <section className={`cart ${pending ? "is-review" : ""}`}>
          <div className="cart-head">
            <div>
              {pending && (
                <span className="review-badge">
                  {pending.second ? "Final check" : "Confirm order"}
                </span>
              )}
              <h2 ref={heading} tabIndex={-1}>
                {pending ? "Check your order" : "Your cart"}
              </h2>
              <p className="muted">
                {cart.restaurant?.name}
                {cart.eta_minutes && (
                  <span className="eta-inline">
                    <Icon.Clock size={12} /> {cart.eta_minutes} min
                  </span>
                )}
              </p>
            </div>
          </div>
          <ul className="cart-lines">
            {cart.items.map((item) => (
              <li key={item.dish_id}>
                <VegMark type={item.veg_type} />
                <span className="name">{item.name}</span>
                {pending ? (
                  <span className="qty">× {item.quantity}</span>
                ) : (
                  <span className="stepper">
                    <button disabled={p.busy} aria-label={`One less ${item.name}`} onClick={() => p.onQuantity(item.dish_id, item.quantity - 1)}>
                      −
                    </button>
                    <span aria-label="Quantity">{item.quantity}</span>
                    <button disabled={p.busy} aria-label={`One more ${item.name}`} onClick={() => p.onQuantity(item.dish_id, item.quantity + 1)}>
                      +
                    </button>
                  </span>
                )}
                <strong>{rupees(item.line_total)}</strong>
              </li>
            ))}
          </ul>
          <p className="total">
            <span>Total</span>
            <strong>{rupees(cart.total)}</strong>
          </p>
          <Issues items={blocked} tone="bad" />
          <Issues items={cart.warnings} tone="warn" />
          {pending ? (
            <>
              <div className="deliver-box">
                <Icon.Pin size={16} />
                <div>
                  <strong>
                    Deliver to {p.address && `${p.address}, `}
                    {p.area}
                  </strong>
                  <small>Nothing is ordered until you confirm.</small>
                </div>
              </div>
              {!p.address && (
                <p className="notice warn">
                  <Icon.Alert size={16} className="notice-icon" />
                  <span>
                    Your profile has no flat and street.{" "}
                    <button className="quiet" onClick={p.onProfile}>
                      Add your address
                    </button>
                  </span>
                </p>
              )}
              {pending.second && (
                <p className="notice warn">
                  <Icon.Alert size={16} className="notice-icon" />
                  <span>This is a large order. Please confirm once more.</span>
                </p>
              )}
              <button className="primary btn-lg" disabled={p.busy || blocked.length > 0} onClick={p.onConfirm}>
                {pending.second ? `Yes, order for ${rupees(cart.total)}` : "Place order"}
              </button>
              <button className="quiet" onClick={press(p.onBack)}>
                Change something
              </button>
            </>
          ) : (
            <>
              {onlyLimit ? (
                <button className="primary btn-lg" disabled={p.busy} onClick={press(() => p.onReview(cart.total))}>
                  Raise the limit to {rupees(cart.total)} and review
                </button>
              ) : (
                <button className="primary btn-lg" disabled={p.busy || blocked.length > 0} onClick={press(() => p.onReview())}>
                  Review order
                </button>
              )}
              <button className="quiet" disabled={p.busy} onClick={p.onClear}>
                Clear cart
              </button>
            </>
          )}
        </section>
      )}
      {cart && cart.allergens_avoided.length > 0 && (
        <section className="checked">
          <p className="shield">
            <Icon.Shield size={14} /> Checked for {cart.allergens_avoided.map(words).join(", ")}
          </p>
          {cart.chat_allergens.length > 0 && (
            <p className="muted">
              Mentioned in chat: {cart.chat_allergens.map(words).join(", ")}. This also applies to later orders.{" "}
              <button className="quiet" disabled={p.busy} onClick={p.onStopChecking}>
                Stop checking
              </button>
            </p>
          )}
        </section>
      )}
      <Orders latest={order ? `${order.order_id} ${order.status}` : ""} onTrack={p.onTrack} />
    </aside>
  );
}
