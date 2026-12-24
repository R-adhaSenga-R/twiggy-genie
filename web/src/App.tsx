import { useCallback, useEffect, useState } from "react";
import { ProfileDialog, SignIn } from "./Account";
import { api, ApiError, type Cart, type Dish, type Me, type Order, type PlaceResult, type Preview } from "./api";
import { DIET_LABEL, words } from "./bits";
import { Chat } from "./Chat";
import { Panel, type Pending, STATUS_TEXT } from "./Panel";
import { Storefront } from "./Storefront";

interface Toast {
  text: string;
  action?: { label: string; run: () => void };
}
const finished = (o: Order) => o.status === "DELIVERED" || o.status === "CANCELLED";

function Shop({ me, onMe }: { me: Me; onMe: (me: Me | null) => void }) {
  const [cart, setCart] = useState<Cart | null>(null);
  const [pending, setPending] = useState<Pending | null>(null);
  const [order, setOrder] = useState<Order | null>(null);
  const [notes, setNotes] = useState<string[]>([]);
  const [toast, setToast] = useState<Toast | null>(null);
  const [busy, setBusy] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  const [sheet, setSheet] = useState<"chat" | "cart" | null>(null); // small screens only

  const run = useCallback(
    async (work: () => Promise<void>) => {
      setBusy(true);
      setToast(null);
      try {
        await work();
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) return onMe(null);
        setPending(null);
        setToast({ text: (e as Error).message });
      } finally {
        setBusy(false);
      }
    },
    [onMe],
  );

  /** Any change to the cart makes an earlier confirmation id useless, so drop it. */
  const changeCart = useCallback((next: Cart) => {
    setCart(next);
    setPending(null);
  }, []);

  const showPlaced = useCallback((result: PlaceResult) => {
    if (result.order) {
      setOrder(result.order);
      setPending(null);
      void api.cart().then(setCart);
    } else {
      setPending((now) => now && { ...now, confirmationId: result.confirmation_id!, second: true });
    }
  }, []);

  useEffect(() => {
    void run(async () => {
      const [currentCart, past] = await Promise.all([api.cart(), api.orders()]);
      setCart(currentCart);
      setOrder(past.orders.find((o) => !finished(o)) ?? null);
    });
  }, [run, me]);

  // Live tracking: the server pushes each new status.
  const trackedId = order && !finished(order) ? order.order_id : null;
  useEffect(() => {
    if (!trackedId) return;
    const source = new EventSource(`/api/orders/${trackedId}/events`);
    let last: string | null = null;
    source.onmessage = (event) => {
      const next = JSON.parse(event.data as string) as Order;
      setOrder(next);
      // The first event only repeats what is already on screen.
      if (last !== null && next.status !== last) {
        setNotes((now) => [...now, `${STATUS_TEXT[next.status]}: ${next.restaurant}`]);
      }
      last = next.status;
      if (finished(next)) source.close();
    };
    return () => source.close();
  }, [trackedId]);

  const add = useCallback(
    (dish: Dish) =>
      run(async () => {
        try {
          changeCart(await api.addToCart(dish.id));
        } catch (e) {
          if (!(e instanceof ApiError) || e.code !== "DIFFERENT_RESTAURANT") throw e;
          setToast({
            text: "Your cart has dishes from another restaurant. One order can use only one.",
            action: {
              label: `Clear cart and add ${dish.name}`,
              run: () =>
                void run(async () => {
                  await api.clearCart();
                  changeCart(await api.addToCart(dish.id));
                }),
            },
          });
        }
      }),
    [run, changeCart],
  );

  const onResult = useCallback(
    (tool: string, result: unknown) => {
      if (["add_to_cart", "update_cart_item", "clear_cart", "view_cart"].includes(tool)) changeCart(result as Cart);
      else if (tool === "preview_order") {
        const preview = result as Preview;
        setCart(preview.cart);
        setPending({ confirmationId: preview.confirmation_id, deliverTo: preview.deliver_to, second: false });
      } else if (tool === "place_order") showPlaced(result as PlaceResult);
      else if (tool === "track_order" || tool === "cancel_order") setOrder(result as Order);
    },
    [changeCart, showPlaced],
  );
  const onTurnEnd = useCallback(() => void api.cart().then(setCart, () => {}), []);

  function openCart() {
    setSheet("cart");
    // On a wide screen the cart is already visible, so move the focus to it.
    requestAnimationFrame(() => document.getElementById("panel")?.focus());
  }

  const protections = [DIET_LABEL[me.diet], ...me.allergens.map((a) => `no ${words(a)}`)].join(", ");
  const count = cart?.items.reduce((n, i) => n + i.quantity, 0) ?? 0;
  return (
    <div className="shop" data-sheet={sheet ?? "none"}>
      <header className="top">
        <p className="logo">twiggy</p>
        <p className="place">
          {me.area}, {me.city}
        </p>
        <p className="shield">Protected: {protections}</p>
        <button className="secondary" onClick={() => setProfileOpen(true)}>
          Profile
        </button>
      </header>
      <Chat me={me} cart={cart} notes={notes} onResult={onResult} onTurnEnd={onTurnEnd} onAdd={add} onOpenCart={openCart} onClose={() => setSheet(null)} />
      <main>
        <Storefront me={me} onAdd={add} />
      </main>
      <Panel
        cart={cart}
        pending={pending}
        order={order}
        busy={busy}
        onQuantity={(id, quantity) => void run(async () => changeCart(await api.setQuantity(id, quantity)))}
        onClear={() => void run(async () => changeCart(await api.clearCart()))}
        onReview={() =>
          void run(async () => {
            const preview = await api.preview();
            setCart(preview.cart);
            setPending({ confirmationId: preview.confirmation_id, deliverTo: preview.deliver_to, second: false });
          })
        }
        onConfirm={() => pending && void run(async () => showPlaced(await api.place(pending.confirmationId)))}
        onBack={() => setPending(null)}
        onCancel={() => order && void run(async () => setOrder(await api.cancel(order.order_id)))}
        onDismiss={() => setOrder(null)}
        onClose={() => setSheet(null)}
      />
      <nav className="dock" aria-label="Genie and cart">
        <button className="primary" onClick={() => setSheet("chat")}>
          Ask Genie
        </button>
        <button className="secondary" onClick={openCart}>
          {order && !finished(order) && !count ? "Track order" : `Cart (${count})`}
        </button>
      </nav>
      {toast && (
        <div className="toast" role="alert">
          <p>{toast.text}</p>
          {toast.action && (
            <button onClick={toast.action.run}>{toast.action.label}</button>
          )}
          <button onClick={() => setToast(null)}>Dismiss</button>
        </div>
      )}
      {profileOpen && (
        <ProfileDialog
          me={me}
          onSaved={onMe}
          onClose={() => setProfileOpen(false)}
          onSignedOut={() => onMe(null)}
        />
      )}
    </div>
  );
}

export function App() {
  const [me, setMe] = useState<Me | null | undefined>(undefined);
  useEffect(() => {
    api.me().then(setMe, () => setMe(null));
  }, []);
  if (me === undefined) return null;
  return me ? <Shop me={me} onMe={setMe} /> : <SignIn onDone={setMe} />;
}
