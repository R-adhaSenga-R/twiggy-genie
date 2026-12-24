"""Search and menus."""

import difflib
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.food import diet_allows, matching_allergens, normalise_allergens
from app.domain.geo import travel_minutes
from app.errors import AppError
from app.models import Cart, Dish, Restaurant, User
from app.schemas import (
    DishInfo,
    HiddenMatches,
    Issue,
    Menu,
    MenuDish,
    RestaurantHit,
    RestaurantInfo,
    SearchResult,
)

SortBy = Literal["rating", "price", "eta"]


@dataclass
class SearchFilters:
    query: str | None = None
    cuisine: str | None = None
    max_price: int | None = None
    min_rating: float | None = None
    max_eta_minutes: int | None = None
    min_spice: int | None = None
    max_spice: int | None = None
    veg_only: bool = False
    avoid_allergens: list[str] = field(default_factory=list)
    sort_by: SortBy = "rating"
    limit: int = 5


def restaurant_info(r: Restaurant) -> RestaurantInfo:
    """The raw description is left out on purpose: it is untrusted text."""
    return RestaurantInfo(
        id=r.id,
        name=r.name,
        city=r.city,
        cuisine=r.cuisine,
        rating=r.rating,
        price_band=r.price_band,
        open_hours=r.open_hours,
        is_open=r.is_open,
        summary=f"{r.cuisine} restaurant in {r.city}, rated {r.rating}.",
    )


def travel_to(user: User, r: Restaurant) -> int | None:
    """Travel time in minutes, or None if the restaurant is in another city."""
    if r.city != user.city:
        return None
    return travel_minutes(r.lat, r.lng, user.lat, user.lng)


def active_allergens(user: User, cart: Cart | None, extra: list[str] | None = None) -> list[str]:
    in_cart = cart.extra_allergens if cart else []
    return sorted({*user.allergens, *in_cart, *normalise_allergens(extra or [])})


def dish_issue(user: User, dish: Dish, allergens: list[str]) -> Issue | None:
    """The single rule for whether this user may order this dish."""
    hits = matching_allergens(dish, allergens)
    if hits:
        return Issue(
            code="ALLERGEN_BLOCKED",
            message=f"{dish.name} is blocked: it conflicts with the allergy to {', '.join(hits)}.",
        )
    if not diet_allows(user.diet, dish):
        return Issue(
            code="DIET_BLOCKED",
            message=f"{dish.name} is blocked: it does not fit a {user.diet} diet.",
        )
    return None


def restaurant_issue(user: User, r: Restaurant) -> Issue | None:
    if not r.is_open:
        return Issue(code="RESTAURANT_CLOSED", message=f"{r.name} is closed and takes no orders.")
    if r.city != user.city:
        return Issue(
            code="OUT_OF_DELIVERY_AREA",
            message=f"{r.name} is in {r.city} and cannot deliver to {user.city}.",
        )
    return None


def _dish_fields(dish: Dish, travel: int | None) -> dict:
    return {
        "id": dish.id,
        "name": dish.name,
        "price": dish.price,
        "veg_type": dish.veg_type,
        "jain_friendly": dish.jain_friendly,
        "spice_level": dish.spice_level,
        "allergens": dish.allergens,
        "rating": dish.rating,
        "prep_minutes": dish.prep_minutes,
        "eta_minutes": None if travel is None else dish.prep_minutes + travel,
    }


def _words(text: str) -> list[str]:
    """Lower-case words without a plural "s", so "biryanis" finds "Biryani"."""
    words = [w.strip(".,!?'\"()").lower() for w in text.split()]
    return [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words if w]


def _matches_text(f: SearchFilters, dish: Dish, r: Restaurant) -> bool:
    if f.cuisine and not all(w in r.cuisine.lower() for w in _words(f.cuisine)):
        return False
    if f.query:
        text = f"{dish.name} {r.cuisine} {r.name}".lower()
        return all(w in text for w in _words(f.query))
    return True


def _matches_taste(f: SearchFilters, dish: Dish, r: Restaurant) -> bool:
    return (
        (f.min_rating is None or r.rating >= f.min_rating)
        and (f.min_spice is None or dish.spice_level >= f.min_spice)
        and (f.max_spice is None or dish.spice_level <= f.max_spice)
        and (not f.veg_only or dish.veg_type == "veg")
    )


def search(db: Session, user: User, f: SearchFilters) -> SearchResult:
    rows = db.execute(
        select(Dish, Restaurant)
        .join(Restaurant, Dish.restaurant_id == Restaurant.id)
        .where(Restaurant.city == user.city)
    ).all()
    allergens = active_allergens(user, db.get(Cart, user.id), f.avoid_allergens)
    travel = {r.id: travel_to(user, r) or 0 for _, r in rows}
    hidden = HiddenMatches()
    involved: set[str] = set()
    found: list[tuple[Dish, Restaurant]] = []

    for dish, r in rows:
        if not (_matches_text(f, dish, r) and _matches_taste(f, dish, r)):
            continue
        hits = matching_allergens(dish, allergens)
        if hits:
            hidden.allergen += 1
            involved.update(hits)
        elif not diet_allows(user.diet, dish):
            hidden.diet += 1
        elif not r.is_open:
            hidden.closed_restaurant += 1
        elif f.max_price is not None and dish.price > f.max_price:
            hidden.over_price += 1
        elif f.max_eta_minutes is not None and (
            dish.prep_minutes + travel[r.id] > f.max_eta_minutes
        ):
            hidden.too_slow += 1
        else:
            found.append((dish, r))
    hidden.allergens_involved = sorted(involved)

    sort_keys = {
        "rating": lambda p: (-p[0].rating, p[0].price, p[0].id),
        "price": lambda p: (p[0].price, -p[0].rating, p[0].id),
        "eta": lambda p: (p[0].prep_minutes + travel[p[1].id], -p[0].rating, p[0].id),
    }
    found.sort(key=sort_keys[f.sort_by])
    grouped: dict[str, list[tuple[Dish, Restaurant]]] = defaultdict(list)
    for pair in found:
        grouped[pair[1].id].append(pair)

    similar: list[str] = []
    if not found and f.query:
        names = sorted({r.name for _, r in rows if r.is_open})
        similar = difflib.get_close_matches(f.query, names, n=3, cutoff=0.5)

    return SearchResult(
        results=[
            RestaurantHit(
                restaurant=restaurant_info(pairs[0][1]),
                dishes=[DishInfo(**_dish_fields(d, travel[r.id])) for d, r in pairs[:3]],
            )
            for pairs in list(grouped.values())[: f.limit]
        ],
        matching_dishes=len(found),
        hidden=hidden,
        similar_restaurant_names=similar,
    )


def menu(db: Session, user: User, restaurant_id: str) -> Menu:
    r = db.get(Restaurant, restaurant_id.strip().upper())
    if r is None:
        raise AppError("RESTAURANT_NOT_FOUND", f"There is no restaurant {restaurant_id!r}.", 404)
    allergens = active_allergens(user, db.get(Cart, user.id))
    closed = restaurant_issue(user, r)
    travel = travel_to(user, r)
    dishes = []
    for dish in db.scalars(select(Dish).where(Dish.restaurant_id == r.id).order_by(Dish.id)):
        issue = dish_issue(user, dish, allergens) or closed
        dishes.append(
            MenuDish(
                **_dish_fields(dish, travel),
                can_order=issue is None,
                blocked_reason=issue.message if issue else None,
            )
        )
    return Menu(restaurant=restaurant_info(r), delivers_to_user=travel is not None, dishes=dishes)
