"""Search and menus."""

import difflib
import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.food import (
    KNOWN_ALLERGENS,
    diet_allows,
    matching_allergens,
    normalise_allergens,
)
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


# Words that assistants often put in a search, but that describe a dish rather than name it.
_TRAITS: dict[str, Callable[[Dish], bool]] = {
    "spicy": lambda d: d.spice_level >= 3,
    "hot": lambda d: d.spice_level >= 3,
    "mild": lambda d: d.spice_level <= 1,
    "jain": lambda d: d.jain_friendly,
    "veg": lambda d: d.veg_type == "veg",
    "vegetarian": lambda d: d.veg_type == "veg",
    "nonveg": lambda d: d.veg_type == "nonveg",
}
_FILLER = frozenset(
    "a an and any best breakfast delicious dinner dish food for friendly from good in light lunch "
    "meal menu near nice or order some something tasty the with".split()
)
# "gluten-free", "no peanuts", "without dairy"
_AVOID_PHRASE = re.compile(r"\b(?:(tree nut|\w+)[- ]free|(?:no|without) (tree nuts?|\w+))\b", re.I)


def split_avoided(query: str) -> tuple[str, list[str]]:
    """Take allergens out of a query, so that "gluten-free dosa" can never return gluten."""
    avoided: list[str] = []

    def take(match: re.Match[str]) -> str:
        names = normalise_allergens([match[1] or match[2]])
        if not set(names) <= set(KNOWN_ALLERGENS):
            return match[0]  # for example "sugar-free": leave it, we have no data for it
        avoided.extend(names)
        return " "

    return _AVOID_PHRASE.sub(take, query).strip(), avoided


def _found(word: str, text: str) -> bool:
    """Whether a word of the text starts with this word. Numbers must match in full."""
    tokens = re.findall(r"\w+", text.lower())
    return word in tokens if word.isdigit() else any(t.startswith(word) for t in tokens)


def _matches_text(f: SearchFilters, dish: Dish, r: Restaurant) -> bool:
    if f.cuisine and not all(_found(w, r.cuisine) for w in _words(f.cuisine)):
        return False
    words = [w for w in _words((f.query or "").replace("-", " ")) if w not in _FILLER]
    if not all(_TRAITS[w](dish) for w in words if w in _TRAITS):
        return False
    words = [w for w in words if w not in _TRAITS]
    # The words can describe the dish or name the restaurant.
    food = [w for w in words if _found(w, f"{dish.name} {r.cuisine}")]
    rest = [w for w in words if w not in food]
    if not rest or all(_found(w, r.name) for w in words):
        return True
    # Or both, as in "gulab jamun Dosa Junction 7". One leftover word is not enough: otherwise
    # "chicken biryani" would find every chicken dish at a place called Biryani Hub.
    return len(rest) >= 2 and all(_found(w, r.name) for w in rest)


def _matches_taste(f: SearchFilters, dish: Dish, r: Restaurant) -> bool:
    return (
        (f.min_rating is None or r.rating >= f.min_rating)
        and (f.min_spice is None or dish.spice_level >= f.min_spice)
        and (f.max_spice is None or dish.spice_level <= f.max_spice)
        and (not f.veg_only or dish.veg_type == "veg")
    )


def _alternatives(
    f: SearchFilters, safe: list[tuple[Dish, Restaurant]], blocked_cuisines: set[str]
) -> list[tuple[Dish, Restaurant]]:
    """Up to three real dishes close to the request, from different dish names."""
    words = _words(f"{f.query or ''} {f.cuisine or ''}")

    def closeness(pair: tuple[Dish, Restaurant]) -> tuple:
        dish, r = pair
        shared = sum(_found(w, dish.name) for w in words)
        return (-shared, r.cuisine not in blocked_cuisines, -dish.rating, dish.id)

    picked: dict[str, tuple[Dish, Restaurant]] = {}
    for dish, r in sorted(safe, key=closeness):
        picked.setdefault(dish.name.split(" (")[0], (dish, r))
        if len(picked) == 3:
            break
    return list(picked.values())


def _explain_empty(f: SearchFilters, hidden: HiddenMatches, diet: str) -> str:
    """State the reason in words, so an assistant does not have to work it out from counts."""
    subject = f.query or f.cuisine or "this search"
    reasons = []
    if hidden.allergen:
        names = ", ".join(a.replace("_", " ") for a in hidden.allergens_involved)
        reasons.append(f"conflict with the user's allergy ({names})")
    if hidden.diet:
        reasons.append(f"do not fit the user's {diet} diet")
    if hidden.closed_restaurant:
        reasons.append("are at restaurants that are closed now")
    if hidden.over_price:
        reasons.append(f"cost more than ₹{f.max_price}")
    if hidden.too_slow:
        reasons.append(f"take longer than {f.max_eta_minutes} minutes")
    if not reasons:
        return f"No restaurant in the user's city has a match for {subject}."
    return (
        f"Nothing can be ordered for {subject}. The dishes that match {'; others '.join(reasons)}. "
        "Any other dish is a substitute that the user has not agreed to yet."
    )


def search(db: Session, user: User, f: SearchFilters) -> SearchResult:
    query, avoided = split_avoided(f.query or "")
    f = replace(f, query=query or None, avoid_allergens=[*f.avoid_allergens, *avoided])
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
    safe: list[tuple[Dish, Restaurant]] = []  # everything this user could order
    blocked_cuisines: set[str] = set()

    for dish, r in rows:
        hits = matching_allergens(dish, allergens)
        if not hits and diet_allows(user.diet, dish) and r.is_open:
            safe.append((dish, r))
        if not (_matches_text(f, dish, r) and _matches_taste(f, dish, r)):
            continue
        blocked_cuisines.add(r.cuisine)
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
        alternatives=[
            RestaurantHit(
                restaurant=restaurant_info(r), dishes=[DishInfo(**_dish_fields(d, travel[r.id]))]
            )
            for d, r in ([] if found else _alternatives(f, safe, blocked_cuisines))
        ],
        explanation=None if found else _explain_empty(f, hidden, user.diet),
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
