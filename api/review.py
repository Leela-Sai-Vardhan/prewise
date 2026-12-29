from __future__ import annotations

import time
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Callable

from api.extraction import Extractor
from api.guards import mask_pii
from api.repository import ActivityRecord, AuditEntry, Repository
from api.schemas import (
    CorrectionRequest,
    Extraction,
    HumanOutcome,
    LeadRecord,
    LeadStatus,
    ReviewCategoryCount,
    ReviewQueue,
    ReviewQueueItem,
    ScoreLabel,
    utcnow,
)
from api.scoring import score_lead, validate_extraction
from api.state import transition

REVIEW_CATEGORIES: tuple[tuple[str, str], ...] = (
    ("sensitive", "Sensitive"),
    ("human_requested", "Human requested"),
    ("ai_failure", "AI failure"),
    ("data_conflict", "Identity conflict"),
    ("clarification_timeout", "Clarification timeout"),
    ("message_limit", "Message limit"),
    ("high_potential", "High potential"),
    ("low_confidence", "Low confidence"),
    ("other", "Other"),
)
CATEGORY_ORDER = [key for key, _ in REVIEW_CATEGORIES]
CATEGORY_LABELS = dict(REVIEW_CATEGORIES)
HANDOVER_MARKERS = {
    "handover_sensitive",
    "handover_low_confidence",
    "handover_extraction_failed",
    "handover_message_limit",
    "handover_clarification_timeout",
    "identity_conflict",
    "calcom_booked",
    "calcom_rescheduled",
}


class LeadNotFound(LookupError):
    pass


class InvalidReviewState(ValueError):
    pass


class RequalifyFailed(RuntimeError):
    pass


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def categorize_review(lead: LeadRecord, activities: list[ActivityRecord]) -> list[str]:
    extracted = lead.extracted or {}
    flags = extracted.get("sensitive_flags") or []
    activity_types = {activity.type for activity in activities}
    codes: set[str] = set()
    if flags:
        codes.add("sensitive")
    if "wants_human" in flags:
        codes.add("human_requested")
    if "extraction_failed" in activity_types:
        codes.add("ai_failure")
    if "identity_conflict" in activity_types or extracted.get("identity_conflict"):
        codes.add("data_conflict")
    if "clarification_timeout" in activity_types:
        codes.add("clarification_timeout")
    if "handover_message_limit" in activity_types:
        codes.add("message_limit")
    if lead.score == ScoreLabel.HOT or (lead.points is not None and lead.points >= 70):
        codes.add("high_potential")
    if (
        (lead.confidence is not None and lead.confidence < 0.6)
        or "handover_low_confidence" in activity_types
    ):
        codes.add("low_confidence")
    if not codes:
        codes.add("other")
    return [code for code in CATEGORY_ORDER if code in codes]


def _awaiting_since(lead: LeadRecord, activities: list[ActivityRecord]) -> datetime:
    for activity in reversed(activities):
        if activity.type in HANDOVER_MARKERS:
            return activity.created_at
    return lead.updated_at


def build_review_queue_from(
    leads: list[LeadRecord],
    activities_by_lead: dict[str, list[ActivityRecord]],
    last_inbound_by_lead: dict[str, str],
) -> ReviewQueue:
    ordered = sorted(leads, key=lambda lead: _aware(lead.updated_at), reverse=True)
    items: list[ReviewQueueItem] = []
    counts: Counter[str] = Counter()
    for lead in ordered:
        activities = activities_by_lead.get(lead.id, [])
        categories = categorize_review(lead, activities)
        counts.update(categories)
        items.append(
            ReviewQueueItem(
                lead=lead,
                categories=categories,
                primary_category=categories[0],
                summary=lead.reason or ", ".join(CATEGORY_LABELS[code] for code in categories),
                last_message=last_inbound_by_lead.get(lead.id),
                awaiting_since=_awaiting_since(lead, activities),
            )
        )
    return ReviewQueue(
        items=items,
        total=len(items),
        categories=[
            ReviewCategoryCount(key=key, label=label, count=counts.get(key, 0))
            for key, label in REVIEW_CATEGORIES
        ],
    )


def build_review_queue(repo: Repository) -> ReviewQueue:
    leads = [lead for lead in repo.list_leads() if lead.status == LeadStatus.HANDED_OVER]
    activities_by_lead: dict[str, list[ActivityRecord]] = {}
    for activity in repo.list_all_activities():
        activities_by_lead.setdefault(activity.lead_id, []).append(activity)
    last_inbound_by_lead: dict[str, str] = {}
    for message in repo.list_all_messages():
        if message.direction == "in":
            last_inbound_by_lead[message.lead_id] = message.body
    return build_review_queue_from(leads, activities_by_lead, last_inbound_by_lead)


class ReviewService:
    def __init__(
        self,
        *,
        repo: Repository,
        clock: Callable[[], datetime] = utcnow,
        extractor: Extractor | None = None,
    ) -> None:
        self.repo = repo
        self.clock = clock
        self.extractor = extractor

    def list_review(self) -> list[LeadRecord]:
        leads = [lead for lead in self.repo.list_leads() if lead.status == LeadStatus.HANDED_OVER]
        return sorted(leads, key=lambda lead: lead.updated_at, reverse=True)

    def queue(self) -> ReviewQueue:
        return build_review_queue(self.repo)

    def _get(self, lead_id: str) -> LeadRecord:
        lead = self.repo.get_lead(lead_id)
        if lead is None:
            raise LeadNotFound(f"lead {lead_id} not found")
        return lead

    @staticmethod
    def _require_reviewable(lead: LeadRecord) -> None:
        if lead.status != LeadStatus.HANDED_OVER:
            raise InvalidReviewState(f"lead {lead.id} is not in human review")

    @staticmethod
    def _require_owner(lead: LeadRecord, reviewer: str) -> None:
        if lead.owner not in {"system", reviewer}:
            raise InvalidReviewState(f"lead {lead.id} is claimed by another reviewer")

    @staticmethod
    def _clean(value: str, field: str) -> str:
        cleaned = (value or "").strip()
        if not cleaned:
            raise ValueError(f"{field} is required")
        return cleaned

    def _write_audit(
        self,
        lead_id: str,
        action: str,
        decision: dict[str, Any],
        now: datetime,
        *,
        input_masked: str = "",
        model_output: dict[str, Any] | None = None,
        model: str | None = None,
        prompt_version: str | None = None,
        latency_ms: int | None = None,
    ) -> None:
        self.repo.add_audit(
            AuditEntry(
                lead_id=lead_id,
                event_id=None,
                input_masked=input_masked,
                model_output=model_output,
                decision=decision,
                action=action,
                model=model,
                prompt_version=prompt_version,
                latency_ms=latency_ms,
                created_at=now,
            )
        )

    def claim(self, lead_id: str, reviewer: str) -> LeadRecord:
        clean_reviewer = self._clean(reviewer, "reviewer")
        lead = self._get(lead_id)
        self._require_reviewable(lead)
        if lead.owner not in {"system", clean_reviewer}:
            raise InvalidReviewState(f"lead {lead_id} is already claimed")
        if lead.owner != clean_reviewer:
            previous_owner = lead.owner
            now = self.clock()
            lead.owner = clean_reviewer
            lead.updated_at = now
            self.repo.update_lead(lead)
            detail = {"owner": clean_reviewer, "previous_owner": previous_owner}
            self.repo.add_activity(lead.id, "human_claimed", actor=clean_reviewer, detail=detail, now=now)
            self._write_audit(lead.id, "human_claimed", detail, now)
        return lead

    def assign(self, lead_id: str, reviewer: str, assignee: str) -> LeadRecord:
        clean_reviewer = self._clean(reviewer, "reviewer")
        clean_assignee = self._clean(assignee, "assignee")
        lead = self._get(lead_id)
        self._require_reviewable(lead)
        previous_owner = lead.owner
        now = self.clock()
        lead.owner = clean_assignee
        lead.updated_at = now
        self.repo.update_lead(lead)
        detail = {"from": previous_owner, "to": clean_assignee}
        self.repo.add_activity(lead.id, "human_assigned", actor=clean_reviewer, detail=detail, now=now)
        self._write_audit(lead.id, "human_assigned", detail, now)
        return lead

    def correct(self, lead_id: str, request: CorrectionRequest) -> LeadRecord:
        clean_reviewer = self._clean(request.reviewer, "reviewer")
        clean_reason = (request.reason or "").strip()
        clean_notes = (request.notes or "").strip()
        if request.score is None and request.points is None and not clean_reason and not clean_notes:
            raise ValueError("provide at least one of score, points, reason or notes")
        lead = self._get(lead_id)
        self._require_reviewable(lead)
        self._require_owner(lead, clean_reviewer)
        previous = {
            "score": lead.score.value if lead.score else None,
            "points": lead.points,
            "reason": lead.reason,
        }
        if request.score is not None:
            lead.score = request.score
        if request.points is not None:
            lead.points = request.points
        if clean_reason:
            lead.reason = clean_reason
        now = self.clock()
        lead.owner = clean_reviewer
        lead.updated_at = now
        self.repo.update_lead(lead)
        corrected = {
            "score": lead.score.value if lead.score else None,
            "points": lead.points,
            "reason": lead.reason,
        }
        detail = {"previous": previous, "corrected": corrected, "notes": clean_notes or None}
        self.repo.add_activity(lead.id, "human_correction", actor=clean_reviewer, detail=detail, now=now)
        self._write_audit(lead.id, "human_correction", detail, now)
        return lead

    def requalify(self, lead_id: str, reviewer: str) -> LeadRecord:
        clean_reviewer = self._clean(reviewer, "reviewer")
        lead = self._get(lead_id)
        self._require_reviewable(lead)
        self._require_owner(lead, clean_reviewer)
        if self.extractor is None:
            raise RequalifyFailed("extractor is not configured")
        inbound = [message for message in self.repo.list_messages(lead.id) if message.direction == "in"]
        if not inbound:
            raise ValueError("no inbound message available to requalify")
        latest = inbound[-1]
        masked_input = mask_pii(latest.body, lead.email, lead.phone)
        model_name = getattr(self.extractor, "model_name", None)
        prompt_version = getattr(self.extractor, "prompt_version", None)
        started = time.perf_counter()
        try:
            raw = self.extractor.extract(latest.body, context={"source": lead.source.value})
            if isinstance(raw, Extraction):
                raw_extraction = raw
            elif isinstance(raw, dict):
                raw_extraction = Extraction.model_validate(raw)
            else:
                raise ValueError("extractor returned an invalid type")
            validated = validate_extraction(raw_extraction, latest.body)
        except Exception as exc:
            now = self.clock()
            error = mask_pii(f"{type(exc).__name__}: {exc}", lead.email, lead.phone)[:500]
            latency_ms = max(1, round((time.perf_counter() - started) * 1000))
            detail = {"error": error, "message_id": latest.id}
            self.repo.add_activity(lead.id, "requalify_failed", actor=clean_reviewer, detail=detail, now=now)
            self._write_audit(
                lead.id,
                "requalify_failed",
                detail,
                now,
                input_masked=masked_input,
                model_output={"error": error},
                model=model_name,
                prompt_version=prompt_version,
                latency_ms=latency_ms,
            )
            raise RequalifyFailed(error) from exc

        score = score_lead(validated, has_contact=bool(lead.email or lead.phone or lead.ig_handle))
        now = self.clock()
        latency_ms = max(1, round((time.perf_counter() - started) * 1000))
        lead.extracted = validated.model_dump(mode="json")
        lead.score = score.label
        lead.points = score.points
        lead.reason = score.reason
        lead.confidence = score.confidence
        lead.signals = score.signals
        lead.owner = clean_reviewer
        lead.updated_at = now
        self.repo.update_lead(lead)
        detail = {
            "label": score.label.value,
            "points": score.points,
            "confidence": score.confidence,
            "needs_human_review": score.needs_human_review,
            "disqualified": score.disqualified,
            "message_id": latest.id,
        }
        self.repo.add_activity(lead.id, "requalified", actor=clean_reviewer, detail=detail, now=now)
        self._write_audit(
            lead.id,
            "requalified",
            detail,
            now,
            input_masked=masked_input,
            model_output=raw_extraction.model_dump(mode="json"),
            model=model_name,
            prompt_version=prompt_version,
            latency_ms=latency_ms,
        )
        return lead

    def resolve(
        self, lead_id: str, reviewer: str, outcome: HumanOutcome, reason: str | None = None
    ) -> LeadRecord:
        clean_reviewer = self._clean(reviewer, "reviewer")
        clean_reason = (reason or "").strip()
        lead = self._get(lead_id)
        self._require_reviewable(lead)
        self._require_owner(lead, clean_reviewer)
        if outcome == HumanOutcome.REJECTED and not clean_reason:
            raise ValueError("reason is required when outcome is rejected")
        now = self.clock()
        lead.status = transition(lead.status, LeadStatus.CLOSED)
        lead.owner = clean_reviewer
        lead.updated_at = now
        self.repo.update_lead(lead)
        detail: dict[str, Any] = {"outcome": outcome.value}
        if clean_reason:
            detail["reason"] = clean_reason
        self.repo.add_activity(lead.id, "human_outcome", actor=clean_reviewer, detail=detail, now=now)
        self._write_audit(lead.id, "human_outcome", detail, now)
        return lead
