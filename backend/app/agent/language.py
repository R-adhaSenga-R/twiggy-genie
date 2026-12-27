"""Work out the language to reply in, so the model does not have to guess."""

import re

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


def reply_language(message: str, first_turn: bool) -> str:
    if re.search(r"[\u0900-\u097F]", message):
        return "Hindi, in Devanagari"
    if _HINGLISH.search(_NOT_HINGLISH.sub("", message)):
        return "Hinglish, in Latin letters"
    too_short = len(message.split()) <= 2 or message.strip().lower() in BUTTONS
    if too_short and not first_turn:  # "ok", "yes": too short to tell
        return "the same language as your last reply"
    return "English only, with no Hindi words except dish names"
