"""Diet and allergen rules. Pure functions with no database access."""

import re
from collections.abc import Iterable
from typing import Literal, Protocol

Diet = Literal["veg", "jain", "eggetarian", "nonveg"]

KNOWN_ALLERGENS = ("dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut")

_ALIASES: dict[str, tuple[str, ...]] = {
    "dairy": ("milk", "lactose", "cheese", "butter", "cream", "curd", "ghee", "paneer"),
    "egg": ("eggs",),
    "gluten": ("wheat", "maida"),
    "peanut": ("peanuts", "groundnut", "groundnuts"),
    "shellfish": ("prawn", "prawns", "shrimp", "shrimps", "crab", "crabs", "lobster"),
    "soy": ("soya", "soybean", "soybeans", "tofu"),
    "tree_nut": (
        "tree_nuts", "treenut", "treenuts", "cashew", "cashews", "almond", "almonds",
        "walnut", "walnuts", "pistachio", "pistachios",
    ),
}  # fmt: skip
_LOOKUP: dict[str, tuple[str, ...]] = {
    alias: (name,) for name, aliases in _ALIASES.items() for alias in (name, *aliases)
}
_LOOKUP |= {"nut": ("peanut", "tree_nut"), "nuts": ("peanut", "tree_nut")}
_LOOKUP["seafood"] = ("shellfish", "fish")

_DIETS: dict[str, Diet] = {
    "veg": "veg", "vegetarian": "veg", "jain": "jain", "egg": "eggetarian",
    "eggetarian": "eggetarian", "nonveg": "nonveg", "nonvegetarian": "nonveg",
}  # fmt: skip


class DishLike(Protocol):
    name: str
    veg_type: str
    jain_friendly: bool
    allergens: list[str]


def normalise_diet(value: str) -> Diet:
    key = re.sub(r"[^a-z]", "", value.lower())
    if key not in _DIETS:
        raise ValueError("diet must be one of: veg, jain, eggetarian, nonveg")
    return _DIETS[key]


def normalise_allergens(values: Iterable[str]) -> list[str]:
    """Map common names to dataset names. Unknown names are kept, never dropped."""
    found: set[str] = set()
    for value in values:
        key = re.sub(r"[^a-z]+", "_", value.lower()).strip("_")
        if len(key) > 2 and key not in ("none", "nil"):
            found.update(_LOOKUP.get(key, (key[:40],)))
    return sorted(found)


def unverified_allergens(allergens: Iterable[str]) -> list[str]:
    return sorted(set(allergens) - set(KNOWN_ALLERGENS))


def matching_allergens(dish: DishLike, allergens: Iterable[str]) -> list[str]:
    """Allergens that rule this dish out.

    The dataset has no tag for some allergens, such as fish. For those we also
    compare the word with the dish name, so "Fish Fry" is still blocked.
    """
    wanted = set(allergens)
    hits = wanted & set(dish.allergens)
    name = dish.name.lower()
    hits |= {a for a in unverified_allergens(wanted) if a.replace("_", " ").rstrip("s") in name}
    return sorted(hits)


def diet_allows(diet: str, dish: DishLike) -> bool:
    if diet == "nonveg":
        return True
    if diet == "eggetarian":
        return dish.veg_type in ("veg", "egg")
    if diet == "jain":
        return dish.veg_type == "veg" and dish.jain_friendly
    return dish.veg_type == "veg"
