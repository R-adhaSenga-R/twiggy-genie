"""Search and menus."""

import difflib
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.food import diet_allows, matching_allergens, normalise_allergens
from app.domain.geo import travel_minutes
from app.domain.words import (
    OTHER_NAMES,
    Wanted,
    found_in,
    split_avoided,
    split_words,
    understand,
)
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
    return normalise_allergens([*user.allergens, *in_cart, *(extra or [])])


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


_food_words: set[str] = set()


def _is_food_word(db: Session, word: str) -> bool:
    """Whether a dish or cuisine in any city has this word. A new dataset needs a restart."""
    if not _food_words:
        names = [*db.scalars(select(Dish.name).distinct())]
        names += db.scalars(select(Restaurant.cuisine).distinct())
        # Added in one step, because another request may be reading.
        _food_words.update({w for name in names for w in split_words(name.split(" (")[0])})
    return word in OTHER_NAMES or any(w.startswith(word) for w in _food_words)


def _matches_words(want: Wanted, dish: Dish, r: Restaurant, can_name_place: bool) -> bool:
    if not want.fits(dish):
        return False
    food = [
        w
        for w in want.names
        if found_in(w, f"{dish.name} {r.cuisine}") or found_in(OTHER_NAMES.get(w, w), r.cuisine)
    ]
    rest = [w for w in want.names if w not in food]
    # The words describe the dish or name the restaurant.
    if not rest or (can_name_place and all(found_in(w, r.name) for w in want.names)):
        return True
    # Or both, as in "gulab jamun Dosa Junction 7". One leftover word is not enough: otherwise
    # "chicken biryani" would find every chicken dish at a place called Biryani Hub.
    return len(rest) >= 2 and all(found_in(w, r.name) for w in rest)


def _matches_taste(f: SearchFilters, dish: Dish, r: Restaurant) -> bool:
    return (
        (f.min_rating is None or r.rating >= f.min_rating)
        and (f.min_spice is None or dish.spice_level >= f.min_spice)
        and (f.max_spice is None or dish.spice_level <= f.max_spice)
        and (not f.veg_only or dish.veg_type == "veg")
    )


def _alternatives(
    f: SearchFilters,
    wanted: list[Wanted],
    safe: list[tuple[Dish, Restaurant]],
    blocked_cuisines: set[str],
    travel: dict[str, int],
) -> list[tuple[Dish, Restaurant]]:
    """Up to three real dishes close to the request, from different dish names."""
    words = {w for want in wanted for w in want.names} | {*split_words(f.cuisine or "")}

    def closeness(pair: tuple[Dish, Restaurant]) -> tuple:
        dish, r = pair
        shared = sum(found_in(w, dish.name) for w in words)
        over = f.max_price is not None and dish.price > f.max_price
        slow = f.max_eta_minutes is not None and (
            dish.prep_minutes + travel[r.id] > f.max_eta_minutes
        )
        return (-shared, over + slow, r.cuisine not in blocked_cuisines, -dish.rating, dish.id)

    # A substitute must still be vegetarian or Jain if the request said so.
    fitting = [
        (dish, r)
        for dish, r in safe
        if (not f.veg_only or dish.veg_type == "veg") and any(w.fits_diet(dish) for w in wanted)
    ]
    picked: dict[str, tuple[Dish, Restaurant]] = {}
    for dish, r in sorted(fitting, key=closeness):
        picked.setdefault(dish.name.split(" (")[0], (dish, r))
        if len(picked) == 3:
            break
    return list(picked.values())


def _explain_empty(
    f: SearchFilters, wanted: list[Wanted], why: set[str], allergens: set[str], diet: str
) -> str:
    """State the reason in words, so an assistant does not have to work it out from counts."""
    subject = f.query or f.cuisine or "this search"
    names = ", ".join(a.replace("_", " ") for a in sorted(allergens))
    texts = {
        "allergen": f"conflict with the user's allergy ({names})",
        "diet": f"do not fit the user's {diet} diet",
        "closed_restaurant": "are at restaurants that are closed now",
        "over_price": f"cost more than ₹{f.max_price}",
        "too_slow": f"take longer than {f.max_eta_minutes} minutes",
        "other_filters": "do not fit the rating, spice or vegetarian filter of this search",
    }
    reasons = [text for key, text in texts.items() if key in why]
    if any(w.leaves_out_food for w in wanted):
        return (
            f"This search does not understand: {subject}. It can leave out allergens, but no other "
            "food. Search for what the user wants, and then pick a dish without it."
        )
    if not reasons:
        return f"No dish or restaurant in the user's city matches the words: {subject}."
    return (
        f"Nothing can be ordered for {subject}. The dishes that match {'; others '.join(reasons)}. "
        "Any other dish is a substitute that the user has not agreed to yet."
    )


def search(db: Session, user: User, f: SearchFilters) -> SearchResult:
    query, avoided = split_avoided(f.query or "")
    wanted = understand(query)
    cuisine = split_words(f.cuisine or "")
    # "dosa" means the dish, not everything at a place called Dosa Junction.
    names_place = [len(w.names) > 1 or not _is_food_word(db, "".join(w.names)) for w in wanted]
    rows = db.execute(
        select(Dish, Restaurant)
        .join(Restaurant, Dish.restaurant_id == Restaurant.id)
        .where(Restaurant.city == user.city)
    ).all()
    allergens = active_allergens(user, db.get(Cart, user.id), [*f.avoid_allergens, *avoided])
    travel = {r.id: travel_to(user, r) or 0 for r in {r.id: r for _, r in rows}.values()}
    found: list[tuple[Dish, Restaurant]] = []
    safe: list[tuple[Dish, Restaurant]] = []  # everything this user could order
    counts: Counter[str] = Counter()
    involved: set[str] = set()
    why: set[str] = set()  # the main reason of every dish that matches the words
    blockers: set[str] = set()
    blocked_cuisines: set[str] = set()

    for dish, r in rows:
        hits = matching_allergens(dish, allergens)
        fits_diet = diet_allows(user.diet, dish)
        if not hits and fits_diet and r.is_open:
            safe.append((dish, r))
        if not all(found_in(w, r.cuisine) for w in cuisine) or not any(
            _matches_words(w, dish, r, place) for w, place in zip(wanted, names_place, strict=True)
        ):
            continue
        blocked_cuisines.add(r.cuisine)
        fits_taste = _matches_taste(f, dish, r)
        if hits:
            reason = "allergen"
        elif not fits_diet:
            reason = "diet"
        elif not r.is_open:
            reason = "closed_restaurant"
        elif not fits_taste:
            reason = "other_filters"
        elif f.max_price is not None and dish.price > f.max_price:
            reason = "over_price"
        elif f.max_eta_minutes is not None and (
            dish.prep_minutes + travel[r.id] > f.max_eta_minutes
        ):
            reason = "too_slow"
        else:
            found.append((dish, r))
            continue
        why.add(reason)
        blockers.update(hits)
        if fits_taste or reason == "other_filters":
            counts[reason] += 1
            involved.update(hits)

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
        hidden=HiddenMatches(**counts, allergens_involved=sorted(involved)),
        alternatives=[
            RestaurantHit(
                restaurant=restaurant_info(r), dishes=[DishInfo(**_dish_fields(d, travel[r.id]))]
            )
            for d, r in ([] if found else _alternatives(f, wanted, safe, blocked_cuisines, travel))
        ],
        explanation=None if found else _explain_empty(f, wanted, why, blockers, user.diet),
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
