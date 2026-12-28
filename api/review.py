from __future__ import annotations

from datetime import datetime
from typing import Callable

from api.repository import Repository
from api.schemas import HumanOutcome, LeadRecord, LeadStatus, utcnow
from api.state import transition


class LeadNotFound(LookupError):
    pass


class InvalidReviewState(ValueError):
    pass


class ReviewService:
    def __init__(self, *, repo: Repository, clock: Callable[[], datetime] = utcnow) -> None:
        self.repo = repo
        self.clock = clock

    def list_review(self) -> list[LeadRecord]:
        leads = [lead for lead in self.repo.list_leads() if lead.status == LeadStatus.HANDED_OVER]
        return sorted(leads, key=lambda lead: lead.updated_at, reverse=True)

    def _get(self, lead_id: str) -> LeadRecord:
        lead = self.repo.get_lead(lead_id)
        if lead is None:
            raise LeadNotFound(f"lead {lead_id} not found")
        return lead

    def claim(self, lead_id: str, reviewer: str) -> LeadRecord:
        clean_reviewer = reviewer.strip()
        if not clean_reviewer:
            raise ValueError("reviewer is required")
        lead = self._get(lead_id)
        if lead.status != LeadStatus.HANDED_OVER:
            raise InvalidReviewState(f"lead {lead_id} is not in human review")
        if lead.owner not in {"system", clean_reviewer}:
            raise InvalidReviewState(f"lead {lead_id} is already claimed")
        if lead.owner != clean_reviewer:
            now = self.clock()
            lead.owner = clean_reviewer
            lead.updated_at = now
            self.repo.update_lead(lead)
            self.repo.add_activity(
                lead.id,
                "human_claimed",
                actor=clean_reviewer,
                detail={"owner": clean_reviewer},
                now=now,
            )
        return lead

    def resolve(self, lead_id: str, reviewer: str, outcome: HumanOutcome) -> LeadRecord:
        clean_reviewer = reviewer.strip()
        if not clean_reviewer:
            raise ValueError("reviewer is required")
        lead = self._get(lead_id)
        if lead.status != LeadStatus.HANDED_OVER:
            raise InvalidReviewState(f"lead {lead_id} is not in human review")
        if lead.owner not in {"system", clean_reviewer}:
            raise InvalidReviewState(f"lead {lead_id} is claimed by another reviewer")
        now = self.clock()
        lead.status = transition(lead.status, LeadStatus.CLOSED)
        lead.owner = clean_reviewer
        lead.updated_at = now
        self.repo.update_lead(lead)
        self.repo.add_activity(
            lead.id,
            "human_outcome",
            actor=clean_reviewer,
            detail={"outcome": outcome.value},
            now=now,
        )
        return lead
