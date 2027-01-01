"""Places calls, keeps the ones in progress and records how each ended.

The queue and the live calls are in this process's memory. Nothing is lost on a restart that
matters: what is due is worked out again from the database. Run one instance.
"""

import asyncio
import logging
import secrets
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Literal

from app.agent.conversation import Assist, Conversation
from app.agent.custom import AgentConversation
from app.agent.inbound import InboundConversation
from app.agent.intent import Understanding
from app.core.logging import WORDS
from app.domain.agents import Agent
from app.domain.appointments import Appointment, Customer
from app.domain.booking import BookingError
from app.domain.business import BusinessSettings
from app.domain.outcomes import CallRecord, CallResult, Outcome, OutcomeError
from app.domain.phone import SAME_AS_AGENTS_PAGE, STANDARD_SCRIPT
from app.domain.phones import normalise_phone
from app.domain.scheduling import DialBlock, dial_blocker
from app.telephony.base import TelephonyError, TelephonyProvider
from app.workers.call_data import CallData
from app.workers.scheduler import due_calls

logger = logging.getLogger(__name__)
words = logging.getLogger(WORDS)

# A call nobody has spoken on for this long is closed.
IDLE_LIMIT = timedelta(minutes=10)
TICK_SECONDS = 30

BLOCK_REASONS = {
    DialBlock.OPTED_OUT: "This number asked for no calls.",
    DialBlock.NO_PHONE: "There is no usable phone number.",
    DialBlock.OUTSIDE_CALLING_TIME: "It is outside this sector's calling hours.",
    DialBlock.NOT_A_TEST_NUMBER: "This number is not in ALLOWED_TEST_NUMBERS.",
}


class CallRefused(Exception):
    pass


@dataclass
class LiveCall:
    id: str
    conversation: Conversation
    started_at: datetime
    last_activity: datetime
    delays_ms: list[int] = field(default_factory=list)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    # Lets this call's audio stream in, once.
    media_token: str | None = field(default_factory=lambda: secrets.token_urlsafe(32))

    @property
    def appointment(self) -> Appointment:
        return self.conversation.appointment


class CallCenter:
    def __init__(
        self,
        *,
        data: CallData,
        telephony: TelephonyProvider,
        understanding: Understanding,
        production: bool,
        allowed_numbers: frozenset[str],
        tenant_id: str,
        clock: Callable[[], datetime],
        after_call: Callable[[], Awaitable[None]],
        assist: Assist | None = None,
        zone: str = "Asia/Kolkata",
    ) -> None:
        self._data = data
        self.telephony = telephony
        self._understanding = understanding
        self._assist = assist
        # False when no model is set up: the standard script takes the calls instead.
        self.custom_agents = True
        self._zone = zone
        self._production = production
        self._allowed = allowed_numbers
        self._tenant = tenant_id
        self._clock = clock
        self._after_call = after_call
        self.live: dict[str, LiveCall] = {}
        self.queue: list[str] = []  # appointment IDs
        self._lock = asyncio.Lock()

    def use_assist(self, assist: Assist) -> None:
        self._assist = assist

    async def _started_today(self) -> int:
        today = self._clock().date().isoformat()
        stored = await self._data.store.list_items("calls")
        return len(self.live) + sum(1 for c in stored if c["started_at"].startswith(today))

    def _busy(self, appointment_id: str) -> bool:
        return any(c.appointment.id == appointment_id for c in self.live.values())

    async def _check(self, appointment: Appointment, customer: Customer) -> None:
        sector = self._data.sectors[appointment.sector]
        now = self._clock()
        block = dial_blocker(
            phone=None if customer.phone_is_wrong else customer.phone,
            rules=sector.rules().calls,
            zone=appointment.zone,
            now=now,
            opted_out=bool(customer.phone)
            and await self._data.store.is_opted_out(customer.phone or ""),
            real_call=self.telephony.real,
            production=self._production,
            allowed_numbers=self._allowed,
        )
        # A simulated call rings nobody, so it may be tried at any hour.
        if block is DialBlock.OUTSIDE_CALLING_TIME and not self.telephony.real:
            block = None
        if block:
            raise CallRefused(BLOCK_REASONS[block])

    async def dial(self, appointment_id: str) -> LiveCall:
        async with self._lock:
            appointment = await self._data.store.get_appointment(appointment_id)
            if not appointment:
                raise CallRefused("There is no such booking.")
            if appointment.status == "cancelled" or appointment.start_utc <= self._clock():
                raise CallRefused("This booking is cancelled or already past.")
            if self._busy(appointment_id):
                raise CallRefused("A call about this booking is already in progress.")
            customer = await self._data.store.get_customer(appointment.customer_id)
            if not customer:
                raise CallRefused("The booking has no customer record.")
            await self._check(appointment, customer)

            business = await self._data.business()
            if len(self.live) >= business.max_concurrent_calls:
                raise CallRefused("The limit of calls at once is reached.")
            if await self._started_today() >= business.daily_call_cap:
                raise CallRefused("The daily call limit is reached.")
            call = await self._open(appointment, customer, business)
            try:
                phone = await self._data.phone()
                await self.telephony.dial(
                    call.id,
                    customer.phone or "",
                    caller_id=phone.caller_id or None,
                    ring_seconds=phone.ring_timeout,
                )
            except TelephonyError as error:
                del self.live[call.id]
                raise CallRefused(str(error)) from None
            if appointment_id in self.queue:
                self.queue.remove(appointment_id)
            return call

    async def _open(
        self, appointment: Appointment, customer: Customer, business: BusinessSettings
    ) -> LiveCall:
        call_id = "call_" + uuid.uuid4().hex
        words = await self._words(call_id, appointment, customer, business)
        agent = await self._agent("outgoing")
        conversation = (
            AgentConversation(agent=agent, incoming=False, has_booking=True, **words)
            if agent
            else Conversation(**words)
        )
        now = self._clock()
        call = LiveCall(call_id, conversation, started_at=now, last_activity=now)
        self.live[call_id] = call
        logger.info(
            "%s: outgoing call, handled by %s",
            call_id[:13],
            f"agent '{agent.name}'" if agent else "the standard script",
        )
        await conversation.start()
        return call

    async def _words(
        self,
        call_id: str,
        appointment: Appointment,
        customer: Customer,
        business: BusinessSettings,
    ) -> dict[str, Any]:
        """What every kind of conversation is built from."""
        return {
            "call_id": call_id,
            "appointment": appointment,
            "customer": customer,
            "sector": self._data.sectors[appointment.sector],
            "bookings": self._data.bookings,
            "documents": await self._data.documents(appointment.sector),
            "agent_name": business.agent_name,
            "understanding": self._understanding,
            "assist": self._assist,
        }

    async def _agent(
        self, direction: Literal["outgoing", "incoming"], choice: str = SAME_AS_AGENTS_PAGE
    ) -> Agent | None:
        """A custom agent needs real audio; typed test calls use the scripts."""
        if not (self.telephony.real and self.custom_agents) or choice == STANDARD_SCRIPT:
            return None
        book = await self._data.agents()
        own = book.find(choice)
        # One that was deleted or deactivated gives way to the usual choice.
        return own if own and own.status == "active" else book.chosen(direction)

    async def _caller(self, phone: str | None) -> tuple[Customer | None, Appointment | None]:
        """The customer with this number and their next booking, if we know them."""
        if not phone:
            return None, None
        now = self._clock()
        ahead: list[tuple[Appointment, Customer]] = []
        for name in self._data.sectors:
            for item in await self._data.store.list_appointments(name):
                if item.status == "cancelled" or item.start_utc <= now:
                    continue
                person = await self._data.store.get_customer(item.customer_id)
                if person and person.phone == phone:
                    ahead.append((item, person))
        if not ahead:
            return None, None
        item, person = min(ahead, key=lambda pair: pair[0].start_utc)
        return person, item

    async def receive(
        self, caller: str, default_sector: str, agent_choice: str = SAME_AS_AGENTS_PAGE
    ) -> LiveCall | None:
        """Answer an incoming call. None when the limit of calls at once is reached."""
        async with self._lock:
            phone = normalise_phone(caller)
            person, booking = await self._caller(phone)
            business = await self._data.business()
            has_booking = booking is not None
            now = self._clock()
            if not person or not booking:
                person, booking = self._stranger(phone, default_sector)
            if len(self.live) >= business.max_concurrent_calls:
                await self._missed_call(booking, person, "All lines were busy.")
                return None
            call_id = "call_" + uuid.uuid4().hex
            words = await self._words(call_id, booking, person, business)
            agent = await self._agent("incoming", agent_choice)
            conversation: Conversation = (
                AgentConversation(agent=agent, incoming=True, has_booking=has_booking, **words)
                if agent
                else InboundConversation(has_booking=has_booking, **words)
            )
            call = LiveCall(call_id, conversation, started_at=now, last_activity=now)
            self.live[call_id] = call
            logger.info(
                "%s: incoming call, %s, handled by %s",
                call_id[:13],
                "caller has a booking" if has_booking else "no booking for this caller",
                f"agent '{agent.name}'" if agent else "the standard script",
            )
            await conversation.start()
            return call

    async def nobody_took(self, caller: str, sector: str) -> None:
        """A number that only rings a person, and they did not answer."""
        phone = normalise_phone(caller)
        person, booking = await self._caller(phone)
        if not person or not booking:
            person, booking = self._stranger(phone, sector)
        await self._missed_call(booking, person, "Nobody answered.")

    def _stranger(self, phone: str | None, sector_name: str) -> tuple[Customer, Appointment]:
        person = Customer(id="", tenant_id=self._tenant, name="Unknown caller", phone=phone)
        sector = self._data.sectors[sector_name]
        # A stand-in so the call has a sector and a time zone. It is never saved.
        booking = Appointment(
            id="",
            tenant_id=self._tenant,
            sector=sector.sector,
            customer_id="",
            staff_id="",
            service="",
            start_utc=self._clock(),
            time_zone=self._zone,
            minutes=30,
        )
        return person, booking

    async def _missed_call(self, booking: Appointment, person: Customer, why: str) -> None:
        now = self._clock()
        record = CallRecord(
            id="call_" + uuid.uuid4().hex,
            tenant_id=self._tenant,
            appointment_id=booking.id,
            sector=booking.sector,
            name=person.name,
            direction="incoming",
            started_at=now,
            ended_at=now,
            outcome=Outcome.CALLBACK_NEEDED,
            summary=f"{why} Call back {person.phone or '(number hidden)'}",
        )
        await self._data.store.put_item("calls", record.id, record.model_dump(mode="json"))

    def get(self, call_id: str) -> LiveCall:
        if call_id not in self.live:
            raise CallRefused("That call has ended.")
        return self.live[call_id]

    async def say(self, call_id: str, text: str) -> tuple[LiveCall, list[str]]:
        """What the customer said, and what the agent answers."""
        call = self.get(call_id)
        async with call.lock:
            started = self._clock()
            words.info("%s: Caller: %s", call_id[:13], text)
            replies = await call.conversation.hear(text)
            for reply in replies:
                words.info("%s: Agent: %s", call_id[:13], reply)
            call.last_activity = self._clock()
            call.delays_ms.append(int((call.last_activity - started).total_seconds() * 1000))
            if call.conversation.ended:
                await self._finish(call, call.conversation.result())
            return call, replies

    def touch(self, call_id: str) -> None:
        """Someone spoke, so the call is not idle."""
        if call := self.live.get(call_id):
            call.last_activity = self._clock()

    async def end(self, call_id: str, outcome: Outcome | None = None) -> None:
        """Hang up. `outcome` is for a call nobody answered, or that reached voicemail."""
        call = self.get(call_id)
        async with call.lock:
            began = self._clock()
            await self.telephony.hangup(call_id)
            took = (self._clock() - began).total_seconds()
            logger.info("%s: telephone line closed in %.1f s", call_id[:13], took)
            result = call.conversation.result()
            if outcome:
                result = CallResult(outcome=outcome, connected=False)
            await self._finish(call, result)

    async def _finish(self, call: LiveCall, result: CallResult) -> None:
        if self.live.pop(call.id, None) is None:
            return
        conversation = call.conversation
        logger.info(
            "%s: call finished after %d seconds, outcome: %s",
            call.id[:13],
            (self._clock() - call.started_at).total_seconds(),
            result.outcome,
        )
        changes = len(getattr(conversation, "actions", ()))
        if changes:
            logger.info("%s: %d action(s) taken on this call", call.id[:13], changes)
        else:
            logger.info("%s: NOTHING was booked, changed or passed to the team", call.id[:13])
        incoming = conversation.incoming
        phone = conversation.customer.phone
        summary = conversation.follow_up or result.outcome.replace("_", " ").capitalize()
        if incoming and result.outcome is Outcome.OPTED_OUT and phone:
            await self._data.store.add(phone, self._clock())
        if incoming and not conversation.has_booking and phone:
            summary += f" ({phone})"  # there is no booking to find the number on
        if conversation.changes_the_booking:
            try:
                await self._data.bookings.record_call(call.appointment.id, result, key=call.id)
            except (OutcomeError, BookingError) as error:  # someone changed it during the call
                logger.warning("Call %s not applied to its booking: %s", call.id, error)
        record = CallRecord(
            id=call.id,
            tenant_id=self._tenant,
            appointment_id=call.appointment.id,
            sector=call.appointment.sector,
            name=conversation.customer.name,
            direction="incoming" if incoming else "outbound",
            started_at=call.started_at,
            ended_at=self._clock(),
            outcome=result.outcome,
            summary=summary,
            transcript=tuple(conversation.transcript),
            turn_delays_ms=tuple(call.delays_ms),
        )
        await self._data.store.put_item("calls", call.id, record.model_dump(mode="json"))
        await self._after_call()

    def stop_queue(self) -> int:
        dropped = len(self.queue)
        self.queue.clear()
        return dropped

    async def tick(self) -> None:
        """One round: close idle calls, queue what is due, dial while there is room."""
        now = self._clock()
        for call in list(self.live.values()):
            if now - call.last_activity > IDLE_LIMIT:
                await self.end(call.id)
        business = await self._data.business()
        if not business.auto_calling:
            self.queue.clear()
            return
        waiting = []
        for name, sector in self._data.sectors.items():
            if sector.enabled:
                waiting += await self._data.store.list_appointments(name)
        self.queue = [a.id for a in due_calls(waiting, now) if not self._busy(a.id)]
        for appointment_id in list(self.queue):
            if len(self.live) >= business.max_concurrent_calls:
                break
            try:
                await self.dial(appointment_id)
            except CallRefused as reason:
                logger.info("Not called: %s", reason)

    async def run(self) -> None:
        while True:
            try:
                await self._data.load()
                await self.tick()
            except Exception as error:  # the loop must outlive any one failure
                logger.warning("Call round failed: %s", type(error).__name__)
            await asyncio.sleep(TICK_SECONDS)
