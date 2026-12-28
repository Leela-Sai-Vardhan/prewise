from __future__ import annotations

from api.schemas import LeadStatus


class InvalidTransition(ValueError):
    pass


TRANSITIONS: dict[LeadStatus, frozenset[LeadStatus]] = {
    LeadStatus.NEW: frozenset({LeadStatus.QUALIFYING, LeadStatus.HANDED_OVER, LeadStatus.OPTED_OUT}),
    LeadStatus.QUALIFYING: frozenset({LeadStatus.SCORED, LeadStatus.HANDED_OVER, LeadStatus.OPTED_OUT}),
    LeadStatus.SCORED: frozenset(
        {
            LeadStatus.QUALIFYING,
            LeadStatus.FOLLOW_UP_SENT,
            LeadStatus.HANDED_OVER,
            LeadStatus.NURTURE,
            LeadStatus.CLOSED,
            LeadStatus.OPTED_OUT,
        }
    ),
    LeadStatus.FOLLOW_UP_SENT: frozenset(
        {LeadStatus.QUALIFYING, LeadStatus.HANDED_OVER, LeadStatus.CLOSED, LeadStatus.OPTED_OUT}
    ),
    LeadStatus.HANDED_OVER: frozenset({LeadStatus.QUALIFYING, LeadStatus.CLOSED, LeadStatus.OPTED_OUT}),
    LeadStatus.NURTURE: frozenset(
        {LeadStatus.QUALIFYING, LeadStatus.HANDED_OVER, LeadStatus.CLOSED, LeadStatus.OPTED_OUT}
    ),
    LeadStatus.CLOSED: frozenset({LeadStatus.QUALIFYING, LeadStatus.OPTED_OUT}),
    LeadStatus.OPTED_OUT: frozenset(),
}


def can_transition(current: LeadStatus, new: LeadStatus) -> bool:
    if current == new:
        return True
    return new in TRANSITIONS[current]


def transition(current: LeadStatus, new: LeadStatus) -> LeadStatus:
    if not can_transition(current, new):
        raise InvalidTransition(f"cannot transition from {current.value} to {new.value}")
    return new
