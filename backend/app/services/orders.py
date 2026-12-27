"""Preview, confirmation, order placement and tracking."""

import hashlib
import json
import secrets
from collections import Counter
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.config import get_settings
from app.errors import AppError
from app.models import Cart, Confirmation, Dish, Order, OrderItem, User
from app.schemas import (
    Favourite,
    OrderLine,
    OrderView,
    PastOrders,
    PlaceResult,
    Preview,
    StatusStep,
)
from app.services import carts
from app.services.catalogue import active_allergens, dish_issue, restaurant_issue


def _now() -> datetime:
    return datetime.now(UTC)


def _fingerprint(user: User, cart: Cart) -> str:
    """Identifies the exact cart, prices and address that the user agreed to."""
    state = {
        "version": cart.version,
        "items": [[i.dish_id, i.quantity, i.dish.price] for i in cart.items],
        "address": [user.city, user.area, user.address_line],
    }
    return hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()


def _new_confirmation(user: User, fingerprint: str, total: int, stage: int) -> Confirmation:
    now = _now()
    return Confirmation(
        id="cnf_" + secrets.token_urlsafe(18),
        user_id=user.id,
        fingerprint=fingerprint,
        total=total,
        stage=stage,
        created_at=now,
        expires_at=now + timedelta(minutes=get_settings().confirmation_minutes),
    )


def _raise_first_issue(view: carts.CartView) -> None:
    if not view.items:
        raise AppError("CART_EMPTY", "The cart is empty. Add a dish first.")
    if view.blocking_issues:
        first = view.blocking_issues[0]
        raise AppError(first.code, " ".join(i.message for i in view.blocking_issues))


def preview(
    db: Session, user: User, max_total: int | None = None, avoid: list[str] | None = None
) -> Preview:
    carts.remember_allergens(db, user, avoid)
    cart = carts.locked_cart(db, user)
    if max_total is not None and max_total != cart.max_total:
        cart.max_total = max_total
        cart.version += 1
        db.flush()
    view = carts.cart_view(user, cart)
    if not view.items or view.blocking_issues:
        db.commit()  # keep the stated limit even though no confirmation id is given
        _raise_first_issue(view)
    confirmation = _new_confirmation(user, _fingerprint(user, cart), view.total, stage=1)
    db.add(confirmation)
    db.commit()
    return Preview(
        confirmation_id=confirmation.id,
        expires_at=confirmation.expires_at,
        cart=view,
        deliver_to=f"{user.area}, {user.city}",
        needs_second_confirmation=view.total > get_settings().high_value_limit,
        next_step="Show this preview to the user and wait for a clear yes before place_order."
        + "".join(f" Tell the user: {w.message}" for w in view.warnings),
    )


def place(db: Session, user: User, confirmation_id: str) -> PlaceResult:
    confirmation = db.scalars(
        select(Confirmation)
        .where(Confirmation.id == confirmation_id.strip(), Confirmation.user_id == user.id)
        .with_for_update()
    ).one_or_none()
    if confirmation is None:
        raise AppError(
            "CONFIRMATION_INVALID", "This confirmation id is not valid. Call preview_order first."
        )
    if confirmation.used_at is not None:
        # The first answer may have been lost, so say what became of it.
        done = db.scalar(select(Order.id).where(Order.confirmation_id == confirmation.id))
        raise AppError(
            "CONFIRMATION_USED",
            "This confirmation id has already been used."
            + (f" It created order {done}, so do not order again." if done else ""),
        )
    if confirmation.expires_at <= _now():
        raise AppError("CONFIRMATION_EXPIRED", "This confirmation id has expired. Preview again.")

    cart = carts.locked_cart(db, user)
    # Read the profile again, after any wait for the cart, so that a very recent change counts.
    db.refresh(user, with_for_update={"read": True})
    view = carts.cart_view(user, cart)
    _raise_first_issue(view)
    if _fingerprint(user, cart) != confirmation.fingerprint:
        raise AppError(
            "CART_CHANGED", "The cart, prices or address changed after the preview. Preview again."
        )

    confirmation.used_at = _now()
    limit = get_settings().high_value_limit
    if view.total > limit and confirmation.stage == 1:
        second = _new_confirmation(user, confirmation.fingerprint, view.total, stage=2)
        db.add(second)
        db.commit()
        return PlaceResult(
            result="SECOND_CONFIRMATION_REQUIRED",
            confirmation_id=second.id,
            message=f"No order was created. The total ₹{view.total} is above ₹{limit}. Ask the "
            "user to confirm again, then call place_order with this new confirmation id.",
        )

    order = Order(
        id="TW" + secrets.token_hex(4).upper(),
        user_id=user.id,
        restaurant_id=cart.restaurant_id,
        restaurant=cart.restaurant,
        confirmation_id=confirmation.id,
        total=view.total,
        eta_minutes=view.eta_minutes,
        delivery_city=user.city,
        delivery_area=user.area,
        delivery_address=user.address_line,
        placed_at=_now(),
        items=[
            OrderItem(
                dish_id=i.dish_id, name=i.dish.name, unit_price=i.dish.price, quantity=i.quantity
            )
            for i in cart.items
        ],
    )
    db.add(order)
    carts.empty(cart)
    db.commit()
    return PlaceResult(
        result="ORDER_CREATED", order=order_view(order), message=f"Order {order.id} is placed."
    )


def order_view(order: Order, now: datetime | None = None) -> OrderView:
    """Work out the status from the time passed, so no background job is needed."""
    now = now or _now()
    s = get_settings()
    steps = [
        ("PLACED", 0),
        ("ACCEPTED", s.sim_accepted_s),
        ("PREPARING", s.sim_preparing_s),
        ("OUT_FOR_DELIVERY", s.sim_out_for_delivery_s),
        ("DELIVERED", s.sim_delivered_s),
    ]
    end = order.cancelled_at or now
    history = [
        StatusStep(status=name, at=at)
        for name, seconds in steps
        if (at := order.placed_at + timedelta(seconds=seconds)) <= end or seconds == 0
    ]
    if order.cancelled_at:
        history.append(StatusStep(status="CANCELLED", at=order.cancelled_at))
    status = history[-1].status
    return OrderView(
        order_id=order.id,
        status=status,
        restaurant=order.restaurant.name,
        items=[
            OrderLine(dish_id=i.dish_id, name=i.name, unit_price=i.unit_price, quantity=i.quantity)
            for i in order.items
        ],
        total=order.total,
        eta_minutes=order.eta_minutes,
        deliver_to=f"{order.delivery_area}, {order.delivery_city}",
        placed_at=order.placed_at,
        history=history,
        can_cancel=status in ("PLACED", "ACCEPTED"),
    )


def _find_order(db: Session, user: User, order_id: str | None, lock: bool = False) -> Order:
    query = select(Order).where(Order.user_id == user.id).order_by(Order.placed_at.desc()).limit(1)
    if order_id is not None:
        query = query.where(Order.id == order_id.strip().upper())
    if lock:
        query = query.with_for_update()
    order = db.scalars(query).one_or_none()
    if order is None:
        raise AppError("ORDER_NOT_FOUND", "No such order was found for this user.", 404)
    return order


def latest(db: Session, user: User) -> OrderView | None:
    query = select(Order).where(Order.user_id == user.id).order_by(Order.placed_at.desc()).limit(1)
    order = db.scalars(query).one_or_none()
    return order_view(order) if order else None


def track(db: Session, user: User, order_id: str | None = None) -> OrderView:
    return order_view(_find_order(db, user, order_id or None))


def cancel(db: Session, user: User, order_id: str) -> OrderView:
    order = _find_order(db, user, order_id, lock=True)
    now = _now()  # one moment for the check and for the record
    current = order_view(order, now)
    if not current.can_cancel:
        raise AppError(
            "CANNOT_CANCEL",
            f"Order {order.id} is {current.status}. Orders can be cancelled only before the "
            "restaurant starts preparing them.",
        )
    order.cancelled_at = now
    db.commit()
    return order_view(order, now)


def past_orders(db: Session, user: User, limit: int = 5) -> PastOrders:
    orders = db.scalars(
        select(Order)
        .where(Order.user_id == user.id)
        .order_by(Order.placed_at.desc())
        .limit(50)
        .options(selectinload(Order.items), selectinload(Order.restaurant))
    ).all()
    counts: Counter[str] = Counter()
    for order in orders:
        if order.cancelled_at is None:
            counts.update({i.dish_id: 1 for i in order.items})

    allergens = active_allergens(user, db.get(Cart, user.id))
    favourites = []
    for dish_id, times in counts.most_common(3):
        dish = db.get_one(Dish, dish_id)
        issue = dish_issue(user, dish, allergens) or restaurant_issue(user, dish.restaurant)
        favourites.append(
            Favourite(
                dish_id=dish.id,
                name=dish.name,
                restaurant_id=dish.restaurant_id,
                restaurant=dish.restaurant.name,
                times_ordered=times,
                can_order=issue is None,
                blocked_reason=issue.message if issue else None,
            )
        )
    return PastOrders(orders=[order_view(o) for o in orders[:limit]], favourites=favourites)
