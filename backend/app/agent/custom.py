"""A call run by a custom agent.

A language model chooses the words and the order. It cannot change a booking: it can only ask
for one of the tools below, and each change needs the customer's own clear "yes" given in answer
to a question asked after the model asked for that very change.
"""

import re
from datetime import datetime, timedelta
from typing import Any

from app.agent.conversation import Conversation, Stage
from app.agent.intent import Intent, is_clear_yes
from app.agent.speech_text import say_date, say_time
from app.domain.agents import (
    CANCEL,
    CONFIRM,
    FAQS,
    RESCHEDULE,
    Agent,
)
from app.domain.appointments import Actor, Appointment
from app.domain.booking import BookingError
from app.domain.outcomes import CallResult, Outcome
from app.domain.slots import offer_two
from app.domain.storage import Conflict, SlotTaken

_NOTHING: dict[str, Any] = {"type": "object", "properties": {}}
_REASON: dict[str, Any] = {
    "type": "object",
    "properties": {"reason": {"type": "string", "description": "In a few words."}},
}
_TOOLS: tuple[tuple[str, str, dict[str, Any]], ...] = (
    (
        "verify_customer",
        "Call after the person says they are the customer. Returns the booking details.",
        _NOTHING,
    ),
    ("confirm_appointment", "Confirm the booking.", _NOTHING),
    ("find_free_times", "Get the times the booking could move to.", _NOTHING),
    (
        "reschedule_appointment",
        "Move the booking to one of the times from find_free_times.",
        {
            "type": "object",
            "properties": {"option": {"type": "integer", "description": "1 or 2."}},
            "required": ["option"],
        },
    ),
    ("cancel_appointment", "Cancel the booking.", _REASON),
    ("request_callback", "Ask the team to call the person back.", _REASON),
    ("end_call", "End the call, after the person has nothing more to say.", _NOTHING),
)
_UNKNOWN_CALLER = {
    "en-IN": "Thank you for calling {business}. How can I help you?",
    "hi-IN": "{business} में फ़ोन करने के लिए धन्यवाद। मैं आपकी क्या मदद कर सकता हूँ?",
}
_CHANGES = ("confirm_appointment", "reschedule_appointment", "cancel_appointment")
# A booking tool exists only while its capability is switched on.
_NEEDS = {
    "confirm_appointment": CONFIRM,
    "find_free_times": RESCHEDULE,
    "reschedule_appointment": RESCHEDULE,
    "cancel_appointment": CANCEL,
}
MAX_PROMPT = 25_000  # what Deepgram accepts for its own models

_LENGTHS = {
    "short": "Keep every answer to one or two short sentences.",
    "balanced": "Answer in two or three sentences.",
    "detailed": "You may explain in up to four sentences when asked for detail.",
}
# (trait, what to say when low, what to say when high)
_TRAITS = (
    ("patience", "Keep a brisk pace.", "Be very patient and never rush them."),
    ("energy", "Sound calm and grounded.", "Sound lively and energetic."),
    ("humour", "Stay serious and businesslike.", "A little light humour is welcome."),
    ("assertiveness", "Be gentle and let them lead.", "Be decisive and guide the call."),
    ("curiosity", "Answer what is asked and no more.", "Ask a follow-up question to understand."),
)

_RULES = """
Rules that override everything above:
- This is a phone call. Answer in one or two short sentences. No lists, symbols or formatting.
- Never invent a booking, a time, a price or a fact. If you do not know, say the team will call
  back and use request_callback.
- You cannot change a booking yourself. Call the tool as soon as the person wants a change; its
  result tells you what to ask. After they answer, call the same tool again with the same values.
- Never say something was confirmed, moved or cancelled unless a tool result says so.
- Do not give medical, legal or financial advice.
"""


class AgentConversation(Conversation):
    def __init__(self, *, agent: Agent, incoming: bool, has_booking: bool, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.agent = agent
        self.incoming = incoming
        self.has_booking = has_booking
        self.language = agent.language
        self.actions: list[str] = []  # what the tools did, for the test screen
        # Whoever answers has to be checked first, always so for a call they made to us.
        self.identity_ok = has_booking and not incoming and not self.sector.identity_check
        self._last = ""  # the customer's latest words
        self._pending: tuple[str, int] | None = None  # change asked for, and at which turn
        self._asked = False  # the agent has put a question since then
        if incoming and not has_booking:
            self.follow_up = "Incoming call: please call back"

    # Words

    def _fill(self, template: str) -> str:
        item = self.appointment
        known = self.identity_ok
        later = "(told after verify_customer)"
        values = {
            "customer_name": self.customer.name if self.has_booking else "",
            "business": self.sector.business,
            "service": item.service if known else later,
            "date": say_date(item.start_utc, item.zone, self.language) if known else later,
            "time": say_time(item.start_utc, item.zone, self.language) if known else later,
        }
        filled = re.sub(r"\{(\w+)\}", lambda m: values.get(m[1], m[0]), template)
        return re.sub(r" {2,}", " ", filled).strip()

    def greeting(self) -> str:
        words = self.agent.greeting
        if not self.has_booking and "{customer_name}" in words:
            words = _UNKNOWN_CALLER[self.language]
        return f"{self._line('disclosure')} {self._fill(words)}"

    def closing(self) -> str:
        return self._fill(self.agent.closing_message) or self._script("closing")

    def _facts(self) -> str:
        item = self.appointment
        zone = item.zone
        prep = self._values().get("prep", "")
        return (
            f"Booking of {self.customer.name}: {item.service} with "
            f"{item.staff_name or self.sector.business} on "
            f"{say_date(item.start_utc, zone, self.language)} at "
            f"{say_time(item.start_utc, zone, self.language)}. Status: {item.status}. "
            f"Preparation: {prep or 'none'}"
        )

    def _style(self) -> str:
        agent = self.agent
        tone = agent.tone if not agent.second_tone else f"{agent.tone} and {agent.second_tone}"
        lines = [f"Sound {tone}.", _LENGTHS[agent.response_length]]
        for name, low, high in _TRAITS:
            level = getattr(agent.traits, name)
            if level != 3:
                lines.append(low if level < 3 else high)
        return " ".join(lines)

    def _business(self) -> str:
        profile = self.agent.business
        hours = ""
        if profile.always_open:
            hours = "Open all day, every day."
        elif profile.opens and profile.closes:
            days = ", ".join(profile.days) or "open days"
            hours = f"Open {days} from {profile.opens} to {profile.closes}."
        facts = [
            f"{label}: {value}"
            for label, value in (
                ("Phone", profile.phone),
                ("Email", profile.email),
                ("Website", profile.website),
                ("Address", profile.address or self.sector.place),
            )
            if value
        ]
        return " ".join([*facts, hours]).strip()

    def _written(self) -> str:
        """What staff wrote. It is cut first if the prompt is too long."""
        agent = self.agent
        business = agent.business.name or self.sector.business
        parts = [self._fill(agent.instructions)]
        if agent.role or agent.objective:
            parts.append(f"Your role: {agent.role}. Your goal: {agent.objective}")
        parts.append(f"You are {self._agent}, speaking for {business}. {self._business()}")
        parts.append(self._style())
        if agent.capabilities:
            parts.append(f"You are here to: {', '.join(agent.capabilities)}.")
        if agent.pronunciations:
            said = "; ".join(f'say "{p.word}" as "{p.say}"' for p in agent.pronunciations)
            parts.append(f"Pronunciation: {said}.")
        if agent.knowledge:
            parts.append(f"Facts you may use:\n{agent.knowledge}")
        if self.sector.faqs and FAQS in agent.capabilities:
            answers = "\n".join(f"Q: {f.question}\nA: {f.answer}" for f in self.sector.faqs)
            parts.append(f"Answers you may give:\n{answers}")
        return "\n\n".join(parts)

    def prompt(self) -> str:
        language = "Hindi (Devanagari)" if self.language == "hi-IN" else "English"
        parts = [
            f"Speak {language}.",
            "The person called us." if self.incoming else "We called the person.",
        ]
        if self.identity_ok:
            parts.append(self._facts())
        elif self.has_booking:
            parts.append(
                f"First make sure you are speaking with {self.customer.name}. Tell nothing about "
                "any booking until verify_customer gives you the details. If it is someone else, "
                "use request_callback."
            )
        else:
            parts.append("We do not know this caller. There is no booking you can see or change.")
        if self.agent.never:
            parts.append("\n".join(f"- {line}" for line in self.agent.never))
        parts.append(_RULES)
        fixed = "\n\n".join(parts)
        return f"{self._written()[: MAX_PROMPT - len(fixed) - 2]}\n\n{fixed}"

    def _allowed(self, name: str) -> bool:
        return name not in _NEEDS or _NEEDS[name] in self.agent.capabilities

    def tools(self) -> list[dict[str, Any]]:
        return [
            {"name": n, "description": d, "parameters": p} for n, d, p in _TOOLS if self._allowed(n)
        ]

    # What is said

    async def start(self) -> list[str]:
        self.stage = Stage.REMINDER if self.identity_ok else Stage.IDENTITY
        return self._say(self.greeting())

    async def heard(self, role: str, text: str) -> str | None:
        """Take in one line of the call. A returned line must be spoken, and then the call ends."""
        if self.ended:
            return None
        if role != "user" and role != "customer":
            # The greeting comes back from the speech service; it is already written down.
            who, before = self.transcript[-1] if self.transcript else ("", "")
            if who != "agent" or text not in before:
                self.transcript.append(("agent", text))
            self._asked = self._asked or "?" in text
            return None
        self._turn += 1
        self._last = text
        self.transcript.append(("customer", text))
        intent = self._understanding.read(text)
        if intent is Intent.STOP_CALLING:
            return self._end(Outcome.OPTED_OUT, self._line("stopped"))[-1]
        if intent is Intent.EMERGENCY and self.sector.health:
            self.follow_up = f"Possible emergency: {text[:120]}"
            return self._end(self._done or Outcome.CALLBACK_NEEDED, self._line("emergency"))[-1]
        if intent is Intent.WRONG_NUMBER:
            return self._end(Outcome.WRONG_NUMBER, self._line("apology"))[-1]
        return None

    # What the model may ask for

    async def run_tool(self, name: str, args: dict[str, Any]) -> str:
        """Returns what the model is told."""
        if self.ended:
            return "The call has ended."
        if name == "end_call":
            self.outcome = self.outcome or self._done
            self.stage = Stage.ENDED
            return "The call is ending."
        if name == "request_callback":
            reason = str(args.get("reason") or "Asked for a call back")[:200]
            self.follow_up = f"{self.follow_up}; {reason}" if self.follow_up else reason
            self.outcome = self._done or Outcome.CALLBACK_NEEDED
            self.actions.append("Asked the team to call back")
            return "The team will call them back. Tell them, then say goodbye."
        if not self.has_booking:
            return "There is no booking for this caller."
        if name == "verify_customer":
            if not self.identity_ok and not is_clear_yes(self._last):
                return f'Not verified. Ask: "Am I speaking with {self.customer.name}?"'
            self.identity_ok = True
            self.stage = Stage.REMINDER
            return self._facts()
        if not self._allowed(name):
            return "You are not allowed to do that. Offer a call back from the team."
        if not self.identity_ok:
            return "First check who you are speaking with, then use verify_customer."
        try:
            if name == "find_free_times":
                return await self._free()
            if name in _CHANGES:
                return await self._change(name, args)
        except (SlotTaken, Conflict, BookingError) as error:
            self._pending = None
            return f"That could not be done: {error}. Use find_free_times again."
        return "There is no such tool."

    async def _free(self) -> str:
        free = await self._bookings.free_times(self.appointment.id)
        self._offered = offer_two(free, skip=self._seen)
        if not self._offered:
            self.follow_up = "No free time to offer"
            return "There is no other free time. Say the team will call back."
        self._seen += self._offered
        zone = self.appointment.zone
        return " ".join(
            f"{n}: {say_date(s, zone, self.language)} at {say_time(s, zone, self.language)}."
            for n, s in enumerate(self._offered, 1)
        )

    def _agreed(self, change: str) -> bool:
        """True only if the very next thing the customer said, after we asked, was a clear yes."""
        answered = self._pending == (change, self._turn - 1) and self._asked
        if answered and is_clear_yes(self._last.casefold().replace("cancel", " ")):
            self._pending = None
            return True
        self._pending = (change, self._turn)
        self._asked = False
        return False

    async def _change(self, name: str, args: dict[str, Any]) -> str:
        zone = self.appointment.zone
        start: datetime | None = None
        if name == "reschedule_appointment":
            option = args.get("option")
            if not isinstance(option, int) or not 1 <= option <= len(self._offered):
                return "Use find_free_times first, then give option 1 or 2."
            start = self._offered[option - 1]
        what = {
            "confirm_appointment": "confirm the appointment",
            "cancel_appointment": "cancel the appointment",
            "reschedule_appointment": "move the appointment to "
            + (
                f"{say_date(start, zone, self.language)} at {say_time(start, zone, self.language)}"
                if start
                else ""
            ),
        }[name]
        if not self._agreed(f"{name}:{start}"):
            return (
                f"Not done yet. Ask them: should I {what}? Please say yes or no. "
                "After they answer, call this tool again."
            )
        ident = self.appointment.id
        if name == "confirm_appointment":
            self.appointment = await self._bookings.confirm(
                ident, actor=Actor.AGENT, key=self._key()
            )
            self._done = Outcome.CONFIRMED
        elif start:
            self.appointment = await self._bookings.reschedule(
                ident, start, actor=Actor.AGENT, key=self._key()
            )
            self._done = Outcome.RESCHEDULED
        else:
            self.appointment = await self._bookings.cancel(
                ident,
                actor=Actor.AGENT,
                key=self._key(),
                reason=str(args.get("reason") or "")[:300] or None,
            )
            self._done = Outcome.CANCELLED
        self.actions.append(f"Booking {self._done}")
        return f"Done: the booking is {self._done}."

    # What is recorded

    def result(self) -> CallResult:
        if not self.incoming:
            return super().result()
        outcome = self.outcome or self._done
        if not outcome:
            outcome = Outcome.CALLBACK_NEEDED if self.follow_up else Outcome.FAILED
        return CallResult(outcome=outcome, follow_up_reason=self.follow_up)

    @property
    def changes_the_booking(self) -> bool:
        if not self.incoming:
            return True
        # A caller who was never identified must not leave marks on someone's booking.
        return self.has_booking and self.identity_ok and bool(self.outcome or self._done)


class PracticeBookings:
    """Stands in for the booking service in a test conversation: nothing is saved."""

    def __init__(self, appointment: Appointment) -> None:
        self._item = appointment

    async def confirm(self, ident: str, **_: Any) -> Appointment:
        return self._item

    async def cancel(self, ident: str, **_: Any) -> Appointment:
        return self._item

    async def reschedule(self, ident: str, start: datetime, **_: Any) -> Appointment:
        self._item = self._item.model_copy(update={"start_utc": start})
        return self._item

    async def free_times(self, ident: str) -> list[datetime]:
        return [self._item.start_utc + timedelta(days=days) for days in (1, 2, 3, 4)]
