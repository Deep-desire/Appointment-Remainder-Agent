"""What the customer meant, and whether it was a clear "yes".

`is_clear_yes` is plain code on purpose: no model can turn an unclear answer into consent.
"""

import re
from enum import StrEnum
from typing import Protocol


class Intent(StrEnum):
    YES = "yes"
    NO = "no"
    RESCHEDULE = "reschedule"
    CANCEL = "cancel"
    KEEP = "keep"
    FIRST = "first"
    SECOND = "second"
    OTHER_TIME = "other_time"
    WRONG_NUMBER = "wrong_number"
    NOT_AVAILABLE = "not_available"
    HUMAN = "human"
    STOP_CALLING = "stop_calling"
    EMERGENCY = "emergency"
    QUESTION = "question"
    DONE = "done"
    UNCLEAR = "unclear"


class Understanding(Protocol):
    def read(self, text: str) -> Intent: ...


def _words(text: str) -> str:
    """Lower case, punctuation gone, padded so that whole words can be searched for."""
    cleaned = re.sub(r"[^\w\u0900-\u097f' ]+", " ", text.casefold())
    return f" {' '.join(cleaned.split())} "


def _has(text: str, *phrases: str) -> bool:
    return any(f" {p} " in text for p in phrases)


_YES = (
    "yes", "yeah", "yep", "sure", "ok", "okay", "correct", "right", "confirm", "confirmed",
    "i am coming", "i will come", "haan", "han", "ha", "ji", "theek", "thik", "bilkul", "pakka",
    "हाँ", "हां", "जी", "ठीक", "बिल्कुल", "पक्का", "सही",
)  # fmt: skip
_HEDGE = (
    "no", "not", "don't", "dont", "never", "maybe", "perhaps", "think", "wait", "but", "sure not",
    "nahi", "nahin", "mat", "shayad", "lekin", "ruko", "नहीं", "मत", "शायद", "लेकिन", "रुको",
)  # fmt: skip


def is_clear_yes(text: str) -> bool:
    words = _words(text)
    return _has(words, *_YES) and not _has(words, *_HEDGE) and "?" not in text


# The first match wins, so the ones that must never be missed come first.
_RULES: tuple[tuple[Intent, tuple[str, ...]], ...] = (
    (
        Intent.EMERGENCY,
        (
            "emergency", "chest pain", "cannot breathe", "can't breathe", "bleeding heavily",
            "unconscious", "severe pain", "accident", "इमरजेंसी", "सीने में दर्द", "साँस नहीं",
            "बेहोश", "बहुत दर्द", "seene mein dard", "saans nahi", "behosh",
        ),
    ),
    (
        Intent.STOP_CALLING,
        (
            "stop calling", "do not call", "don't call", "dont call", "remove my number",
            "phone mat karna", "call mat karo", "call mat karna", "फ़ोन मत", "फोन मत",
            "कॉल मत",
        ),
    ),
    (
        Intent.WRONG_NUMBER,
        ("wrong number", "galat number", "गलत नंबर", "ग़लत नंबर", "no such person"),
    ),
    (
        Intent.HUMAN,
        (
            "person", "human", "someone", "staff", "receptionist", "call me later",
            "call back", "busy", "baad mein", "insaan", "बाद में", "व्यस्त", "इंसान",
        ),
    ),
    (Intent.NOT_AVAILABLE, ("not here", "not available", "not at home", "घर पर नहीं")),
    (Intent.KEEP, ("keep it", "keep", "rehne do", "rehne dijiye", "रहने दीजिए", "रहने दो")),
    (
        Intent.RESCHEDULE,
        (
            "reschedule", "change", "another time", "another day", "move", "postpone", "later date",
            "badal", "samay badal", "बदल", "बदलना", "बदलें", "दूसरा समय", "आगे बढ़ा",
        ),
    ),
    (Intent.CANCEL, ("cancel", "cancel it", "radd", "रद्द", "कैंसल", "नहीं आ पाऊँगा")),
    (Intent.OTHER_TIME, ("neither", "none", "some other", "koi aur", "कोई और", "दोनों नहीं")),
    (Intent.FIRST, ("first", "first one", "pehla", "pahla", "पहला", "पहले वाला")),
    (Intent.SECOND, ("second", "second one", "doosra", "dusra", "दूसरा", "दूसरे वाला")),
    (
        Intent.DONE,
        (
            "no thanks", "no thank you", "nothing", "that's all", "bye", "goodbye", "bas",
            "धन्यवाद", "बस", "कुछ नहीं",
        ),
    ),
)  # fmt: skip
_QUESTION_STARTS = (
    "what", "when", "where", "how", "can", "do", "does", "is", "are", "will", "kya", "kab",
    "kahan", "kitna", "क्या", "कब", "कहाँ", "कितना", "कैसे",
)  # fmt: skip


class RulesUnderstanding:
    """Keyword rules for English, Hindi and Hinglish. No model and no network."""

    def read(self, text: str) -> Intent:
        words = _words(text)
        for intent, phrases in _RULES:
            if _has(words, *phrases):
                return intent
        if is_clear_yes(text):
            return Intent.YES
        if "?" in text or words.strip().split(" ")[0] in _QUESTION_STARTS:
            return Intent.QUESTION
        if _has(words, "no", "nahi", "nahin", "नहीं"):
            return Intent.NO
        return Intent.UNCLEAR
