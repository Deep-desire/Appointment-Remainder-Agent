"""What a call's result does to a booking, and how staff close a follow-up.

No function here confirms, moves or cancels a booking because of a call. Those changes go
through BookingService while the call is running; the outcome only records them.
"""

from datetime import datetime
from enum import StrEnum

from app.domain.appointments import Appointment, Customer, Record, Status, UtcDatetime
from app.domain.scheduling import CallRules, next_call_at


class Outcome(StrEnum):
    CONFIRMED = "confirmed"
    RESCHEDULED = "rescheduled"
    CANCELLED = "cancelled"
    NO_ANSWER = "no_answer"
    VOICEMAIL = "voicemail"
    CALLBACK_NEEDED = "callback_needed"
    WRONG_NUMBER = "wrong_number"
    OPTED_OUT = "opted_out"
    FAILED = "failed"


class Resolution(StrEnum):
    """What staff say happened. There is deliberately no default."""

    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"
    CALL_AGAIN = "call_again"
    KEEP_STATUS = "keep_status"


class CallResult(Record):
    outcome: Outcome
    connected: bool = True  # False when the call failed before anyone answered
    follow_up_reason: str | None = None


class CallRecord(Record):
    """One attempt, as kept in call history."""

    id: str
    tenant_id: str
    appointment_id: str
    sector: str = ""
    name: str = ""
    direction: str = "outbound"  # or "incoming"
    started_at: UtcDatetime
    ended_at: UtcDatetime
    outcome: Outcome
    summary: str = ""
    transcript: tuple[tuple[str, str], ...] = ()  # (speaker, text)
    turn_delays_ms: tuple[int, ...] = ()


class OutcomeError(ValueError):
    pass


_UNSETTLED = (Status.PENDING, Status.RESCHEDULED, Status.NO_ANSWER)
_REPORTS_A_CHANGE = {
    Outcome.CONFIRMED: Status.CONFIRMED,
    Outcome.RESCHEDULED: Status.RESCHEDULED,
    Outcome.CANCELLED: Status.CANCELLED,
}
_HANDOVER = {
    Outcome.CALLBACK_NEEDED: "Asked for a call back",
    Outcome.WRONG_NUMBER: "Wrong number",
    Outcome.OPTED_OUT: "Asked for no more calls",
    Outcome.FAILED: "The call broke off",
}


def _no_answer_after(tries: int) -> str:
    return f"No answer after {tries} call{'' if tries == 1 else 's'}"


def _combined(earlier: str | None, new: str | None) -> str | None:
    """Keep earlier reasons: a later call must not hide, say, a possible emergency."""
    if not earlier or not new:
        return new or earlier
    return earlier if new in earlier.split("; ") else f"{earlier}; {new}"


def apply_outcome(
    appointment: Appointment, result: CallResult, *, at: datetime, max_tries: int
) -> Appointment:
    outcome = result.outcome
    attempts = appointment.attempts + 1
    status = appointment.status
    reason = result.follow_up_reason

    required = _REPORTS_A_CHANGE.get(outcome)
    unanswered = outcome in (Outcome.NO_ANSWER, Outcome.VOICEMAIL) or (
        outcome is Outcome.FAILED and not result.connected
    )
    if required is not None:
        if status is not required:
            raise OutcomeError(f"Outcome {outcome} but the booking is {status}.")
    elif unanswered:
        if status in _UNSETTLED:
            status = Status.NO_ANSWER
            if attempts >= max_tries:
                reason = reason or _no_answer_after(attempts)
    else:
        reason = reason or _HANDOVER[outcome]
        if status in _UNSETTLED:
            status = Status.NEEDS_TEAM

    return appointment.model_copy(
        update={
            "status": status,
            # A new time gets its own full set of tries.
            "attempts": 0 if outcome is Outcome.RESCHEDULED else attempts,
            "last_call_at": at,
            "follow_up_reason": _combined(appointment.follow_up_reason, reason),
        }
    )


def team_reason(
    appointment: Appointment, customer: Customer, rules: CallRules, now: datetime
) -> str | None:
    """Why a booking belongs on the "Need your team" list, or None.

    A recorded follow-up stays until staff close it. The other reasons only matter while
    the booking is still ahead.
    """
    if appointment.follow_up_reason:
        return appointment.follow_up_reason
    if appointment.start_utc <= now or appointment.status is Status.CANCELLED:
        return None
    if not customer.phone:
        return "Phone number missing"
    if (
        appointment.status is Status.NO_ANSWER
        and next_call_at(appointment, customer, rules, now) is None
    ):
        return _no_answer_after(appointment.attempts)
    return None


def close_follow_up(
    appointment: Appointment, resolution: Resolution, *, customer: Customer, opted_out: bool
) -> Appointment:
    status = appointment.status
    if not appointment.follow_up_reason and status not in (Status.NEEDS_TEAM, Status.NO_ANSWER):
        raise OutcomeError("There is nothing to follow up on this booking.")

    revives = resolution in (Resolution.CONFIRMED, Resolution.CALL_AGAIN)
    if status is Status.CANCELLED and revives:
        raise OutcomeError("This booking is cancelled. Add a new one instead.")

    update: dict[str, object] = {"follow_up_reason": None}
    if resolution is Resolution.CONFIRMED:
        update["status"] = Status.CONFIRMED
    elif resolution is Resolution.CANCELLED:
        update["status"] = Status.CANCELLED
    elif resolution is Resolution.CALL_AGAIN:
        if opted_out:
            raise OutcomeError("This number asked for no more calls.")
        if not customer.phone or customer.phone_is_wrong:
            raise OutcomeError("Correct the phone number first.")
        update.update(status=Status.PENDING, attempts=0, moved_at=None)
    elif status in (Status.NEEDS_TEAM, Status.NO_ANSWER):
        raise OutcomeError("Choose an outcome: this booking has not been settled.")
    return appointment.model_copy(update=update)
