"""Decide in code whether the agent may place an order now.

Two rules, and both must hold:
1. The confirmation id was issued in an earlier turn, so the user has seen the preview and replied.
2. That reply is a clear yes and nothing else, in English, Hinglish or Hindi. Every word must be a
   known word of agreement. So "yes tomorrow", "yes, I am allergic to nuts", "ok make it two" and
   "ji nahi" are not a yes, and no list of all the ways to say no is needed.

The second rule only ever refuses. If it is wrong, Genie asks again, which is the safe mistake.
"""

import re
import unicodedata

MAX_WORDS = 12

# Say yes.
_YES = """
yes yess yep yea yeah yup yaa ya y ok okay okey okie k kk sure confirm confirmed approved agreed
proceed definitely absolutely certainly fine alright done perfect great good cool nice super correct
go ahead|go for it|do it|do that|book it|order it|order this|order now|order please|please order
place it|place order|place the order|place my order|place this order|confirm it|confirm order
confirm the order|confirm my order|i confirm|i agree|i am sure|i'm sure|let's do it|let's go
of course|sure thing|sounds good|sounds great|looks good|looks great|looks fine|looks good to me
all good|all right|that's fine|that is fine|that's good|that's correct|that's perfect|that's ok
that's okay|this is fine|this is good|this is perfect|it's ok|it's fine|it's good|works for me
that works|why not|please do|just do it|yes i do|i want it|i'll take it|get it|send it
yes thanks|yes thank you|that's right|that's what i want|this looks good|everything looks good
haan haa han ha hn haanji hanji hnji ji jee bilkul zaroor jaroor pakka theek thik chalega
sahi hai|theek hai|thik hai|theek h|thik h|kar do|kardo|kar de|kar dijiye|kar lo|kar dena|kr do|krdo
kr dijiye|karo|kariye|kijiye|mangwa do|mangwa dijiye|mangwa lo|mangwao|manga do|bhej do|bhej dijiye
order karo|order kar do|order kar de|order kardo|order kar dijiye|order kr do|order laga do
final karo|final kar do|place kar do|laga do|bhejo|mangao|ye theek hai|yeh theek hai|sab theek hai
chalo|yahi kar do|yahi chahiye
हाँ हां हा यस जी ओके ठीक बिल्कुल बिलकुल ज़रूर जरूर पक्का कन्फर्म चलेगा
ठीक है|सही है|कर दो|कर दीजिए|कर दीजिये|कर दें|करो|मंगवा दो|मँगवा दो|मंगा दो|भेज दो|ऑर्डर करो
ऑर्डर कर दो|ऑर्डर कर दीजिए|आर्डर कर दो|कन्फर्म करो|लगा दो|चलो|यही कर दो
"""
# Add nothing to a yes and take nothing away.
_POLITE = """
please pls plz genie bro sir bhai yaar and so then accha acha achha phir toh na hai jaldi abhi
the order|this order|my order|the large order|right away|no problem|no issue
भाई प्लीज कृपया अच्छा तो अब अभी जल्दी
"""
# Requests that Twiggy cannot act on. They do not change the order. Allergies are not in this list.
_EXTRAS = r"no (?:onions?|garlic|cutlery|spoons?|plastic|bag)"


def _alternatives(text: str) -> str:
    """One word each, or phrases between bars. Longer ones first."""
    phrases = [
        phrase
        for line in unicodedata.normalize("NFC", text).strip().splitlines()
        for part in line.split("|")
        for phrase in ([part.strip()] if "|" in line else part.split())
    ]
    return "|".join(re.escape(p) for p in sorted({*phrases}, key=len, reverse=True))


_IS_YES = re.compile(rf"(?<!\S)(?:{_alternatives(_YES)})(?!\S)")
_ONLY_AGREES = re.compile(
    rf"(?:(?:{_alternatives(_YES)}|{_alternatives(_POLITE)}|{_EXTRAS})(?:\s|$))+"
)


def _clean(message: str) -> str:
    """Lower-case words with single spaces. Any other sign, such as an emoji, stays a word."""
    text = unicodedata.normalize("NFC", message.lower()).replace("’", "'")
    text = re.sub("[\ufe0f\U0001f3fb-\U0001f3ff]", "", text)  # colours and styles of an emoji
    text = re.sub("[👍👌✅✔💯]", " yes ", text)
    text = re.sub("[🙏😊🙂😀😋🎉❤]", " ", text)
    text = "".join(
        " " if unicodedata.category(c)[0] in "PZC" and c not in "'?" else c for c in text
    )
    text = re.sub(r"([a-z])\1{2,}", r"\1", text)  # "yesss", "okkk"
    return " ".join(text.split())


def refuses_consent(message: str) -> bool:
    text = _clean(message)
    if len(text.split()) > MAX_WORDS or text == "ha ha" or text.startswith("na "):  # "na ji"
        return True
    return not (_ONLY_AGREES.fullmatch(text) and _IS_YES.search(text))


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
        return (
            "USER_DID_NOT_SAY_YES: The latest message is not a clear yes, or it asks for more. "
            "Reply to it instead. If the user seems to agree, ask them to answer with just yes."
        )
    return None
