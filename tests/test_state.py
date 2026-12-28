from __future__ import annotations

from api.schemas import LeadStatus
from api.state import InvalidTransition, can_transition, transition


def test_valid_transitions() -> None:
    assert transition(LeadStatus.NEW, LeadStatus.QUALIFYING) == LeadStatus.QUALIFYING
    assert transition(LeadStatus.QUALIFYING, LeadStatus.SCORED) == LeadStatus.SCORED
    assert transition(LeadStatus.SCORED, LeadStatus.FOLLOW_UP_SENT) == LeadStatus.FOLLOW_UP_SENT
    assert transition(LeadStatus.FOLLOW_UP_SENT, LeadStatus.QUALIFYING) == LeadStatus.QUALIFYING
    assert transition(LeadStatus.SCORED, LeadStatus.HANDED_OVER) == LeadStatus.HANDED_OVER
    assert transition(LeadStatus.SCORED, LeadStatus.NURTURE) == LeadStatus.NURTURE
    assert transition(LeadStatus.SCORED, LeadStatus.CLOSED) == LeadStatus.CLOSED
    assert transition(LeadStatus.CLOSED, LeadStatus.OPTED_OUT) == LeadStatus.OPTED_OUT


def test_invalid_transitions() -> None:
    assert not can_transition(LeadStatus.OPTED_OUT, LeadStatus.QUALIFYING)
    assert not can_transition(LeadStatus.NEW, LeadStatus.CLOSED)
    try:
        transition(LeadStatus.OPTED_OUT, LeadStatus.FOLLOW_UP_SENT)
    except InvalidTransition:
        return
    raise AssertionError("opted-out must be final")


def test_same_state_is_allowed() -> None:
    assert can_transition(LeadStatus.QUALIFYING, LeadStatus.QUALIFYING)
