"""Answers come only from what the business has approved.

This finds an answer by shared words. It does not translate: a question in Hindi only
matches Hindi text.
"""

import re
from collections.abc import Iterable, Sequence

from app.domain.appointments import Record, UtcDatetime
from app.domain.sectors import Faq

MAX_DOCUMENT_CHARS = 200_000
MAX_ANSWER_CHARS = 400
_WORD = re.compile(r"[\w\u0900-\u097f]+")
_FILLER = (
    "a an and are as at be before can do does for from have how i if in is it me my of on or "
    "our please the there this to we what when where which will with you your much any get "
    "क्या है हैं का की के को से में पर और या मैं आप मेरा मेरी कब कहाँ कैसे "
    "kya hai hain ka ki ke ko se me mein main aap kab kahan kaise"
)
_COMMON = frozenset(_FILLER.split())


class Document(Record):
    id: str
    sector: str
    name: str
    text: str
    enabled: bool = True
    uploaded_at: UtcDatetime


def _words(text: str) -> set[str]:
    found = {w for w in _WORD.findall(text.casefold()) if w not in _COMMON and len(w) > 1}
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in found}


def _passages(text: str) -> Iterable[str]:
    for block in re.split(r"\n\s*\n|\r\n\s*\r\n", text):
        block = " ".join(block.split())
        if block:
            yield block[:MAX_ANSWER_CHARS]


def find_answer(
    question: str, faqs: Sequence[Faq], documents: Sequence[Document]
) -> tuple[str | None, str | None]:
    """(answer, where it came from), or (None, None) if nothing is close enough."""
    asked = _words(question)
    if not asked:
        return None, None
    best: tuple[float, str, str] | None = None

    def consider(heading: str, answer: str, source: str) -> None:
        nonlocal best
        title, body = _words(heading), _words(answer)
        hits = asked & (title | body)
        score = (len(hits) + len(asked & title)) / (2 * len(asked))
        if hits and score >= 0.4 and (best is None or score > best[0]):
            best = (score, answer, source)

    for faq in faqs:
        consider(faq.question, faq.answer, f"Question: {faq.question}")
    for document in documents:
        if document.enabled:
            for passage in _passages(document.text):
                consider(passage, passage, f"Document: {document.name}")
    return (best[1], best[2]) if best else (None, None)
