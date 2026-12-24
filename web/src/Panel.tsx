// The live panel: cart, then confirmation, then tracking.
import { useEffect, useState } from "react";
import { api, type Cart, type Order, type OrderStatus } from "./api";
import { Issues, rupees, VegMark, words } from "./bits";

export interface Pending {
  confirmationId: string;
  deliverTo: string;
  second: boolean;
}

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
  const over = order.status === "DELIVERED" || order.status === "CANCELLED";
  const steps = order.status === "CANCELLED" ? order.history.map((h) => h.status) : JOURNEY;
  return (
    <section className="tracking" aria-live="polite">
      <h2>{STATUS_TEXT[order.status]}</h2>
      <p className="muted">
        {order.restaurant} · {rupees(order.total)}
        {!over && ` · about ${order.eta_minutes} min`}
      </p>
      <ol>
        {steps.map((status) => {
          const at = order.history.find((h) => h.status === status)?.at;
          return (
            <li key={status} className={status === order.status ? "now" : at ? "past" : ""}>
              {STATUS_TEXT[status]} {at && <time>{clock(at)}</time>}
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

function PastOrders({ latest }: { latest: string | undefined }) {
  const [orders, setOrders] = useState<Order[]>([]);
  useEffect(() => {
    api.orders().then((r) => setOrders(r.orders), () => {});
  }, [latest]);
  if (!orders.length) return null;
  return (
    <details className="past">
      <summary>Past orders</summary>
      <ul>
        {orders.map((o) => (
          <li key={o.order_id}>
            <span>
              {o.restaurant}
              <small>{o.items.map((i) => `${i.quantity} × ${i.name}`).join(", ")}</small>
            </span>
            <strong>{rupees(o.total)}</strong>
          </li>
        ))}
      </ul>
    </details>
  );
}

export interface PanelProps {
  cart: Cart | null;
  pending: Pending | null;
  order: Order | null;
  busy: boolean;
  onQuantity: (dishId: string, quantity: number) => void;
  onClear: () => void;
  onReview: () => void;
  onConfirm: () => void;
  onBack: () => void;
  onCancel: () => void;
  onDismiss: () => void;
  onClose: () => void;
}

export function Panel(p: PanelProps) {
  const { cart, pending, order } = p;
  const empty = !cart?.items.length;
  return (
    <aside id="panel" tabIndex={-1} className="panel" aria-label="Cart and orders">
      <button className="quiet only-small close" onClick={p.onClose}>
        Close
      </button>
      {order && <Tracking order={order} onCancel={p.onCancel} onDismiss={p.onDismiss} />}
      {empty && !order && (
        <div className="empty">
          <h2>Your cart is empty</h2>
          <p>Add a dish, or tell Genie what you feel like.</p>
        </div>
      )}
      {!empty && (
        <section className="cart">
          <h2>{pending ? "Check your order" : "Your cart"}</h2>
          <p className="muted">
            {cart.restaurant?.name}
            {cart.eta_minutes && ` · about ${cart.eta_minutes} min`}
          </p>
          <ul>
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
            Total <strong>{rupees(cart.total)}</strong>
          </p>
          <Issues items={cart.blocking_issues} tone="bad" />
          <Issues items={cart.warnings} tone="warn" />
          {cart.allergens_avoided.length > 0 && <p className="shield">Checked for {cart.allergens_avoided.map(words).join(", ")}</p>}
          {pending ? (
            <>
              <p className="muted">Deliver to {pending.deliverTo}. Nothing is ordered until you confirm.</p>
              {pending.second && <p className="notice warn">This is a large order. Please confirm once more.</p>}
              <button className="primary" disabled={p.busy} onClick={p.onConfirm}>
                {pending.second ? `Yes, order for ${rupees(cart.total)}` : "Place order"}
              </button>
              <button className="quiet" onClick={p.onBack}>
                Change something
              </button>
            </>
          ) : (
            <>
              <button className="primary" disabled={p.busy || cart.blocking_issues.length > 0} onClick={p.onReview}>
                Review order
              </button>
              <button className="quiet" disabled={p.busy} onClick={p.onClear}>
                Clear cart
              </button>
            </>
          )}
        </section>
      )}
      <PastOrders latest={order?.order_id} />
    </aside>
  );
}
