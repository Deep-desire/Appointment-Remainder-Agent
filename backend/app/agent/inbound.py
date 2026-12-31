"""A call the customer started.

A caller with an upcoming booking can settle it exactly as on a reminder call, after saying
who they are. Anyone else gets answers from the knowledge base and a call back from the team.
"""

from typing import Any

from app.agent.conversation import Conversation, Stage
from app.agent.intent import Intent, is_clear_yes
from app.domain.outcomes import CallResult, Outcome

# Hindi needs a native speaker's review, as for the other fixed lines.
_INBOUND: dict[str, tuple[str, str]] = {
    "thanks": (
        "Thank you for calling {business}. This is {agent}.",
        "{business} में फ़ोन करने के लिए धन्यवाद। मैं {agent} बोल रहा हूँ।",
    ),
    "who": ("Am I speaking with {name}?", "क्या मैं {name} से बात कर रहा हूँ?"),
    "help": ("How can I help you?", "मैं आपकी क्या मदद कर सकता हूँ?"),
    "booking": (
        "You have {service} on {date} at {time}. "
        "Would you like to confirm it, change the time, or cancel?",
        "आपकी {service} {date} को {time} पर है। आप पक्का करना चाहेंगे, समय बदलना, या रद्द करना?",
    ),
}


class InboundConversation(Conversation):
    incoming = True

    def __init__(self, *, has_booking: bool, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.has_booking = has_booking
        self._speaking_about_booking = False

    def result(self) -> CallResult:
        outcome = self.outcome or self._done
        if not outcome:
            outcome = Outcome.CALLBACK_NEEDED if self.follow_up else Outcome.FAILED
        return CallResult(outcome=outcome, follow_up_reason=self.follow_up)

    @property
    def changes_the_booking(self) -> bool:
        """False if nothing happened that should be written on the booking."""
        return self.has_booking and bool(self.outcome or self._done or self.follow_up)

    def _inbound(self, key: str) -> str:
        english, hindi = _INBOUND[key]
        return (hindi if self.language == "hi-IN" else english).format(**self._values())

    def _script(self, kind: str, **values: str) -> str:
        # The reminder script says "I am calling to remind you", which is wrong here.
        if kind == "reminder":
            return self._inbound("booking")
        return super()._script(kind, **values)

    async def start(self) -> list[str]:
        greeting = f"{self._line('disclosure')} {self._inbound('thanks')}"
        if not self.has_booking:
            self.follow_up = "Incoming call: please call back"
            return self._general(greeting)
        self.stage = Stage.IDENTITY
        return self._say(f"{greeting} {self._inbound('who')}")

    def _general(self, *first: str) -> list[str]:
        self.stage = Stage.QUESTIONS
        return self._say(*first, self._inbound("help"))

    def _identity(self, text: str, intent: Intent) -> list[str]:
        if is_clear_yes(text):
            self._speaking_about_booking = True
        elif intent is Intent.NO or intent is Intent.NOT_AVAILABLE:
            # Someone else on this number: help them, but tell them nothing about the booking.
            self.follow_up = "Incoming call from this number, from someone else"
            self.has_booking = False  # nothing about this call goes on their booking
            return self._general()
        return super()._identity(text, intent)

    async def _questions(self, text: str, intent: Intent) -> list[str]:
        if self._speaking_about_booking:
            return await super()._questions(text, intent)
        if intent in (Intent.DONE, Intent.NO):
            return self._end(Outcome.CALLBACK_NEEDED, self._script("closing"))
        # Anything that is not a question from the list is passed on to the team.
        return self._answer(text)

    async def hear(self, text: str) -> list[str]:
        # For a caller we have not identified, "change" or "cancel" are requests for the team.
        general = self.stage is Stage.QUESTIONS and not self._speaking_about_booking
        intent = self._understanding.read(text) if general else None
        urgent = (Intent.STOP_CALLING, Intent.EMERGENCY, Intent.HUMAN, Intent.WRONG_NUMBER)
        if intent is None or intent in urgent:
            return await super().hear(text)
        self._turn += 1
        self.transcript.append(("customer", text))
        self._switch_language(text)
        return await self._questions(text, intent)
