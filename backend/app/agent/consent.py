"""Decide in code whether the agent may place an order now.

Two rules, and both must hold:
1. The confirmation id was issued in an earlier turn, so the user has seen the preview and replied.
2. That reply is not clearly a "no", a "wait" or a question.

The second rule only ever refuses. If it is wrong, Genie asks again, which is the safe mistake.
"""

import re

_YES = re.compile(
    r"\b(yes|yep|yeah|yup|sure|ok|okay|confirm(ed)?|go ahead|do it|place (it|the order)|order it"
    r"|haa?n|ji|theek hai|thik hai|kar ?do|kardo|mangwa ?do|bilkul)\b"
)
_STOP = re.compile(r"\b(don'?t|do not|cancel|wait|stop|hold on|not yet|mat|ruko|abhi nahi)\b")
_NO = re.compile(r"\b(no|nope|nah|not|nahi|nahin)\b")


def refuses_consent(message: str) -> bool:
    text = message.lower().replace("’", "'")
    if _STOP.search(text):
        return True
    return not _YES.search(text) and bool(_NO.search(text) or "?" in text)


def order_block_reason(
    confirmation_id: str, issued: dict[str, int], turn: int, message: str
) -> str | None:
    """Why place_order must not run now, or None if it may."""
    if confirmation_id not in issued:
        return "CONFIRMATION_UNKNOWN: Call preview_order and show the preview to the user first."
    if issued[confirmation_id] >= turn:
        return (
            "USER_HAS_NOT_CONFIRMED: The user has not replied since this confirmation id was "
            "issued. Show them the preview and ask for a yes. Do not call place_order again now."
        )
    if refuses_consent(message):
        return "USER_DID_NOT_SAY_YES: The latest message is not a clear yes. Reply to it instead."
    return None
