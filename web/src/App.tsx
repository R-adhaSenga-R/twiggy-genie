import { useCallback, useEffect, useRef, useState } from "react";
import { ProfileDialog, SignIn } from "./Account";
import { api, ApiError, type Cart, type Dish, type Me, onSignedOut, type Order, type PlaceResult, type Preview } from "./api";
import { BrandLogo, DIET_LABEL, Icon, useBackToClose, words } from "./bits";
import { Chat } from "./Chat";
import { finished, Panel, type Pending, STATUS_TEXT } from "./Panel";
import { Storefront } from "./Storefront";

interface Toast {
  text: string;
  action?: { label: string; run: () => void };
}

function Shop({ me, onMe }: { me: Me; onMe: (me: Me) => void }) {
  const [cart, setCart] = useState<Cart | null>(null);
  const [pending, setPending] = useState<Pending | null>(null);
  const [order, setOrder] = useState<Order | null>(null);
  const [notes, setNotes] = useState<string[]>([]);
  const [toast, setToast] = useState<Toast | null>(null);
  const [busy, setBusy] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  const [sheet, setSheet] = useState<"chat" | "cart" | null>(null); // small screens only
  const cartChanges = useRef(0); // shows when an answer is older than the cart on screen

  /** Any change to the cart makes an earlier confirmation id useless, so drop it. */
  const changeCart = useCallback((next: Cart) => {
    cartChanges.current += 1;
    setCart(next);
    setPending(null);
  }, []);

  const refreshCart = useCallback(async () => {
    const before = cartChanges.current;
    const now = await api.cart();
    if (before === cartChanges.current) setCart(now);
  }, []);

  /** Show what is true on the server, for example after a lost connection. */
  const refresh = useCallback(async () => {
    await Promise.all([
      refreshCart(),
      api.orders().then(({ orders }) =>
        setOrder((shown) => orders.find((o) => !finished(o)) ?? orders.find((o) => o.order_id === shown?.order_id) ?? null),
      ),
    ]);
  }, [refreshCart]);

  const run = useCallback(
    async (work: () => Promise<void>) => {
      setBusy(true);
      setToast(null);
      try {
        await work();
      } catch (e) {
        if (e instanceof ApiError && e.code === "NOT_SIGNED_IN") return; // the log-in page is next
        setPending(null);
        setToast({ text: (e as Error).message });
        // The server may have done the work before its answer was lost.
        await refresh().catch(() => {});
      } finally {
        setBusy(false);
      }
    },
    [refresh],
  );

  const showPlaced = useCallback(
    (result: PlaceResult) => {
      if (result.order) {
        setOrder(result.order);
        setPending(null);
        refreshCart().catch(() => {});
      } else {
        setPending((now) => now && { ...now, confirmationId: result.confirmation_id!, second: true });
      }
    },
    [refreshCart],
  );

  // Runs at the start and after a change to the profile, which can change the address and the rules.
  useEffect(() => {
    setPending(null);
    void run(refresh);
  }, [run, refresh, me]);

  // Live tracking: the server pushes each new status.
  const trackedId = order && !finished(order) ? order.order_id : null;
  useEffect(() => {
    if (!trackedId) return;
    let source: EventSource;
    let retry = 0;
    let stopped = false;
    let last: string | null = null;
    const again = () => {
      if (!stopped) retry = window.setTimeout(open, 3000);
    };
    const open = () => {
      source = new EventSource(`/api/orders/${trackedId}/events`);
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
      // The browser reconnects by itself, but it gives up after an error page, as during a restart.
      // A normal request then also finds out whether the session has ended.
      source.onerror = () => {
        if (source.readyState === EventSource.CLOSED) refreshCart().then(again, again);
      };
    };
    open();
    return () => {
      stopped = true;
      clearTimeout(retry);
      source.close();
    };
  }, [trackedId, refreshCart]);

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
      if (tool === "view_cart") setCart(result as Cart);
      else if (["add_to_cart", "update_cart_item", "clear_cart"].includes(tool)) changeCart(result as Cart);
      else if (tool === "preview_order") {
        const preview = result as Preview;
        changeCart(preview.cart);
        setPending({ confirmationId: preview.confirmation_id, second: false });
      } else if (tool === "place_order") showPlaced(result as PlaceResult);
      else if (tool === "track_order" || tool === "cancel_order") setOrder(result as Order);
    },
    [changeCart, showPlaced],
  );
  const onTurnEnd = useCallback(() => void refreshCart().catch(() => {}), [refreshCart]);
  /** The server finishes a turn even if the browser lost the connection, so look a few times. */
  const onCutOff = useCallback(() => {
    setPending(null);
    for (const seconds of [0, 3, 8, 20]) setTimeout(() => void refresh().catch(() => {}), seconds * 1000);
  }, [refresh]);

  const review = (newLimit?: number) =>
    void run(async () => {
      const preview = await api.preview(newLimit);
      changeCart(preview.cart);
      setPending({ confirmationId: preview.confirmation_id, second: false });
    });

  function openCart() {
    // On a wide screen the cart is already visible, so only move the focus to it.
    if (matchMedia("(max-width: 1080px)").matches) setSheet("cart");
    requestAnimationFrame(() => document.getElementById("panel")?.focus());
  }

  // Back and Escape close the chat or the cart on small screens.
  useBackToClose(sheet !== null, () => setSheet(null));
  useEffect(() => {
    if (!sheet) return;
    const close = (e: KeyboardEvent) => e.key === "Escape" && setSheet(null);
    addEventListener("keydown", close);
    return () => removeEventListener("keydown", close);
  }, [sheet]);

  const avoided = cart?.allergens_avoided ?? me.allergens; // also what the user told Genie
  const protections = [DIET_LABEL[me.diet], ...avoided.map((a) => `no ${words(a)}`)].join(", ");
  const count = cart?.items.reduce((n, i) => n + i.quantity, 0) ?? 0;
  const initials = (me.name || me.email || "T").trim().slice(0, 1).toUpperCase();
  return (
    <div className="shop" data-sheet={sheet ?? "none"}>
      <header className="top">
        <BrandLogo />
        <p className="place">
          <Icon.Pin size={14} />
          <span>
            {me.area}, {me.city}
          </span>
        </p>
        <p className="shield">
          <Icon.Shield size={14} />
          <span>Protected: {protections}</span>
        </p>
        <button className="profile-btn" onClick={() => setProfileOpen(true)}>
          <span className="avatar-sm" aria-hidden="true">
            {initials}
          </span>
          <span>Profile</span>
        </button>
      </header>
      {sheet && <button className="backdrop" aria-label="Close" onClick={() => setSheet(null)} />}
      <Chat
        me={me}
        cart={cart}
        pending={pending}
        notes={notes}
        open={sheet === "chat"}
        onResult={onResult}
        onTurnEnd={onTurnEnd}
        onCutOff={onCutOff}
        onAdd={add}
        onOpenCart={openCart}
        onClose={() => setSheet(null)}
      />
      <main>
        <Storefront me={me} avoided={avoided.join()} onAdd={add} />
      </main>
      <Panel
        address={me.address_line}
        area={`${me.area}, ${me.city}`}
        cart={cart}
        pending={pending}
        order={order}
        busy={busy}
        onQuantity={(id, quantity) => void run(async () => changeCart(await api.setQuantity(id, quantity)))}
        onClear={() => void run(async () => changeCart(await api.clearCart()))}
        onStopChecking={() => void run(async () => changeCart(await api.forgetChatAllergens()))}
        onReview={review}
        onConfirm={() => pending && void run(async () => showPlaced(await api.place(pending.confirmationId)))}
        onBack={() => setPending(null)}
        onProfile={() => setProfileOpen(true)}
        onTrack={(o) => {
          setOrder(o);
          document.getElementById("panel")?.scrollTo({ top: 0 });
        }}
        onCancel={() => order && void run(async () => setOrder(await api.cancel(order.order_id)))}
        onDismiss={() => setOrder(null)}
        onClose={() => setSheet(null)}
      />
      <nav className="dock" aria-label="Genie and cart">
        <button className="primary dock-genie" onClick={() => setSheet("chat")}>
          <Icon.Sparkle size={16} /> Ask Genie
        </button>
        <button className="secondary dock-cart" onClick={openCart}>
          <Icon.Bag size={16} />
          <span>{order && !finished(order) && !count ? "Track" : `Cart (${count})`}</span>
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
      {profileOpen && <ProfileDialog me={me} onSaved={onMe} onClose={() => setProfileOpen(false)} />}
    </div>
  );
}

export function App() {
  const [me, setMe] = useState<Me | null | undefined>(undefined);
  const [ended, setEnded] = useState(false); // the session ran out while the shop was open
  const [error, setError] = useState("");
  const signedIn = useRef(false);

  const start = useCallback(() => {
    setError("");
    api.me().then(setMe, (e: ApiError) => e.code !== "NOT_SIGNED_IN" && setError(e.message));
  }, []);
  useEffect(() => {
    onSignedOut((byChoice) => {
      setEnded(signedIn.current && !byChoice);
      setMe(null);
    });
    start();
  }, [start]);
  useEffect(() => {
    signedIn.current = Boolean(me);
  }, [me]);

  if (me) return <Shop me={me} onMe={setMe} />;
  if (me === null) return <SignIn ended={ended} onDone={setMe} />;
  if (!error) return null;
  return (
    <main className="offline">
      <BrandLogo />
      <p role="alert">{error}</p>
      <button className="primary" onClick={start}>
        Try again
      </button>
    </main>
  );
}
