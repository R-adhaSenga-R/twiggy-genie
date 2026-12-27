from types import SimpleNamespace

import pytest

from app.domain.food import (
    diet_allows,
    matching_allergens,
    normalise_allergens,
    normalise_diet,
    unverified_allergens,
)
from app.domain.geo import distance_km, normalise_city, travel_minutes


def dish(name="Dish", veg_type="veg", jain=False, allergens=()):
    return SimpleNamespace(
        name=name, veg_type=veg_type, jain_friendly=jain, allergens=list(allergens)
    )


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        (["Peanuts"], ["peanut"]),
        (["nuts"], ["peanut", "tree_nut"]),
        (["tree nuts", "Tree-Nut"], ["tree_nut"]),
        (["milk", "Prawns"], ["dairy", "shellfish"]),
        (["fish"], ["fish"]),
        (["", "none"], []),
        # What assistants really send: phrases, lists, Hinglish and Hindi.
        (["peanut allergy"], ["peanut"]),
        (["No milk products", "egg whites"], ["dairy", "egg"]),
        (["severe allergy to all nuts"], ["peanut", "tree_nut"]),
        (["peanuts and dairy, soy sauce"], ["dairy", "peanut", "soy"]),
        (["shell-fish", "dry fruits"], ["shellfish", "tree_nut"]),
        (["cow's milk"], ["dairy"]),
        (["peanut butter"], ["peanut"]),  # and not dairy
        (["moongfali", "doodh"], ["dairy", "peanut"]),
        (["मूंगफली", "दूध और अंडा"], ["dairy", "egg", "peanut"]),
        (["eggplant"], ["eggplant"]),  # and not egg
    ],
)
def test_allergen_names(given, expected):
    assert normalise_allergens(given) == expected
    assert normalise_allergens(expected) == expected  # saving a profile twice changes nothing


@pytest.mark.parametrize("name", ["strawberries", "red chilli", "வேர்க்கடலை", "e621"])
def test_unknown_allergens_are_never_dropped(name):
    kept = normalise_allergens([name])
    assert len(kept) == 1 and unverified_allergens(kept) == kept


def test_allergen_without_data_is_matched_by_name():
    assert matching_allergens(dish("Fish Fry (Large)"), ["fish"]) == ["fish"]
    assert matching_allergens(dish("Idli Sambar"), ["fish"]) == []
    assert matching_allergens(dish("Chilli Paneer"), ["red_chilli"]) == ["red_chilli"]


@pytest.mark.parametrize(
    ("diet", "allowed"),
    [
        ("veg", {"veg", "jain"}),
        ("jain", {"jain"}),
        ("eggetarian", {"veg", "jain", "egg"}),
        ("nonveg", {"veg", "jain", "egg", "nonveg"}),
    ],
)
def test_diets(diet, allowed):
    dishes = {
        "veg": dish(),
        "jain": dish(jain=True),
        "egg": dish(veg_type="egg"),
        "nonveg": dish(veg_type="nonveg"),
    }
    assert {k for k, d in dishes.items() if diet_allows(diet, d)} == allowed


def test_names_are_forgiving():
    assert normalise_diet("Non-Veg") == "nonveg"
    assert normalise_city("bangalore") == "Bengaluru"
    with pytest.raises(ValueError):
        normalise_diet("vegan")


def test_distance_and_travel():
    assert distance_km(12.0, 77.0, 13.0, 77.0) == pytest.approx(111.2, abs=0.1)
    # 111.2 km x 1.3 at 25 km/h is about 347 minutes.
    assert travel_minutes(12.0, 77.0, 13.0, 77.0) == 347
