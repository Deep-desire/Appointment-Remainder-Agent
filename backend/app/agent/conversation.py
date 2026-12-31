"""One reminder call. Code owns the steps; the customer's words only choose between them.

A booking is confirmed, moved or cancelled only after `is_clear_yes`, and a move or a
cancellation only after it was read back.
"""

import re
from collections.abc import Awaitable, Callable, Sequence
from datetime import datetime
from enum import StrEnum

from app.agent.intent import Intent, Understanding, is_clear_yes
from app.agent.speech_text import say_date, say_time
from app.domain.appointments import Actor, Appointment, Customer, Language
from app.domain.booking import BookingError, BookingService
from app.domain.knowledge import Document, find_answer
from app.domain.outcomes import CallResult, Outcome
from app.domain.scripts import render
from app.domain.sectors import SectorConfig
from app.domain.slots import offer_two
from app.domain.storage import Conflict, SlotTaken

MAX_MISUNDERSTANDINGS = 3

# Fixed lines that are not editable scripts. The Hindi needs a native speaker's review.
_LINES: dict[str, tuple[str, str]] = {
    "disclosure": ("I am an automated assistant.", "मैं एक ऑटोमेटेड असिस्टेंट हूँ।"),
    "which": (
        "Would you like to confirm, change the time, or cancel?",
        "आप पक्का करना चाहेंगे, समय बदलना, या रद्द करना?",
    ),
    "readback": (
        "So {date} at {time}. Shall I save that?",
        "तो {date} को {time}। क्या मैं इसे सेव कर दूँ?",
    ),
    "sure_cancel": (
        "Shall I cancel your {service} on {date}? Please say yes or no.",
        "क्या मैं {date} की आपकी {service} रद्द कर दूँ? कृपया हाँ या नहीं कहें।",
    ),
    "else": ("Is there anything else?", "क्या कुछ और पूछना है?"),
    "again": ("Sorry, I did not catch that.", "माफ़ कीजिए, मैं समझ नहीं पाया।"),
    "taken": ("Sorry, that time has just been taken.", "माफ़ कीजिए, वह समय अभी भर गया।"),
    "no_slots": (
        "I have no other free time to offer. The team will call you.",
        "अभी कोई और समय खाली नहीं है। हमारी टीम आपको फ़ोन करेगी।",
    ),
    "apology": ("Sorry to disturb you. Goodbye.", "परेशानी के लिए माफ़ी। नमस्कार।"),
    "stopped": (
        "Understood. We will not call this number again. Goodbye.",
        "ठीक है। इस नंबर पर दोबारा फ़ोन नहीं किया जाएगा। नमस्कार।",
    ),
    "callback": ("The team will call you back. Goodbye.", "हमारी टीम आपको फ़ोन करेगी। नमस्कार।"),
    "emergency": (
        "If this is an emergency, please call 112 or go to the nearest hospital now. "
        "I am alerting our team.",
        "अगर यह आपात स्थिति है, तो तुरंत 112 पर फ़ोन करें या नज़दीकी अस्पताल जाएँ। "
        "मैं हमारी टीम को सूचित कर रहा हूँ।",
    ),
}  # fmt: skip


# Asked only when the keyword rules cannot tell what was meant: (words, stage) -> intent.
Assist = Callable[[str, str], Awaitable[Intent]]


class Stage(StrEnum):
    IDENTITY = "identity"
    REMINDER = "reminder"
    OFFER = "offer"
    READBACK = "readback"
    CANCEL_REASON = "cancel_reason"
    CANCEL_SURE = "cancel_sure"
    QUESTIONS = "questions"
    ENDED = "ended"


class Conversation:
    incoming = False  # True when the customer rang us
    has_booking = True  # False for a caller we have no booking for

    def __init__(
        self,
        *,
        call_id: str,
        appointment: Appointment,
        customer: Customer,
        sector: SectorConfig,
        bookings: BookingService,
        documents: Sequence[Document],
        agent_name: str,
        understanding: Understanding,
        assist: Assist | None = None,
    ) -> None:
        self.call_id = call_id
        self.appointment = appointment
        self.customer = customer
        self.sector = sector
        self.stage = Stage.IDENTITY
        self.language: Language = customer.language or sector.languages[0]
        self.transcript: list[tuple[str, str]] = []
        self.outcome: Outcome | None = None
        self.follow_up: str | None = None
        self._bookings = bookings
        self._documents = documents
        self._agent = agent_name
        self._understanding = understanding
        self._assist = assist
        self._done: Outcome | None = None  # what has been saved during this call
        self._offered: list[datetime] = []
        self._seen: list[datetime] = []
        self._chosen: datetime | None = None
        self._reason = ""
        self._misses = 0
        self._turn = 0
        self._prompt = ""

    @property
    def changes_the_booking(self) -> bool:
        """False if nothing that happened should be written on a booking."""
        return True

    @property
    def ended(self) -> bool:
        return self.stage is Stage.ENDED

    def result(self) -> CallResult:
        """What to record. A call cut off before anything was settled counts as failed."""
        outcome = self.outcome or self._done or Outcome.FAILED
        return CallResult(outcome=outcome, follow_up_reason=self.follow_up)

    # Words

    def _line(self, key: str, **values: str) -> str:
        english, hindi = _LINES[key]
        return render(hindi if self.language == "hi-IN" else english, self._values(**values))

    def _script(self, kind: str, **values: str) -> str:
        spoken = self.sector.scripts[kind]  # type: ignore[index]
        template = spoken.hi if self.language == "hi-IN" else spoken.en
        return render(template, self._values(**values))

    def _values(self, **extra: str) -> dict[str, str]:
        item = self.appointment
        prep = next((s.prep for s in self.sector.services if s.name == item.service), None)
        return {
            "name": self.customer.name,
            "business": self.sector.business,
            "agent": self._agent,
            "service": item.service,
            "staff": item.staff_name or self.sector.business,
            "place": self.sector.place,
            "date": say_date(item.start_utc, item.zone, self.language),
            "time": say_time(item.start_utc, item.zone, self.language),
            "prep": (prep.hi if self.language == "hi-IN" else prep.en) if prep else "",
            **extra,
        }

    def _say(self, *lines: str, prompt: bool = True) -> list[str]:
        said = [line for line in lines if line]
        self.transcript += [("agent", line) for line in said]
        if prompt and said:
            self._prompt = said[-1]
        return said

    def _end(self, outcome: Outcome | None, *lines: str) -> list[str]:
        self.outcome = outcome
        self.stage = Stage.ENDED
        return self._say(*lines, prompt=False)

    # Steps

    async def start(self) -> list[str]:
        greeting = self._script("greeting")
        if self.sector.identity_check:
            return self._say(f"{self._line('disclosure')} {greeting}")
        self.stage = Stage.REMINDER
        return self._say(f"{self._line('disclosure')} {greeting}", self._script("reminder"))

    def _switch_language(self, text: str) -> None:
        if "hi-IN" in self.sector.languages and re.search(r"[\u0900-\u097f]", text):
            self.language = "hi-IN"

    async def hear(self, text: str) -> list[str]:
        if self.ended:
            return []
        self._turn += 1
        self.transcript.append(("customer", text))
        self._switch_language(text)
        intent = self._understanding.read(text)
        # Whatever the model answers, nothing changes without is_clear_yes on the words.
        if intent is Intent.UNCLEAR and self._assist and not is_clear_yes(text):
            intent = await self._assist(text, self.stage)

        if intent is Intent.STOP_CALLING:
            return self._end(Outcome.OPTED_OUT, self._line("stopped"))
        if intent is Intent.EMERGENCY and self.sector.health:
            self.follow_up = f"Possible emergency: {text[:120]}"
            return self._end(self._done or Outcome.CALLBACK_NEEDED, self._line("emergency"))
        if intent is Intent.WRONG_NUMBER:
            return self._end(Outcome.WRONG_NUMBER, self._line("apology"))
        if self.stage is Stage.IDENTITY:
            return self._identity(text, intent)
        if intent is Intent.HUMAN:
            self.follow_up = "Asked for a call back"
            return self._end(self._done or Outcome.CALLBACK_NEEDED, self._line("callback"))
        if intent is Intent.QUESTION and self.stage is not Stage.CANCEL_REASON:
            return self._answer(text)

        step = {
            Stage.REMINDER: self._reminder,
            Stage.OFFER: self._offer_reply,
            Stage.READBACK: self._readback,
            Stage.CANCEL_REASON: self._cancel_reason,
            Stage.CANCEL_SURE: self._cancel_sure,
            Stage.QUESTIONS: self._questions,
        }[self.stage]
        return await step(text, intent)

    def _identity(self, text: str, intent: Intent) -> list[str]:
        if is_clear_yes(text):
            self._misses = 0
            self.stage = Stage.REMINDER
            return self._say(self._script("reminder"))
        if intent in (Intent.NO, Intent.NOT_AVAILABLE, Intent.HUMAN):
            self.follow_up = "Could not speak to the customer"
            return self._end(Outcome.CALLBACK_NEEDED, self._line("apology"))
        return self._missed()

    def _answer(self, text: str) -> list[str]:
        answer, _ = find_answer(text, self.sector.faqs, self._documents)
        if answer is None:
            answer = self._script("unknown")
            note = f"Question: {text[:120]}"
            self.follow_up = f"{self.follow_up}; {note}" if self.follow_up else note
        prompt = self._prompt
        said = self._say(answer, prompt=False)
        return said + self._say(prompt)

    def _missed(self) -> list[str]:
        self._misses += 1
        if self._misses >= MAX_MISUNDERSTANDINGS:
            self.follow_up = self.follow_up or "Could not understand the customer"
            return self._end(self._done or Outcome.CALLBACK_NEEDED, self._line("callback"))
        prompt = self._prompt
        return self._say(self._line("again"), prompt=False) + self._say(prompt)

    def _key(self) -> str:
        return f"{self.call_id}:{self._turn}"

    async def _reminder(self, text: str, intent: Intent) -> list[str]:
        if intent is Intent.RESCHEDULE:
            return await self._offer()
        if intent is Intent.CANCEL:
            self.stage = Stage.CANCEL_REASON
            return self._say(self._script("cancel"))
        if is_clear_yes(text):
            self.appointment = await self._bookings.confirm(
                self.appointment.id, actor=Actor.AGENT, key=self._key()
            )
            self._done = Outcome.CONFIRMED
            return self._to_questions(self._script("confirmed"))
        if intent in (Intent.NO, Intent.KEEP, Intent.DONE):
            return self._say(self._line("which"))
        return self._missed()

    def _to_questions(self, line: str) -> list[str]:
        self._misses = 0
        self.stage = Stage.QUESTIONS
        return self._say(line, self._line("else"))

    async def _offer(self, *first: str) -> list[str]:
        free = await self._bookings.free_times(self.appointment.id)
        self._offered = offer_two(free, skip=self._seen)
        if not self._offered:
            self.follow_up = "No free time to offer"
            return self._end(Outcome.CALLBACK_NEEDED, *first, self._line("no_slots"))
        self._seen += self._offered
        self.stage = Stage.OFFER
        joiner = " या " if self.language == "hi-IN" else " or "
        zone = self.appointment.zone
        words = joiner.join(
            f"{say_date(s, zone, self.language)}, {say_time(s, zone, self.language)}"
            if self.language == "hi-IN"
            else f"{say_date(s, zone, self.language)} at {say_time(s, zone, self.language)}"
            for s in self._offered
        )
        return self._say(*first, self._script("reschedule", slots=words))

    async def _offer_reply(self, text: str, intent: Intent) -> list[str]:
        pick = {Intent.FIRST: 0, Intent.SECOND: 1}.get(intent)
        if pick is not None and pick < len(self._offered):
            self._chosen = self._offered[pick]
        elif len(self._offered) == 1 and is_clear_yes(text):
            self._chosen = self._offered[0]
        elif intent in (Intent.OTHER_TIME, Intent.NO, Intent.RESCHEDULE):
            return await self._offer()
        elif intent is Intent.KEEP:
            self.stage = Stage.REMINDER
            return self._say(self._script("reminder"))
        elif intent is Intent.CANCEL:
            self.stage = Stage.CANCEL_REASON
            return self._say(self._script("cancel"))
        else:
            return self._missed()
        self._misses = 0
        self.stage = Stage.READBACK
        zone = self.appointment.zone
        return self._say(
            self._line(
                "readback",
                date=say_date(self._chosen, zone, self.language),
                time=say_time(self._chosen, zone, self.language),
            )
        )

    async def _readback(self, text: str, intent: Intent) -> list[str]:
        if is_clear_yes(text):
            assert self._chosen  # noqa: S101
            try:
                self.appointment = await self._bookings.reschedule(
                    self.appointment.id, self._chosen, actor=Actor.AGENT, key=self._key()
                )
            except (SlotTaken, Conflict, BookingError):
                return await self._offer(self._line("taken"))
            self._done = Outcome.RESCHEDULED
            return self._to_questions(self._script("rescheduled"))
        if intent in (Intent.NO, Intent.OTHER_TIME, Intent.RESCHEDULE):
            return await self._offer()
        return self._missed()

    async def _cancel_reason(self, text: str, intent: Intent) -> list[str]:
        if intent is Intent.KEEP:
            self.stage = Stage.REMINDER
            return self._say(self._script("reminder"))
        if intent is Intent.RESCHEDULE:
            return await self._offer()
        self._reason = "" if intent in (Intent.NO, Intent.YES) else text[:300]
        self.stage = Stage.CANCEL_SURE
        return self._say(self._line("sure_cancel"))

    async def _cancel_sure(self, text: str, intent: Intent) -> list[str]:
        yes = is_clear_yes(text.casefold().replace("cancel", " "))
        if yes:
            self.appointment = await self._bookings.cancel(
                self.appointment.id,
                actor=Actor.AGENT,
                key=self._key(),
                reason=self._reason or None,
            )
            self._done = Outcome.CANCELLED
            return self._to_questions(self._script("cancelled"))
        if intent in (Intent.NO, Intent.KEEP, Intent.DONE):
            self.stage = Stage.REMINDER
            return self._say(self._script("reminder"))
        return self._missed()

    async def _questions(self, text: str, intent: Intent) -> list[str]:
        if intent in (Intent.DONE, Intent.NO, Intent.YES):
            return self._end(self._done, self._script("closing"))
        if intent is Intent.RESCHEDULE and self._done is not Outcome.CANCELLED:
            return await self._offer()
        return self._missed()
