"""Scripted calls: what the customer says, and what must have happened to the booking."""

from typing import Any

import pytest

from app.agent.conversation import Conversation
from app.agent.intent import Intent, RulesUnderstanding, is_clear_yes
from app.core.sector_config import load_sectors
from app.domain.appointments import Status
from app.domain.booking import BookingService
from app.domain.outcomes import Outcome
from app.repositories.memory import MemoryStore
from tests.factories import appointment, customer, ist

SECTORS = load_sectors()
NOW = ist(4, 11)


class Call:
    def __init__(
        self, sector: str = "dental", language: str = "en-IN", assist: Any = None, **changes: Any
    ) -> None:
        self.config = SECTORS[sector]
        self.store = MemoryStore()
        self.bookings = BookingService(
            self.store, self.store, rules_for=lambda _: self.config.rules(), clock=lambda: NOW
        )
        self.changes = changes
        self.language = language
        self.assist = assist
        self.talk: Conversation

    async def start(self) -> "Call":
        await self.store.save_customer(customer(language=self.language))
        item = appointment(sector=self.config.sector, **self.changes)
        await self.store.commit(item, take=(), release=())
        self.talk = Conversation(
            call_id="call_1",
            appointment=(await self.store.get_appointment("apt_1")),  # type: ignore[arg-type]
            customer=(await self.store.get_customer("cus_1")),  # type: ignore[arg-type]
            sector=self.config,
            bookings=self.bookings,
            documents=[],
            agent_name="Aryan",
            understanding=RulesUnderstanding(),
            assist=self.assist,
        )
        await self.talk.start()
        return self

    async def say(self, *lines: str) -> str:
        said: list[str] = []
        for line in lines:
            said = await self.talk.hear(line)
        return " ".join(said)

    async def booking(self) -> Any:
        return await self.store.get_appointment("apt_1")


async def test_no_detail_is_told_before_the_right_person_answers() -> None:
    call = await Call().start()
    opening = call.talk.transcript[0][1]
    assert "Test Person" in opening
    assert "Teeth cleaning" not in opening
    assert "Teeth cleaning" in await call.say("yes speaking")


async def test_confirms_after_a_clear_yes() -> None:
    call = await Call().start()
    heard = await call.say("yes", "yes I am coming")
    assert (await call.booking()).status is Status.CONFIRMED
    assert "confirmed" in heard
    await call.say("no thank you")
    assert call.talk.ended
    assert call.talk.outcome is Outcome.CONFIRMED


@pytest.mark.parametrize(
    "answer", ["maybe", "I am not sure", "hmm", "yes... no wait", "I think so"]
)
async def test_nothing_changes_without_a_clear_yes(answer: str) -> None:
    call = await Call().start()
    await call.say("yes", answer)
    assert (await call.booking()).status is Status.PENDING


async def test_moves_only_after_reading_the_new_time_back() -> None:
    call = await Call().start()
    offered = await call.say("yes", "can we change the time")
    assert offered.count(" at ") >= 2
    read_back = await call.say("the first one")
    assert "?" in read_back
    assert (await call.booking()).start_utc == ist(5, 14)  # not yet
    await call.say("yes")
    moved = await call.booking()
    assert moved.status is Status.RESCHEDULED and moved.start_utc != ist(5, 14)


async def test_saying_no_to_the_read_back_moves_nothing() -> None:
    call = await Call().start()
    await call.say("yes", "reschedule", "second", "no")
    assert (await call.booking()).start_utc == ist(5, 14)


async def test_cancels_only_after_a_clear_yes() -> None:
    call = await Call().start()
    await call.say("yes", "cancel it", "I am travelling")
    assert (await call.booking()).status is Status.PENDING
    await call.say("yes cancel")
    booking = await call.booking()
    assert booking.status is Status.CANCELLED
    assert booking.cancel_reason == "I am travelling"


async def test_the_customer_can_keep_the_booking() -> None:
    call = await Call().start()
    await call.say("yes", "cancel", "keep it", "yes")
    assert (await call.booking()).status is Status.CONFIRMED


async def test_hindi_works_too() -> None:
    call = await Call(language="hi-IN").start()
    await call.say("हाँ जी", "हाँ पक्का")
    assert (await call.booking()).status is Status.CONFIRMED


async def test_a_wrong_number_hears_nothing_and_is_flagged() -> None:
    call = await Call().start()
    heard = await call.say("wrong number")
    assert call.talk.ended and call.talk.outcome is Outcome.WRONG_NUMBER
    assert "Teeth" not in heard


async def test_stop_calling_is_honoured_at_any_point() -> None:
    call = await Call().start()
    await call.say("yes", "stop calling me")
    assert call.talk.ended and call.talk.outcome is Outcome.OPTED_OUT


async def test_an_emergency_alerts_the_team_in_health_sectors() -> None:
    call = await Call().start()
    heard = await call.say("yes", "I have severe chest pain")
    assert "112" in heard
    assert call.talk.ended and "emergency" in (call.talk.follow_up or "").lower()


async def test_asking_for_a_person_makes_a_call_back_task() -> None:
    call = await Call().start()
    await call.say("yes", "I want to talk to a person")
    assert call.talk.outcome is Outcome.CALLBACK_NEEDED


async def test_answers_a_known_question_and_carries_on() -> None:
    call = await Call().start()
    heard = await call.say("yes", "is parking available?")
    assert "parking" in heard.lower() and not call.talk.ended
    await call.say("yes")
    assert (await call.booking()).status is Status.CONFIRMED


async def test_an_unknown_question_goes_to_the_team() -> None:
    call = await Call().start()
    await call.say("yes", "do you sell bicycles?")
    assert "bicycles" in (call.talk.follow_up or "")


async def test_gives_up_politely_after_three_misunderstandings() -> None:
    call = await Call().start()
    await call.say("yes", "blah", "qwerty", "zzz")
    assert call.talk.ended and call.talk.outcome is Outcome.CALLBACK_NEEDED


async def test_optional_identity_goes_straight_to_the_reminder() -> None:
    call = Call("salon")
    call.config = call.config.model_copy(update={"identity_check": False})
    await call.start()
    assert "Teeth cleaning" in " ".join(line for _, line in call.talk.transcript)


@pytest.mark.parametrize("text", ["yes", "Yes, please", "haan ji", "हाँ", "theek hai", "ok sure"])
def test_clear_yes(text: str) -> None:
    assert is_clear_yes(text)


@pytest.mark.parametrize(
    "text", ["no", "not ok", "yes but no", "maybe yes", "haan nahi", "नहीं", "what?", ""]
)
def test_not_a_clear_yes(text: str) -> None:
    assert not is_clear_yes(text)


def test_reads_intent() -> None:
    read = RulesUnderstanding().read
    assert read("please don't call me again") is Intent.STOP_CALLING
    assert read("galat number") is Intent.WRONG_NUMBER
    assert read("समय बदलना है") is Intent.RESCHEDULE


async def test_a_model_that_hears_yes_still_cannot_confirm() -> None:
    async def keen(text: str, stage: str) -> Intent:
        return Intent.YES

    call = await Call(assist=keen).start()
    await call.say("yes", "hmm well")
    assert (await call.booking()).status is Status.PENDING


async def test_the_model_is_asked_only_when_the_rules_are_unsure() -> None:
    asked: list[str] = []

    async def helper(text: str, stage: str) -> Intent:
        asked.append(text)
        return Intent.RESCHEDULE

    call = await Call(assist=helper).start()
    heard = await call.say("yes", "that day is awkward for me")
    assert asked == ["that day is awkward for me"]
    assert " or " in heard
