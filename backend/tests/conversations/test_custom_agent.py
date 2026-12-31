"""A custom agent: the model chooses the words, code decides what may change."""

from typing import Any

import pytest

from app.agent.custom import AgentConversation
from app.agent.intent import RulesUnderstanding
from app.core.sector_config import load_sectors
from app.domain.agents import Agent, Pronunciation
from app.domain.appointments import Status
from app.domain.booking import BookingService
from app.domain.outcomes import Outcome
from app.repositories.memory import MemoryStore
from tests.factories import appointment, customer, ist

SECTORS = load_sectors()
NOW = ist(4, 11)
AGENT = Agent(
    id="agent_1",
    name="Mine",
    greeting="Hello, am I speaking with {customer_name}?",
    instructions="Remind them about {service} on {date}.",
)


class Call:
    def __init__(self, *, incoming: bool = False, has_booking: bool = True) -> None:
        self.config = SECTORS["dental"]
        self.store = MemoryStore()
        self.bookings = BookingService(
            self.store, self.store, rules_for=lambda _: self.config.rules(), clock=lambda: NOW
        )
        self.incoming = incoming
        self.has_booking = has_booking
        self.talk: AgentConversation

    async def start(self) -> "Call":
        await self.store.save_customer(customer())
        await self.store.commit(appointment(), take=(), release=())
        self.talk = AgentConversation(
            agent=AGENT,
            incoming=self.incoming,
            has_booking=self.has_booking,
            call_id="call_1",
            appointment=(await self.store.get_appointment("apt_1")),
            customer=(await self.store.get_customer("cus_1")),
            sector=self.config,
            bookings=self.bookings,
            documents=[],
            agent_name="Aryan",
            understanding=RulesUnderstanding(),
        )
        await self.talk.start()
        return self

    async def they(self, text: str) -> str | None:
        return await self.talk.heard("customer", text)

    async def agent(self, text: str) -> None:
        await self.talk.heard("assistant", text)

    async def tool(self, name: str, **args: Any) -> str:
        return await self.talk.run_tool(name, args)

    async def status(self) -> Status:
        return (await self.store.get_appointment("apt_1")).status  # type: ignore[union-attr]


async def verified() -> Call:
    call = await Call().start()
    await call.they("yes speaking")
    await call.tool("verify_customer")
    return call


async def test_the_booking_is_not_told_before_the_customer_is_known() -> None:
    call = await Call().start()
    assert "Teeth cleaning" not in call.talk.prompt()
    assert "Test Person" in call.talk.greeting()
    assert "automated assistant" in call.talk.greeting()

    await call.they("who is this")
    assert "Teeth cleaning" not in await call.tool("verify_customer")
    assert "Teeth cleaning" not in await call.tool("confirm_appointment")

    await call.they("yes speaking")
    assert "Teeth cleaning" in await call.tool("verify_customer")


async def test_the_identity_yes_cannot_confirm_the_booking() -> None:
    call = await verified()
    await call.tool("confirm_appointment")
    await call.tool("confirm_appointment")  # nobody has been asked or has answered
    assert await call.status() is Status.PENDING


async def test_confirms_after_asking_and_a_clear_yes() -> None:
    call = await verified()
    await call.tool("confirm_appointment")
    await call.agent("Shall I confirm it?")
    await call.they("yes please")
    await call.tool("confirm_appointment")
    assert await call.status() is Status.CONFIRMED
    assert call.talk.result().outcome is Outcome.CONFIRMED


@pytest.mark.parametrize("answer", ["maybe", "no", "yes... no wait", "what time is it?"])
async def test_nothing_changes_without_a_clear_yes(answer: str) -> None:
    call = await verified()
    await call.tool("cancel_appointment")
    await call.agent("Shall I cancel it?")
    await call.they(answer)
    await call.tool("cancel_appointment")
    assert await call.status() is Status.PENDING


async def test_a_late_yes_to_something_else_does_not_count() -> None:
    call = await verified()
    await call.tool("cancel_appointment")
    await call.agent("Shall I cancel it?")
    await call.they("let me think")
    await call.agent("Sure. Is the line clear?")
    await call.they("yes")
    await call.tool("cancel_appointment")
    assert await call.status() is Status.PENDING


async def test_moves_to_an_offered_time_after_a_yes() -> None:
    call = await verified()
    assert "1:" in await call.tool("find_free_times")
    await call.tool("reschedule_appointment", option=1)
    await call.agent("Shall I move it there?")
    await call.they("yes")
    await call.tool("reschedule_appointment", option=1)
    assert await call.status() is Status.RESCHEDULED


async def test_a_yes_for_one_time_is_not_a_yes_for_the_other() -> None:
    call = await verified()
    await call.tool("find_free_times")
    await call.tool("reschedule_appointment", option=1)
    await call.agent("Shall I move it there?")
    await call.they("yes")
    await call.tool("reschedule_appointment", option=2)
    assert await call.status() is Status.PENDING


async def test_stop_calling_is_honoured_whatever_the_model_does() -> None:
    call = await Call().start()
    line = await call.they("stop calling me")
    assert line and "not call this number again" in line
    assert call.talk.ended
    assert call.talk.result().outcome is Outcome.OPTED_OUT


async def test_a_stranger_calling_in_changes_nothing() -> None:
    call = await Call(incoming=True).start()
    await call.they("no, this is someone else")
    await call.tool("request_callback", reason="Wants information")
    assert not call.talk.changes_the_booking


async def test_an_unknown_caller_has_no_booking_to_change() -> None:
    call = await Call(incoming=True, has_booking=False).start()
    await call.they("yes")
    assert "Teeth cleaning" not in await call.tool("verify_customer")
    await call.tool("confirm_appointment")
    assert await call.status() is Status.PENDING
    assert not call.talk.changes_the_booking


async def test_ending_the_call() -> None:
    call = await verified()
    await call.tool("end_call")
    assert call.talk.ended
    assert call.talk.closing()


async def test_an_unknown_caller_is_not_greeted_by_a_missing_name() -> None:
    call = await Call(incoming=True, has_booking=False).start()
    greeting = call.talk.greeting()
    assert "Thank you for calling" in greeting and "speaking with" not in greeting


async def test_a_line_reported_again_in_pieces_is_written_down_once() -> None:
    call = await Call().start()
    await call.agent("Hello, am I speaking with Test Person?")
    assert len(call.talk.transcript) == 1


async def test_a_capability_switched_off_cannot_be_used() -> None:
    call = await verified()
    call.talk.agent = AGENT.model_copy(update={"capabilities": ("Confirm appointments",)})
    names = [tool["name"] for tool in call.talk.tools()]
    assert "confirm_appointment" in names and "cancel_appointment" not in names
    await call.tool("cancel_appointment")
    await call.agent("Shall I cancel it?")
    await call.they("yes")
    await call.tool("cancel_appointment")
    assert await call.status() is Status.PENDING


async def test_the_settings_of_the_earlier_steps_reach_the_prompt() -> None:
    call = await verified()
    call.talk.agent = AGENT.model_copy(
        update={
            "role": "Care coordinator",
            "knowledge": "Parking is free.",
            "never": ("Never promise a discount",),
            "response_length": "detailed",
            "pronunciations": (Pronunciation(word="SMS", say="S M S"),),
        }
    )
    prompt = call.talk.prompt()
    for words in ("Care coordinator", "Parking is free.", "Never promise a discount", "S M S"):
        assert words in prompt


async def test_long_knowledge_never_pushes_out_the_safety_rules() -> None:
    call = await verified()
    call.talk.agent = AGENT.model_copy(update={"instructions": "x" * 40_000})
    prompt = call.talk.prompt()
    assert len(prompt) <= 25_000
    assert "Rules that override everything above" in prompt and "Teeth cleaning" in prompt
