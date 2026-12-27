"""Diet and allergen rules. Pure functions with no database access."""

import re
import unicodedata
from collections.abc import Iterable
from typing import Literal, Protocol

Diet = Literal["veg", "jain", "eggetarian", "nonveg"]

KNOWN_ALLERGENS = ("dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut")

# Other names for each allergen, in English, Hinglish and Hindi. Plurals are handled in code.
_ALIASES: dict[tuple[str, ...], str] = {
    ("dairy",): (
        "dairy milk lactose cheese butter buttermilk cream curd yogurt yoghurt ghee paneer "
        "whey casein khoya mawa doodh dudh dahi makhan malai lassi raita chaas nondairy दूध "
        "दही पनीर घी मक्खन मलाई छाछ लस्सी मावा खोया क्रीम डेयरी डेरी मिल्क बटर लैक्टोज"
    ),
    ("egg",): (
        "egg eggless mayonnaise mayo albumen albumin omelette meringue anda andaa ande अंडा "
        "अंडे अंडों अण्डा अण्डे एग मेयोनीज"
    ),
    ("gluten",): (
        "gluten wheat maida atta suji sooji rava semolina barley rye malt bread celiac "
        "coeliac glutenfree seitan spelt durum bulgur couscous gehu gehun gehoon गेहूं गेहूँ "
        "गेहू मैदा आटा सूजी रवा जौ ग्लूटेन ग्लूटन ब्रेड"
    ),
    ("peanut",): (
        "peanut groundnut moongfali mungfali moongphali mungphali mungfalli mumfali singdana "
        "shengdana arachis penut मूंगफली मूँगफली मुंगफली मुँगफली मूंगफलियां सिंगदाना पीनट "
        "पीनट्स"
    ),
    ("shellfish",): (
        "shellfish prawn shrimp crab lobster crayfish crustacean clam mussel oyster squid "
        "scallop mollusc mollusk calamari octopus scampi jhinga jheenga kekda kekra झींगा "
        "झींगे झिंगा केकड़ा केकड़े प्रॉन शेलफिश"
    ),
    ("soy",): ("soy soya soybean soyabean tofu edamame miso tempeh soja soyfree सोया सोयाबीन टोफू"),
    ("tree_nut",): (
        "treenut cashew cashewnut almond walnut pistachio hazelnut pecan macadamia chestnut "
        "kaju badam akhrot pista kaaju baadam chilgoza mewa meva dryfruit nutella marzipan "
        "praline मेवा मेवे काजू बादाम अखरोट पिस्ता"
    ),
    ("peanut", "tree_nut"): "nut नट नट्स",
    # The dataset has no tag for these. They are listed so that a longer phrase still finds them.
    ("fish",): "fish machli machhli मछली",
    ("shellfish", "fish"): "seafood सीफूड",
    ("sesame",): "sesame til तिल",
    ("mustard",): "mustard sarson सरसों",
    ("coconut",): "coconut nariyal नारियल",
}
# Two words that mean something else together than they do apart.
_PAIRS: dict[str, tuple[str, ...]] = {
    "tree nut": ("tree_nut",), "ट्री नट": ("tree_nut",), "ट्री नट्स": ("tree_nut",),
    "ड्राई फ्रूट": ("tree_nut",), "ड्राई फ्रूट्स": ("tree_nut",), "moong fali": ("peanut",),
    "moong phali": ("peanut",), "mung phali": ("peanut",), "refined flour": ("gluten",),
    "purpose flour": ("gluten",), "egg plant": ("eggplant",), "cashew nut": ("tree_nut",),
    "brazil nut": ("tree_nut",), "pine nut": ("tree_nut",), "macadamia nut": ("tree_nut",),
    "almond butter": ("tree_nut",), "cashew butter": ("tree_nut",), "pea nut": ("peanut",),
    "dry fruit": ("tree_nut",), "ground nut": ("peanut",),
    "shell fish": ("shellfish",), "sea food": ("shellfish", "fish"), "peanut butter": ("peanut",),
    "almond milk": ("tree_nut",), "cashew milk": ("tree_nut",), "soy milk": ("soy",),
    "soya milk": ("soy",), "coconut milk": ("coconut",), "nut butter": ("peanut", "tree_nut"),
}  # fmt: skip


def _words(text: str) -> list[str]:
    """Lower-case words in any script. The usual \\w would cut Hindi words at their vowel signs."""
    text = unicodedata.normalize("NFC", text.lower()).replace("'s", "").replace("\u2019s", "")
    text = re.sub(r"[,;/&+\n]", " and ", text)
    return "".join(c if unicodedata.category(c)[0] in "LMN" else " " for c in text).split()


_LOOKUP = {w: names for names, words in _ALIASES.items() for w in _words(words)} | _PAIRS
_AND = frozenset("and or aur और या".split())
# Words around an allergy that do not name one, as in "severe allergy to all nuts".
_NOISE = frozenset(
    "a all applicable known koi kuch nahi null se कुछ कोई नहीं एलर्जी से allergen allergens "
    "allergic allergies allergy am any anything avoid contain containing contains free from "
    "have i in intolerance intolerant is mild mixed my na nil no none not nothing of product "
    "products severe some the to very with without".split()
)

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


def allergens_named(words: str) -> tuple[str, ...]:
    """The allergens for one known word or pair of words, also when written as a plural."""
    for form in (words, words.removesuffix("s"), words.removesuffix("es")):
        if form in _LOOKUP:
            return _LOOKUP[form]
    return ()


def _allergens_in(words: list[str]) -> set[str]:
    hits: set[str] = set()
    i = 0
    while i < len(words):
        pair = allergens_named(" ".join(words[i : i + 2])) if i + 1 < len(words) else ()
        hits.update(pair or allergens_named(words[i]))
        i += 2 if pair else 1
    unknown = "_".join(words)[:40]
    # Two Latin letters say nothing, but short Hindi names are real words.
    return hits or ({unknown} if len(unknown) > 2 or not unknown.isascii() else set())


def normalise_allergens(values: Iterable[str]) -> list[str]:
    """Map names to dataset names. Unknown names are kept, never dropped.

    An assistant may send "peanut allergy", "no milk products" or "मूंगफली" instead of a plain
    name, so every word counts. If this blocks one dish too many, that is the safe mistake.
    """
    found: set[str] = set()
    for value in values:
        part: list[str] = []
        for word in [*_words(value), "and"]:
            if word not in _AND:
                part.append(word)
                continue
            found.update(_allergens_in([w for w in part if w not in _NOISE]))
            part = []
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
    for allergen in unverified_allergens(wanted):
        words = allergen.split("_")
        # In a phrase such as "red chilli", skip words that are too short to mean much.
        if any(w.removesuffix("s") in name for w in words if len(w) > 3 or len(words) == 1):
            hits.add(allergen)
    return sorted(hits)


def diet_allows(diet: str, dish: DishLike) -> bool:
    if diet == "nonveg":
        return True
    if diet == "eggetarian":
        return dish.veg_type in ("veg", "egg")
    if diet == "jain":
        return dish.veg_type == "veg" and dish.jain_friendly
    return dish.veg_type == "veg"
