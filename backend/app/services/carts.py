"""Cart changes and the full cart check used by preview and place order."""

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.config import get_settings
from app.domain.food import normalise_allergens, unverified_allergens
from app.errors import AppError
from app.models import Cart, CartItem, Dish, User
from app.schemas import CartLine, CartView, Issue
from app.services.catalogue import (
    active_allergens,
    dish_issue,
    restaurant_info,
    restaurant_issue,
    travel_to,
)

MAX_QUANTITY = 50


def locked_cart(db: Session, user: User) -> Cart:
    """Get the user's cart and lock it, so two requests cannot change it at once."""
    db.execute(
        insert(Cart).values(user_id=user.id, extra_allergens=[], version=1).on_conflict_do_nothing()
    )
    return db.scalars(
        select(Cart)
        .where(Cart.user_id == user.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one()


def cart_view(user: User, cart: Cart) -> CartView:
    allergens = active_allergens(user, cart)
    issues: list[Issue] = []
    warnings: list[Issue] = []
    total = sum(i.quantity * i.dish.price for i in cart.items)
    eta = None

    if cart.restaurant and cart.items:
        blocked = restaurant_issue(user, cart.restaurant)
        if blocked:
            issues.append(blocked)
        travel = travel_to(user, cart.restaurant)
        if travel is not None:
            eta = max(i.dish.prep_minutes for i in cart.items) + travel
    issues += [x for i in cart.items if (x := dish_issue(user, i.dish, allergens))]
    if cart.max_total is not None and total > cart.max_total:
        issues.append(
            Issue(
                code="OVER_STATED_LIMIT",
                message=f"The total ₹{total} is above the limit of ₹{cart.max_total} "
                "that the user set for this order.",
            )
        )
    if user.budget is not None and total > user.budget:
        warnings.append(
            Issue(
                code="OVER_PROFILE_BUDGET",
                message=f"The total ₹{total} is above the usual budget of ₹{user.budget}.",
            )
        )
    limit = get_settings().high_value_limit
    if total > limit:
        warnings.append(
            Issue(
                code="HIGH_VALUE",
                message=f"The total ₹{total} is above ₹{limit}, so the user must confirm twice.",
            )
        )
    unknown = unverified_allergens(allergens)
    if cart.items and unknown:
        warnings.append(
            Issue(
                code="ALLERGEN_NOT_VERIFIED",
                message=f"Twiggy has no allergen data for: {', '.join(unknown)}. "
                "The user should check with the restaurant.",
            )
        )
    return CartView(
        restaurant=restaurant_info(cart.restaurant) if cart.restaurant else None,
        items=[
            CartLine(
                dish_id=i.dish_id,
                name=i.dish.name,
                quantity=i.quantity,
                unit_price=i.dish.price,
                line_total=i.quantity * i.dish.price,
                veg_type=i.dish.veg_type,
                spice_level=i.dish.spice_level,
                allergens=i.dish.allergens,
            )
            for i in cart.items
        ],
        total=total,
        eta_minutes=eta,
        allergens_avoided=allergens,
        max_total=cart.max_total,
        blocking_issues=issues,
        warnings=warnings,
    )


def view(db: Session, user: User) -> CartView:
    cart = db.get(Cart, user.id) or Cart(user_id=user.id, extra_allergens=[], items=[])
    return cart_view(user, cart)


def _find_dish(db: Session, dish_id: str) -> Dish:
    dish = db.get(Dish, dish_id.strip().upper())
    if dish is None:
        raise AppError("DISH_NOT_FOUND", f"There is no dish {dish_id!r}.", 404)
    return dish


def _check_quantity(quantity: int, lowest: int) -> None:
    if not lowest <= quantity <= MAX_QUANTITY:
        raise AppError(
            "INVALID_QUANTITY", f"Quantity must be from {lowest} to {MAX_QUANTITY}.", 422
        )


def add(
    db: Session, user: User, dish_id: str, quantity: int = 1, avoid: list[str] | None = None
) -> CartView:
    _check_quantity(quantity, 1)
    cart = locked_cart(db, user)

    # Save an allergy mentioned in chat first, so it still counts if this dish is refused.
    extra = sorted({*cart.extra_allergens, *normalise_allergens(avoid or [])})
    if extra != cart.extra_allergens:
        cart.extra_allergens = extra
        cart.version += 1
        db.commit()
        cart = locked_cart(db, user)

    dish = _find_dish(db, dish_id)
    issue = dish_issue(user, dish, active_allergens(user, cart)) or restaurant_issue(
        user, dish.restaurant
    )
    if issue:
        raise AppError(issue.code, issue.message, dish_id=dish.id)
    if cart.items and cart.restaurant_id != dish.restaurant_id:
        raise AppError(
            "DIFFERENT_RESTAURANT",
            f"The cart already has dishes from {cart.restaurant.name}. One order can use only "
            "one restaurant. Ask the user before clearing the cart.",
        )
    line = next((i for i in cart.items if i.dish_id == dish.id), None)
    if line:
        _check_quantity(line.quantity + quantity, 1)
        line.quantity += quantity
    else:
        cart.items.append(CartItem(dish_id=dish.id, dish=dish, quantity=quantity))
    cart.restaurant_id = dish.restaurant_id
    cart.restaurant = dish.restaurant
    cart.version += 1
    db.commit()
    return cart_view(user, cart)


def set_quantity(db: Session, user: User, dish_id: str, quantity: int) -> CartView:
    _check_quantity(quantity, 0)
    cart = locked_cart(db, user)
    line = next((i for i in cart.items if i.dish_id == dish_id.strip().upper()), None)
    if line is None:
        raise AppError("NOT_IN_CART", f"Dish {dish_id!r} is not in the cart.", 404)
    if quantity == 0:
        cart.items.remove(line)
    else:
        line.quantity = quantity
    if not cart.items:
        cart.restaurant_id = None
        cart.restaurant = None
    cart.version += 1
    db.commit()
    return cart_view(user, cart)


def empty(cart: Cart, forget_allergens: bool) -> None:
    cart.items.clear()
    cart.restaurant_id = None
    cart.restaurant = None
    cart.max_total = None
    if forget_allergens:
        cart.extra_allergens = []
    cart.version += 1


def clear(db: Session, user: User, forget_allergens: bool = False) -> CartView:
    """An assistant can clear dishes, but allergies mentioned in chat stay in force."""
    cart = locked_cart(db, user)
    empty(cart, forget_allergens)
    db.commit()
    return cart_view(user, cart)
