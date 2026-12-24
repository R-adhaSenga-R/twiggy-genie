"""Work out the language to reply in, so the model does not have to guess."""

import re

_HINGLISH = re.compile(
    r"\b(hai|hain|haan|kar|karo|kardo|kya|mein|nahi|mujhe|muje|chahiye|khana|kuch|accha|acha|"
    r"bhai|yaar|mangwa|bhej|batao|dikhao|wala|wali|aur|thoda|teekha|jaldi|abhi|bhookh|mat|ruko)\b",
    re.I,
)


def reply_language(message: str, first_turn: bool) -> str:
    if re.search(r"[\u0900-\u097F]", message):
        return "Hindi, in Devanagari"
    if _HINGLISH.search(message):
        return "Hinglish, in Latin letters"
    if len(message.split()) <= 2 and not first_turn:  # "ok", "yes": too short to tell
        return "the same language as your last reply"
    return "English only, with no Hindi words except dish names"
