"""Work out the language to reply in, so the model does not have to guess."""

import re
from collections.abc import Sequence

_HINGLISH = re.compile(
    r"\b(hai|hain|haan|kar|karo|kardo|kr|krdo|kya|mein|nahi|nhi|mujhe|muje|mere|chahiye|chaiye|"
    r"khana|kuch|koi|accha|acha|achha|bhai|yaar|mangwa|mangwao|mangao|bhej|bhejo|batao|dikhao|"
    r"dhundo|wala|wali|aur|thoda|teekha|sasta|halka|jaldi|abhi|bhook|bhookh|lagi|bahut|mat|ruko|"
    r"theek|isme|dedo|de do|dijiye)\b",
    re.I,
)
_NOT_HINGLISH = re.compile(r"\b(?:chow|lo) mein\b", re.I)
# The web app sends these when a button is pressed, whatever the language of the chat.
BUTTONS = ("yes, place the order", "yes, confirm the large order")


DEFAULT = "English only, with no Hindi words except dish names"


def _language_of(message: str) -> str | None:
    """The language of one message, or None if it is too short to tell."""
    if re.search(r"[\u0900-\u097F]", message):
        return "Hindi, in Devanagari"
    if _HINGLISH.search(_NOT_HINGLISH.sub("", message)):
        return "Hinglish, in Latin letters"
    # People who write Hinglish also say "make it two" and "yes please".
    if len(message.split()) <= 4 or message.strip().lower() in BUTTONS:
        return None
    return DEFAULT


def reply_language(message: str, earlier: Sequence[str] = ()) -> str:
    """`earlier` has the user's previous messages, the newest first."""
    found = (language for text in (message, *earlier) if (language := _language_of(text)))
    return next(found, DEFAULT)
