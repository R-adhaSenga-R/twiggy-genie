"""What the words of a search mean. Pure functions with no database access.

People and assistants write "non-veg biryani", "idli or dosa" or "something sweet, no nuts or
prawns". No dish has such a name, so these words must become filters.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from app.domain.food import allergens_named


class Dish(Protocol):
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int


# Words that describe a dish rather than name it.
_DIETS: dict[str, Callable[[Dish], bool]] = {
    "jain": lambda d: d.jain_friendly,
    "veg": lambda d: d.veg_type == "veg",
}
_TRAITS: dict[str, Callable[[Dish], bool]] = _DIETS | {
    "nonveg": lambda d: d.veg_type == "nonveg",
    "spicy": lambda d: d.spice_level >= 3,
    "mild": lambda d: d.spice_level <= 1,
    "milder": lambda d: d.spice_level <= 2,
}
# Phrases that mean something else than their words do one by one.
_PHRASES = (
    (r"\bnon[- ]?veg(?:etarian)?\b", "nonveg"),
    (r"\b(?:pure[- ])?(?:veg|veggie|vegetables?|vegetarian)\b", "veg"),
    (r"\begg-?less\b", "without egg"),
    (r"\b(?:less|not (?:too|very|so)) (?:spicy|spice|hot)\b", "milder"),
    (r"\b(?:non|not|no|without)[- ](?:spicy|spice|hot)\b", "mild"),
    (
        r"\b(?:allergic to|nothing with|not containing|free (?:from|of)|excluding|minus)\b",
        "without",
    ),
    (r"\b(?:w/o|bina)\b", "without"),
)
_FILLER = frozenset(
    "a am an and any best but breakfast delicious dinner dish find food for friendly from get "
    "give good i in light lunch me meal menu my near need nice now of one order people please "
    "portion show some something tasty the to today tonight two want with".split()
)
# Kinds of food that people name differently from the dataset.
OTHER_NAMES = {"sweet": "dessert", "mithai": "dessert", "chaat": "street", "snack": "street"}

# What is left of "no chicken". This search can leave out allergens, but no other food.
_NOT = frozenset({"no", "not", "non", "without", "except", "avoid"})

_JOINS = frozenset({"and", "or", "nor", "&", ",", "/"})
_AVOID_BEFORE = frozenset({"no", "without", "avoid", "avoiding", "non"})  # "no peanuts or dairy"
_AVOID_AFTER = frozenset({"free", "allergy", "allergies", "intolerant", "intolerance"})
_PLAIN = frozenset("dairy egg gluten milk nut nuts peanut peanuts shellfish soy wheat".split())


def split_words(text: str) -> list[str]:
    """Lower-case words without a plural ending, so "biryanis" finds "Biryani"."""
    words = [w.strip(".,!?'\"()").lower() for w in text.split()]
    return [re.sub(r"(?<=sh)es$|(?<=ch)es$|(?<=\w{3})s$", "", w) for w in words if w]


def _name_list(tokens: list[str], i: int) -> tuple[list[str], list[str], int]:
    """Allergens named from position i, as in "peanuts, soy or any dairy".

    Returns the allergens, the words used for them, and the position after the list.
    """
    allergens: list[str] = []
    used: list[str] = []
    end, sure = i, True
    while True:
        while i < len(tokens) and tokens[i] in ("any", "no", "without", "all"):
            i += 1
        size = 0
        for n in (1, 2):
            if i + n <= len(tokens) and allergens_named(" ".join(tokens[i : i + n])):
                size = n
        following = tokens[i + size] if i + size < len(tokens) else ","
        # After "and" or a comma, the word can also start the name of the dish, as in "no nuts,
        # egg biryani". There it counts only if nothing else follows it.
        if not size or not (sure or following in _JOINS | _AVOID_AFTER):
            return allergens, used, end
        used.append(" ".join(tokens[i : i + size]))
        allergens += allergens_named(used[-1])
        end = i = i + size
        joins = []
        while i < len(tokens) and tokens[i] in _JOINS:
            joins.append(tokens[i])
            i += 1
        if not joins:
            # "no milk egg or nuts": a list without commas, if it goes on after the next word.
            if i + 1 >= len(tokens) or tokens[i + 1] not in _JOINS:
                return allergens, used, end
        sure = "or" in joins or "nor" in joins


def split_avoided(query: str) -> tuple[str, list[str]]:
    """Take allergens out of a query, so that "gluten-free dosa" can never return gluten.

    Words such as "sugar-free" stay in the query, because we have no data for them.
    """
    text = query.lower()
    for pattern, meaning in _PHRASES:
        text = re.sub(pattern, meaning, text)
    tokens = [t.strip(".!?'\"()") for t in re.findall(r"[,&/]|[^\s,&/-]+", text)]
    kept: list[str] = []
    avoided: list[str] = []
    i = 0
    while i < len(tokens):
        before = tokens[i] in _AVOID_BEFORE
        allergens, used, end = _name_list(tokens, i + before)
        after = end < len(tokens) and tokens[end] in _AVOID_AFTER and _PLAIN.issuperset(used[:-1])
        if allergens and (before or after):
            avoided += allergens
            i = end + after
        else:
            kept.append(tokens[i])
            i += 1
    return " ".join(kept), avoided


@dataclass(frozen=True)
class Wanted:
    """One side of an "or": words that name the food or the place, and traits of the dish."""

    names: tuple[str, ...]
    traits: tuple[str, ...]

    @property
    def leaves_out_food(self) -> bool:
        return not _NOT.isdisjoint(self.names)

    def fits(self, dish: Dish) -> bool:
        return not self.leaves_out_food and all(_TRAITS[t](dish) for t in self.traits)

    def fits_diet(self, dish: Dish) -> bool:
        return all(_DIETS[t](dish) for t in self.traits if t in _DIETS)


def understand(query: str) -> list[Wanted]:
    """Read a query from which split_avoided has already taken the allergens."""
    sides = []
    for side in re.split(r"\bor\b|/", query):
        words = [w for w in split_words(re.sub(r"[,&]", " ", side)) if w not in _FILLER]
        if words or not sides:
            names = tuple(w for w in words if w not in _TRAITS and w != "hot")
            traits = [w for w in words if w in _TRAITS]
            if "hot" in words and not names:  # "something hot", but not "hot gulab jamun"
                traits.append("spicy")
            sides.append(Wanted(names, tuple(traits)))
    return sides


def found_in(word: str, text: str) -> bool:
    """Whether a word of the text starts with this word. Numbers must match in full."""
    tokens = re.findall(r"\w+", text.lower())
    return word in tokens if word.isdigit() else any(t.startswith(word) for t in tokens)
