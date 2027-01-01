"""The agent books a new appointment: only a free time, and only after a clear yes.

NOW is Monday 4 January 2027, 11:00 in India. The dental clinic books 9 to 20.
"""

from typing import Any

import pytest

from app.agent.custom import AgentConversation, PracticeBookings
from app.agent.intent import RulesUnderstanding
from app.core.sector_config import load_sectors
from app.domain.agents import BOOK, Agent
from app.domain.appointments import Appointment
from app.domain.booking import BookingError, BookingService
from app.domain.outcomes import Outcome
from app.repositories.memory import MemoryStore
from tests.factories import appointment, customer, ist

SECTORS = load_sectors()
NOW = ist(4, 11)
AGENT = Agent(
    id="agent_1",
    name="Mine",
    greeting="Hello, may I have your name?",
    instructions="Help them.",
    capabilities=(BOOK,),
)
ASKED = {"name": "New Person", "reason": "Tooth pain", "date": "2027-01-06", "time": "14:00"}


class Call:
    def __init__(self, **changes: Any) -> None:
        self.config = SECTORS["dental"].model_copy(update={"staff": ()})
        self.config = self.config.model_copy(update=changes)
        self.store = MemoryStore()
        self.bookings = BookingService(
            self.store,
            self.store,
            rules_for=lambda _: self.config.rules(),
            sector_names=("dental", "hospital"),
            clock=lambda: NOW,
        )
        self.talk: AgentConversation

    async def taken(self, ident: str, day: int, hour: int, **changes: Any) -> None:
        await self.store.save_customer(customer(id="cus_other", name="Other Person"))
        item = appointment(
            id=ident, customer_id="cus_other", staff_id=None, start_utc=ist(day, hour)
        )
        await self.store.commit(item.model_copy(update=changes), take=(), release=())

    async def start(
        self, *, incoming: bool = True, agent: Agent = AGENT, practice: bool = False
    ) -> "Call":
        stranger = customer(id="", name="Unknown caller", phone="+919000000009")
        placeholder = appointment(id="", customer_id="", staff_id=None, start_utc=NOW)
        self.talk = AgentConversation(
            agent=agent,
            incoming=incoming,
            has_booking=False,
            call_id="call_1",
            appointment=placeholder,
            customer=stranger,
            sector=self.config,
            bookings=PracticeBookings(placeholder, self.bookings) if practice else self.bookings,
            documents=[],
            agent_name="Aryan",
            understanding=RulesUnderstanding(),
        )
        await self.talk.start()
        return self

    async def tool(self, tool_name: str, /, **args: Any) -> str:
        return await self.talk.run_tool(tool_name, args)

    async def yes_to_booking(self, **args: Any) -> str:
        values = {**ASKED, **args}
        await self.tool("book_appointment", **values)
        await self.talk.heard("assistant", "Shall I book it?")
        await self.talk.heard("customer", "yes please")
        return await self.tool("book_appointment", **values)

    async def booked(self) -> list[Appointment]:
        items = await self.store.list_appointments("dental")
        return [i for i in items if i.customer_id != "cus_other"]


async def test_a_free_time_is_booked_after_a_clear_yes() -> None:
    call = await Call().start()
    assert "free" in await call.tool("check_time", date="2027-01-06", time="14:00")
    assert "Done" in await call.yes_to_booking()

    (made,) = await call.booked()
    assert (made.start_utc, made.service) == (ist(6, 14), "Tooth pain")
    person = await call.store.get_customer(made.customer_id)
    assert person is not None and (person.name, person.phone) == ("New Person", "+919000000009")
    assert call.talk.result().outcome is Outcome.CONFIRMED
    assert call.talk.customer.name == "New Person"
    assert not call.talk.changes_the_booking


async def test_nothing_is_booked_without_a_yes() -> None:
    call = await Call().start()
    await call.tool("book_appointment", **ASKED)
    await call.tool("book_appointment", **ASKED)  # nobody has answered
    await call.talk.heard("assistant", "Shall I book it?")
    await call.talk.heard("customer", "no")
    await call.tool("book_appointment", **ASKED)
    assert await call.booked() == []


async def test_a_taken_time_is_said_with_other_times_and_no_name() -> None:
    call = await Call().start()
    await call.taken("apt_x", 6, 14)
    told = await call.tool("check_time", date="2027-01-06", time="14:00")
    assert "already booked" in told and "Other Person" not in told
    assert "1:30 PM" in told and "2:30 PM" in told
    assert "already booked" in await call.yes_to_booking()
    assert await call.booked() == []


async def test_a_booking_in_any_sector_blocks_the_time() -> None:
    call = await Call().start()
    await call.taken("apt_x", 6, 14, sector="hospital")
    assert "already booked" in await call.tool("check_time", date="2027-01-06", time="14:00")


async def test_another_doctor_is_still_free() -> None:
    call = await Call(staff=("Asha", "Dev")).start()
    await call.taken("apt_x", 6, 14, staff_id="asha")
    ask = {"date": "2027-01-06", "time": "14:00"}
    assert "already booked" in await call.tool("check_time", doctor="Dr. Asha", **ask)
    assert "free" in await call.tool("check_time", doctor="dev", **ask)
    assert "Asha, Dev" in await call.tool("check_time", doctor="Nobody", **ask)


async def test_a_full_day_offers_the_next_one() -> None:
    call = await Call().start()
    await call.taken("apt_x", 6, 9, minutes=600)
    await call.taken("apt_y", 6, 19, minutes=60)
    told = await call.tool("check_time", date="2027-01-06", time="14:00")
    assert "7 January" in told


@pytest.mark.parametrize(
    ("day", "time", "why"),
    [
        ("2027-01-06", "22:00", "not open"),
        ("2027-01-10", "14:00", "not open"),  # a Sunday
        ("2027-01-04", "11:15", "too soon"),
        ("2027-06-01", "14:00", "60 days"),
        ("soon", "14:00", "YYYY-MM-DD"),
    ],
)
async def test_times_that_cannot_be_booked(day: str, time: str, why: str) -> None:
    call = await Call().start()
    assert why in await call.tool("check_time", date=day, time=time)
    await call.yes_to_booking(date=day, time=time)
    assert await call.booked() == []


async def test_an_unreadable_calendar_books_nothing() -> None:
    call = await Call().start()

    async def broken() -> None:
        raise BookingError("The calendar could not be read.")

    call.bookings.refresh = broken
    assert "request_callback" in await call.yes_to_booking()
    assert await call.booked() == []


async def test_booking_is_offered_only_on_incoming_calls_with_the_ability() -> None:
    allowed = await Call().start()
    assert {"check_time", "book_appointment"} <= {t["name"] for t in allowed.talk.tools()}
    assert "Monday, 4 January" in allowed.talk.prompt()

    outgoing = await Call().start(incoming=False)
    without = await Call().start(agent=AGENT.model_copy(update={"capabilities": ()}))
    for call in (outgoing, without):
        assert "book_appointment" not in {t["name"] for t in call.talk.tools()}
        assert "not allowed" in await call.yes_to_booking()
        assert await call.booked() == []


async def test_a_test_conversation_sees_real_bookings_and_saves_nothing() -> None:
    call = await Call().start(practice=True)
    await call.taken("apt_x", 6, 14)
    assert "already booked" in await call.tool("check_time", date="2027-01-06", time="14:00")
    assert "Done" in await call.yes_to_booking(time="16:00")
    assert await call.booked() == []


async def test_someone_else_on_a_known_number_may_still_book() -> None:
    call = await Call().start()
    call.talk.has_booking = True  # the number belongs to a patient with a booking
    assert "book a new appointment for them" in call.talk.prompt()
    assert "Done" in await call.yes_to_booking()
    (made,) = await call.booked()
    assert made.customer_id != ""


async def test_the_agent_fills_the_wait_and_retries_an_interrupted_check() -> None:
    call = await Call().start()
    prompt = call.talk.prompt()
    assert "told automatically to wait" in prompt
    assert "If a check is cancelled or interrupted, run it again" in prompt


async def test_a_time_later_today_can_be_booked_with_30_minutes_notice() -> None:
    call = await Call().start()  # it is 11:00
    assert "free" in await call.tool("check_time", date="2027-01-04", time="11:45")
    assert "Done" in await call.yes_to_booking(date="2027-01-04", time="11:45")
    told = await call.tool("check_time", date="2027-01-04", time="11:15")
    assert "30 minutes' notice" in told


async def test_the_agent_asks_once_and_does_not_repeat_itself() -> None:
    call = await Call().start()
    prompt = call.talk.prompt()
    assert "Never say the same sentence twice" in prompt
    assert "call book_appointment straight away" in prompt
    assert "in English letters" in prompt


async def offered(call: Call, question: str, answer: str) -> str:
    await call.tool("check_time", date="2027-01-06", time="14:00")
    await call.talk.heard("assistant", question)
    await call.talk.heard("customer", answer)
    return await call.tool("book_appointment", **ASKED)


async def test_a_yes_to_the_agents_own_booking_question_is_not_asked_again() -> None:
    call = await Call().start()
    assert "Done" in await offered(call, "Shall I book you on Wednesday at 2 PM?", "yes please")
    assert len(await call.booked()) == 1


@pytest.mark.parametrize(
    ("question", "answer"),
    [
        ("Is this for a check-up?", "yes"),  # a yes to something else
        ("Shall I book it?", "no"),
        ("Shall I book it?", "which doctor is that"),
    ],
)
async def test_only_a_yes_to_a_booking_question_books(question: str, answer: str) -> None:
    call = await Call().start()
    assert "Not done" in await offered(call, question, answer)
    assert await call.booked() == []


async def test_the_calendar_is_not_read_again_just_to_ask() -> None:
    call = await Call().start()
    reads: list[int] = []

    async def read() -> None:
        reads.append(1)

    call.bookings.refresh = read
    await call.tool("check_time", date="2027-01-06", time="14:00")
    await call.yes_to_booking()
    assert len(reads) == 2  # when checking, and again before writing
