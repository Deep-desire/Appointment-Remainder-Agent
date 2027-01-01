"""A call run by a custom agent.

A language model chooses the words and the order. It cannot change a booking: it can only ask
for one of the tools below, and each change needs the customer's own clear "yes" given in answer
to a question asked after the model asked for that very change.
"""

import re
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.agent.conversation import Conversation, Stage
from app.agent.intent import Intent, is_clear_yes
from app.agent.speech_text import say_date, say_time
from app.domain.agents import (
    BOOK,
    CANCEL,
    CONFIRM,
    FAQS,
    RESCHEDULE,
    Agent,
)
from app.domain.appointments import Actor, Appointment, Customer, staff_key
from app.domain.booking import AHEAD, MIN_NOTICE, BookingError, BookingService
from app.domain.outcomes import CallResult, Outcome
from app.domain.slots import offer_two
from app.domain.storage import Conflict, SlotTaken

_NOTHING: dict[str, Any] = {"type": "object", "properties": {}}
_REASON: dict[str, Any] = {
    "type": "object",
    "properties": {"reason": {"type": "string", "description": "In a few words."}},
}


def _when(**more: str) -> dict[str, Any]:
    fields = {
        **more,
        "date": "YYYY-MM-DD",
        "time": "HH:MM, 24-hour clock",
        "doctor": "Only if they asked for someone.",
    }
    return {
        "type": "object",
        "properties": {n: {"type": "string", "description": d} for n, d in fields.items()},
        "required": [n for n in fields if n != "doctor"],
    }


_NEW = ("check_time", "book_appointment")
REREAD_AFTER = timedelta(seconds=60)
MAX_NEW = 2  # bookings one call may make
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
    (
        "check_time",
        "See whether a time is free for a new appointment. Gives other times if not.",
        _when(),
    ),
    (
        "book_appointment",
        "Book a new appointment. Use check_time first.",
        _when(name="The patient's or customer's full name.", reason="Why, in a few words."),
    ),
    ("request_callback", "Ask the team to call the person back.", _REASON),
    ("end_call", "End the call, after the person has nothing more to say.", _NOTHING),
)
_UNKNOWN_CALLER = {
    "en-IN": "Thank you for calling {business}. How can I help you?",
    "hi-IN": "{business} में फ़ोन करने के लिए धन्यवाद। मैं आपकी क्या मदद कर सकता हूँ?",
}
_CALL_BACK = "Incoming call: please call back"
_CHANGES = ("confirm_appointment", "reschedule_appointment", "cancel_appointment")
# A booking tool exists only while its capability is switched on.
_NEEDS = {
    "confirm_appointment": CONFIRM,
    "find_free_times": RESCHEDULE,
    "reschedule_appointment": RESCHEDULE,
    "cancel_appointment": CANCEL,
    "check_time": BOOK,
    "book_appointment": BOOK,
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
- Never say the same sentence twice. Once you have asked something, wait. If the person stopped
  half way, let them finish or ask only for the missing part.
- Acknowledge what they said in a few words, then ask for one thing only. Do not ask again for
  something they have already told you.
- Give names and reasons to tools in English letters.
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
        self._new = 0  # appointments booked in this call
        self._asked_to_book = False
        self._read_at: datetime | None = None  # last read of the calendar in this call
        if incoming and not has_booking:
            self.follow_up = _CALL_BACK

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
            other = (
                "you may still book a new appointment for them under their own name, but say "
                "nothing about this booking."
                if self._allowed("book_appointment")
                else "use request_callback."
            )
            parts.append(
                f"First make sure you are speaking with {self.customer.name}. Tell nothing about "
                "any booking until verify_customer gives you the details. If it is someone else, "
                f"{other}"
            )
        else:
            parts.append("We do not know this caller. There is no booking you can see or change.")
        if self.agent.never:
            parts.append("\n".join(f"- {line}" for line in self.agent.never))
        parts.append(_RULES)
        if self._allowed("book_appointment"):
            today = self._bookings.now().astimezone(self.appointment.zone)
            parts.append(
                f"Today is {say_date(today, self.appointment.zone, 'en-IN')} {today.year}.\n"
                "You can book new appointments yourself, whatever is said above about passing "
                "them to the team. Ask for their name, the reason, the date and the time. Use "
                "check_time, then book_appointment. Never say whether a time is free without "
                "check_time, and never say who else has booked. The caller is told "
                "automatically to wait while you check, so do not say it yourself. If a check is "
                "cancelled or interrupted, run it again; "
                "that is no reason to pass to the team. "
                "When a time is free and you have their name and reason, call "
                "book_appointment straight away and ask only the question it gives. Do not "
                "first ask whether to book. Wanting a new appointment is never a reason for "
                "request_callback: you book it yourself."
            )
        fixed = "\n\n".join(parts)
        return f"{self._written()[: MAX_PROMPT - len(fixed) - 2]}\n\n{fixed}"

    def _allowed(self, name: str) -> bool:
        if name in _NEW and not self.incoming:
            return False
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
            if "?" in text and ("book" in text.casefold() or "बुक" in text):
                self._asked_to_book = True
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
        if name in _NEW:
            if not self._allowed(name):
                return "You are not allowed to do that. Offer a call back from the team."
            try:
                return await self._new_booking(name, args)
            except SlotTaken:
                return "That time has just been booked. Use check_time for another."
            except (Conflict, BookingError) as error:
                return f"That could not be done: {error} Use request_callback."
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

    def _staff(self, asked: str) -> str | None:
        """The staff member meant, "" for a name we do not have, None if none is needed."""
        names = self.sector.staff
        wanted = staff_key(re.sub(r"(?i)^\s*(doctor|dr)\b\.?", "", asked))
        if not wanted:
            return names[0] if len(names) == 1 else None
        if not names:
            return asked.strip()[:80]
        return next((n for n in names if staff_key(n) == wanted), "")

    async def _new_booking(self, name: str, args: dict[str, Any]) -> str:
        zone = self.appointment.zone
        try:
            start = datetime.fromisoformat(f"{args.get('date')}T{args.get('time')}")
        except ValueError:
            return "Give the date as YYYY-MM-DD and the time as HH:MM."
        start = start.replace(tzinfo=zone)
        staff = self._staff(str(args.get("doctor") or ""))
        if staff == "":
            return f"There is nobody of that name. We have: {', '.join(self.sector.staff)}."
        free = f"free:{start}:{staff}"
        # The yes has come and this call may write, so the calendar is read afresh. Just to ask,
        # a read from the last minute will do.
        deciding = self._pending is not None and self._pending[1] == self._turn - 1
        recent = self._read_at and self._bookings.now() - self._read_at < REREAD_AFTER
        if self._bookings.refresh and (name == "check_time" or deciding or not recent):
            await self._bookings.refresh()
            self._read_at = self._bookings.now()
        sector = self.sector.sector
        minutes = self.sector.services[0].minutes if self.sector.services else 30
        who = staff_key(staff)
        if not await self._bookings.is_free(sector, start, minutes, zone, who):
            return await self._instead(start, minutes, who)
        when = f"{say_date(start, zone, self.language)} at {say_time(start, zone, self.language)}"
        if name == "check_time":
            self._pending = (free, self._turn)
            self._asked = self._asked_to_book = False
            return f"{when} is free."
        person = str(args.get("name") or "").strip()[:120]
        reason = str(args.get("reason") or "").strip()[:120]
        if not person or not reason:
            return "First ask for their name and why they are coming."
        if not self.customer.phone:
            return "Their number is hidden, so nothing can be booked. Use request_callback."
        if self._new >= MAX_NEW:
            return "No more can be booked in this call. Use request_callback."
        # A yes to the agent's own "shall I book it?", asked after the time was found free.
        offered = self._pending is not None and self._pending[0] == free and self._asked_to_book
        change = free if offered else f"book:{start}:{staff}:{person.casefold()}"
        if not self._agreed(change):
            return (
                f"Not done yet. Ask them once: shall I book {person} on {when}? "
                "After they answer, call this tool again."
            )
        customer = self.customer
        if not customer.id or customer.name.casefold() != person.casefold():
            customer = Customer(
                id=f"cus_{uuid.uuid4().hex[:20]}",
                tenant_id=self.appointment.tenant_id,
                name=person,
                phone=self.customer.phone,
            )
        item = Appointment(
            id=f"apt_{uuid.uuid4().hex[:20]}",
            tenant_id=self.appointment.tenant_id,
            sector=sector,
            customer_id=customer.id,
            staff_id=who,
            staff_name=staff,
            service=reason,
            start_utc=start,
            time_zone=self.appointment.time_zone,
            minutes=minutes,
        )
        await self._bookings.book(item, customer, key=f"{self.call_id}:{self._new}")
        self._new += 1
        if not self.has_booking:
            self.customer = customer  # so that the call history has their name
            if self.follow_up == _CALL_BACK:
                self.follow_up = None
        self.actions.append(f"Booked {person} on {when}")
        return f"Done: booked on {when}."

    async def _instead(self, start: datetime, minutes: int, staff_id: str | None) -> str:
        """Why a time cannot be booked, with the nearest ones that can."""
        zone = start.tzinfo
        assert isinstance(zone, ZoneInfo)  # noqa: S101
        now = self._bookings.now()
        if start < now + MIN_NOTICE:
            notice = MIN_NOTICE.seconds // 60
            why = f"That time is too soon: we need {notice} minutes' notice."
        elif start > now + AHEAD:
            return f"Bookings are only taken up to {AHEAD.days} days ahead."
        elif await self._bookings.is_open(self.sector.sector, start, minutes, zone):
            why = "That time is already booked."
        else:
            why = "We are not open then."
        day = start.date()
        for offset in range(8):
            other = day + timedelta(days=offset)
            free = await self._bookings.open_times(
                self.sector.sector, other, minutes, zone, staff_id
            )
            if free:
                near = sorted(sorted(free, key=lambda s: abs(s - start))[:3])
                times = ", ".join(say_time(s, zone, self.language) for s in near)
                full = "" if other == day else " Nothing is left on the day they asked for."
                return f"{why}{full} Free on {say_date(near[0], zone, self.language)}: {times}."
        return f"{why} There is nothing free in the week after. Use request_callback."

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
        self._asked = self._asked_to_book = False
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
        outcome = self.outcome or self._done or (Outcome.CONFIRMED if self._new else None)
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

    def __init__(self, appointment: Appointment, real: BookingService | None = None) -> None:
        self._item = appointment
        # Free times are read from the real bookings; nothing is written to them.
        self._real = real
        self.refresh = real.refresh if real else None

    def now(self) -> datetime:
        return self._real.now() if self._real else datetime.now(UTC)

    async def is_free(
        self, sector: str, start: datetime, minutes: int, zone: ZoneInfo, staff_id: str | None
    ) -> bool:
        if not self._real:
            return False
        return await self._real.is_free(sector, start, minutes, zone, staff_id)

    async def is_open(self, sector: str, start: datetime, minutes: int, zone: ZoneInfo) -> bool:
        if not self._real:
            return False
        return await self._real.is_open(sector, start, minutes, zone)

    async def open_times(
        self, sector: str, day: date, minutes: int, zone: ZoneInfo, staff_id: str | None
    ) -> list[datetime]:
        if not self._real:
            return []
        return await self._real.open_times(sector, day, minutes, zone, staff_id)

    async def book(self, appointment: Appointment, customer: Customer, *, key: str) -> Appointment:
        return appointment

    async def confirm(self, ident: str, **_: Any) -> Appointment:
        return self._item

    async def cancel(self, ident: str, **_: Any) -> Appointment:
        return self._item

    async def reschedule(self, ident: str, start: datetime, **_: Any) -> Appointment:
        self._item = self._item.model_copy(update={"start_utc": start})
        return self._item

    async def free_times(self, ident: str) -> list[datetime]:
        return [self._item.start_utc + timedelta(days=days) for days in (1, 2, 3, 4)]
