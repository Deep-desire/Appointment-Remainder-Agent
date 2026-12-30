import pytest

from app.domain.appointments import Status
from app.domain.outcomes import (
    CallResult,
    Outcome,
    OutcomeError,
    Resolution,
    apply_outcome,
    close_follow_up,
    team_reason,
)
from tests.factories import RULES, appointment, customer, ist

AT = ist(4, 11)


def after(outcome: Outcome, *, connected: bool = True, **changes: object):  # type: ignore[no-untyped-def]
    result = CallResult(outcome=outcome, connected=connected)
    return apply_outcome(appointment(**changes), result, at=AT, max_tries=3)


def test_every_outcome_in_the_architecture_exists() -> None:
    assert {o.value for o in Outcome} == {
        "confirmed", "rescheduled", "cancelled", "no_answer", "voicemail",
        "callback_needed", "wrong_number", "opted_out", "failed",
    }  # fmt: skip


def test_each_call_is_counted() -> None:
    done = after(Outcome.NO_ANSWER)
    assert (done.attempts, done.last_call_at) == (1, AT)


@pytest.mark.parametrize(
    ("outcome", "status"),
    [
        (Outcome.CONFIRMED, Status.CONFIRMED),
        (Outcome.RESCHEDULED, Status.RESCHEDULED),
        (Outcome.CANCELLED, Status.CANCELLED),
    ],
)
def test_a_reported_change_must_already_have_been_made(outcome: Outcome, status: Status) -> None:
    assert after(outcome, status=status).status is status
    with pytest.raises(OutcomeError):
        after(outcome, status=Status.PENDING)


@pytest.mark.parametrize("outcome", [Outcome.NO_ANSWER, Outcome.VOICEMAIL])
def test_unanswered_calls_are_retried_then_handed_over(outcome: Outcome) -> None:
    first = after(outcome)
    assert (first.status, first.follow_up_reason) == (Status.NO_ANSWER, None)
    last = after(outcome, status=Status.NO_ANSWER, attempts=2)
    assert last.follow_up_reason == "No answer after 3 calls"


def test_a_call_that_never_connected_is_retried_like_no_answer() -> None:
    assert after(Outcome.FAILED, connected=False).status is Status.NO_ANSWER


def test_a_call_that_broke_off_goes_to_the_team() -> None:
    done = after(Outcome.FAILED)
    assert done.status is Status.NEEDS_TEAM
    assert done.follow_up_reason


@pytest.mark.parametrize(
    "outcome", [Outcome.CALLBACK_NEEDED, Outcome.WRONG_NUMBER, Outcome.OPTED_OUT]
)
def test_unresolved_calls_go_to_the_team(outcome: Outcome) -> None:
    done = after(outcome)
    assert done.status is Status.NEEDS_TEAM
    assert done.follow_up_reason


@pytest.mark.parametrize("status", [Status.CONFIRMED, Status.CANCELLED])
def test_a_settled_booking_keeps_its_status(status: Status) -> None:
    assert after(Outcome.CALLBACK_NEEDED, status=status).status is status


def test_an_unanswered_question_is_recorded_with_a_good_outcome() -> None:
    result = CallResult(outcome=Outcome.CONFIRMED, follow_up_reason="Question to answer: parking")
    done = apply_outcome(appointment(status=Status.CONFIRMED), result, at=AT, max_tries=3)
    assert done.follow_up_reason == "Question to answer: parking"


def test_why_the_team_is_needed() -> None:
    now = ist(4, 11)

    def reason(person=None, **changes: object) -> str | None:  # type: ignore[no-untyped-def]
        return team_reason(appointment(**changes), person or customer(), RULES, now)

    assert reason() is None
    assert reason(follow_up_reason="Wrong number") == "Wrong number"
    assert reason(customer(phone=None)) == "Phone number missing"
    assert reason(status=Status.NO_ANSWER, attempts=3, last_call_at=now) == (
        "No answer after 3 calls"
    )
    assert reason(customer(phone=None), status=Status.CANCELLED) is None
    assert reason(customer(phone=None), start_utc=ist(4, 10)) is None


def test_an_open_follow_up_never_disappears_by_itself() -> None:
    for changes in ({"status": Status.CANCELLED}, {"start_utc": ist(4, 10)}):
        item = appointment(follow_up_reason="Question to answer: refund", **changes)
        assert team_reason(item, customer(), RULES, ist(4, 11)) == "Question to answer: refund"


def test_a_new_follow_up_reason_does_not_hide_an_earlier_one() -> None:
    done = after(Outcome.WRONG_NUMBER, follow_up_reason="Possible emergency")
    assert done.follow_up_reason == "Possible emergency; Wrong number"
    again = after(Outcome.WRONG_NUMBER, follow_up_reason="Wrong number")
    assert again.follow_up_reason == "Wrong number"


def test_rescheduling_restarts_the_tries() -> None:
    assert after(Outcome.RESCHEDULED, status=Status.RESCHEDULED, attempts=2).attempts == 0


@pytest.mark.parametrize("resolution", [Resolution.CONFIRMED, Resolution.CALL_AGAIN])
def test_a_cancelled_booking_cannot_be_revived_by_a_follow_up(resolution: Resolution) -> None:
    with pytest.raises(OutcomeError):
        close(resolution, status=Status.CANCELLED)


# Closing a follow-up. The mock-up could set a wrong number or an opt-out to Confirmed by itself.


def flagged(**changes: object):  # type: ignore[no-untyped-def]
    values = {"status": Status.NEEDS_TEAM, "follow_up_reason": "Wrong number", "attempts": 1}
    return appointment(**{**values, **changes})


def close(resolution: Resolution, *, opted_out: bool = False, person=None, **changes: object):  # type: ignore[no-untyped-def]
    return close_follow_up(
        flagged(**changes), resolution, customer=person or customer(), opted_out=opted_out
    )


def test_staff_must_choose_the_resolution() -> None:
    with pytest.raises(TypeError):
        close_follow_up(flagged(), customer=customer(), opted_out=False)  # type: ignore[call-arg]


@pytest.mark.parametrize(
    ("resolution", "status"),
    [
        (Resolution.CONFIRMED, Status.CONFIRMED),
        (Resolution.CANCELLED, Status.CANCELLED),
        (Resolution.CALL_AGAIN, Status.PENDING),
    ],
)
def test_the_chosen_resolution_is_applied(resolution: Resolution, status: Status) -> None:
    done = close(resolution)
    assert (done.status, done.follow_up_reason) == (status, None)


def test_calling_again_restarts_the_tries() -> None:
    assert close(Resolution.CALL_AGAIN).attempts == 0


@pytest.mark.parametrize(
    ("opted_out", "person"),
    [(True, customer()), (False, customer(phone_is_wrong=True)), (False, customer(phone=None))],
)
def test_no_call_again_for_a_blocked_or_unusable_number(opted_out: bool, person) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(OutcomeError):
        close(Resolution.CALL_AGAIN, opted_out=opted_out, person=person)


def test_keeping_the_status_only_clears_the_note_on_a_settled_booking() -> None:
    done = close(Resolution.KEEP_STATUS, status=Status.CONFIRMED)
    assert (done.status, done.follow_up_reason) == (Status.CONFIRMED, None)
    for unsettled in (Status.NEEDS_TEAM, Status.NO_ANSWER):
        with pytest.raises(OutcomeError):
            close(Resolution.KEEP_STATUS, status=unsettled)


def test_nothing_to_follow_up() -> None:
    with pytest.raises(OutcomeError):
        close(Resolution.CONFIRMED, status=Status.PENDING, follow_up_reason=None)
