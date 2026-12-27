"""A swap must bring a different dish.

The menu has the same dish in several forms, such as "Masala Dosa" and "Masala Dosa (Large)", with
different spice levels. Asked for "something less spicy", a model likes to pick another form of the
dish that the user wants to get rid of. An instruction did not stop that, so code does.
"""

import re

_SWAP = re.compile(r"\b(?:swap|replace|switch|exchange|instead|badal\w*)\b|बदल", re.I)
# Here the user may well want another form of the same dish.
_ANOTHER_FORM = re.compile(
    r"\b(?:large|regular|combo|special|size|bigger|smaller|big|small|same dish)\b", re.I
)


def plain_name(dish: str) -> str:
    return dish.split(" (")[0].strip().lower()


def swap_block_reason(message: str, dish_id: str, name: str, in_cart: dict[str, str]) -> str | None:
    """Why this dish must not be added now, or None. `in_cart` is id and name before the message."""
    if not _SWAP.search(message) or _ANOTHER_FORM.search(message) or dish_id in in_cart:
        return None
    if plain_name(name) not in {plain_name(old) for old in in_cart.values()}:
        return None
    return (
        f"SAME_DISH: The user asked for something else, and {name} is only another form of the "
        "dish they want to swap. Add a dish with a different name that fits what they asked for."
    )
