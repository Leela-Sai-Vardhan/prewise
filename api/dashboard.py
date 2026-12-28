from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone
from uuid import uuid4

from api.pipeline import LeadPipeline
from api.repository import Repository
from api.review import LeadNotFound
from api.schemas import (
    ActivityView,
    AuditPage,
    AuditView,
    IngestRequest,
    LeadDetail,
    LeadRecord,
    LeadStatus,
    MessageView,
    PipelineDecision,
    ReplyRequest,
    ScoreLabel,
)

LEAD_SORT_KEYS = {"updated_at", "created_at", "points", "confidence", "name", "status", "score"}
CLASSIFICATIONS = {"hot", "warm", "cold", "unscored"}


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def _lead_sort_value(lead: LeadRecord, key: str) -> object:
    if key == "updated_at":
        return _aware(lead.updated_at)
    if key == "created_at":
        return _aware(lead.created_at)
    if key == "points":
        return lead.points if lead.points is not None else -1
    if key == "confidence":
        return lead.confidence if lead.confidence is not None else -1.0
    if key == "name":
        return (lead.name or "").casefold()
    if key == "status":
        return lead.status.value.casefold()
    if key == "score":
        return (lead.score.value if lead.score else "zzz").casefold()
    raise ValueError(f"unsupported sort key: {key}")


class DashboardService:
    def __init__(self, *, repo: Repository, pipeline: LeadPipeline) -> None:
        self.repo = repo
        self.pipeline = pipeline

    def list_leads(self) -> list[LeadRecord]:
        return sorted(self.repo.list_leads(), key=lambda lead: lead.updated_at, reverse=True)

    def query_leads(
        self,
        *,
        q: str | None = None,
        classification: str | None = None,
        source: str | None = None,
        status: str | None = None,
        confidence_min: float | None = None,
        confidence_max: float | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        sort: str = "updated_at",
        order: str = "desc",
        limit: int | None = None,
        offset: int = 0,
    ) -> tuple[list[LeadRecord], int]:
        clean_sort = (sort or "updated_at").strip().lower()
        if clean_sort not in LEAD_SORT_KEYS:
            raise ValueError(f"unsupported sort: {sort}")
        clean_order = (order or "desc").strip().lower()
        if clean_order not in {"asc", "desc"}:
            raise ValueError(f"unsupported order: {order}")
        if limit is not None and limit < 1:
            raise ValueError("limit must be at least 1")
        if offset < 0:
            raise ValueError("offset must not be negative")

        clean_classification = (classification or "").strip().lower() or None
        if clean_classification == "all":
            clean_classification = None
        if clean_classification is not None and clean_classification not in CLASSIFICATIONS:
            raise ValueError(f"unsupported classification: {classification}")
        target_score = {
            "hot": ScoreLabel.HOT,
            "warm": ScoreLabel.WARM,
            "cold": ScoreLabel.COLD,
        }.get(clean_classification or "")

        clean_source = (source or "").strip().lower() or None
        if clean_source is not None and clean_source not in {"website", "instagram", "email"}:
            raise ValueError(f"unsupported source: {source}")

        clean_status: LeadStatus | None = None
        if (status or "").strip():
            status_map = {item.value.casefold(): item for item in LeadStatus}
            clean_status = status_map.get(status.strip().casefold())  # type: ignore[union-attr]
            if clean_status is None:
                raise ValueError(f"unsupported status: {status}")

        if confidence_min is not None and not 0 <= confidence_min <= 1:
            raise ValueError("confidence_min must be between 0 and 1")
        if confidence_max is not None and not 0 <= confidence_max <= 1:
            raise ValueError("confidence_max must be between 0 and 1")
        if confidence_min is not None and confidence_max is not None and confidence_min > confidence_max:
            raise ValueError("confidence_min must not exceed confidence_max")

        start = _aware(date_from) if date_from is not None else None
        end = _aware(date_to) if date_to is not None else None
        if start is not None and end is not None and start > end:
            raise ValueError("from must not be after to")
        needle = (q or "").strip().casefold()

        filtered: list[LeadRecord] = []
        for lead in self.repo.list_leads():
            if clean_classification == "unscored":
                if lead.score is not None:
                    continue
            elif target_score is not None and lead.score != target_score:
                continue
            if clean_source is not None and lead.source.value != clean_source:
                continue
            if clean_status is not None and lead.status != clean_status:
                continue
            if confidence_min is not None and (lead.confidence is None or lead.confidence < confidence_min):
                continue
            if confidence_max is not None and (lead.confidence is None or lead.confidence > confidence_max):
                continue
            created_at = _aware(lead.created_at)
            if start is not None and created_at < start:
                continue
            if end is not None and created_at > end:
                continue
            if needle:
                haystack = " ".join(
                    str(part)
                    for part in (
                        lead.name,
                        lead.email,
                        lead.phone,
                        lead.ig_handle,
                        lead.source.value,
                        lead.status.value,
                        lead.score.value if lead.score else "unscored",
                        lead.owner,
                        lead.reason,
                        lead.id,
                    )
                    if part
                ).casefold()
                if needle not in haystack:
                    continue
            filtered.append(lead)

        filtered.sort(key=lambda lead: _aware(lead.updated_at), reverse=True)
        filtered.sort(key=lambda lead: _lead_sort_value(lead, clean_sort), reverse=clean_order == "desc")
        total = len(filtered)
        page = filtered[offset:] if limit is None else filtered[offset : offset + limit]
        return page, total

    def audit_page(
        self,
        *,
        lead_id: str | None = None,
        action: str | None = None,
        model: str | None = None,
        prompt_version: str | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> AuditPage:
        if limit < 1 or limit > 200:
            raise ValueError("limit must be between 1 and 200")
        if offset < 0:
            raise ValueError("offset must not be negative")
        start = _aware(date_from) if date_from is not None else None
        end = _aware(date_to) if date_to is not None else None
        if start is not None and end is not None and start > end:
            raise ValueError("from must not be after to")
        clean_lead = (lead_id or "").strip() or None
        clean_action = (action or "").strip().casefold() or None
        clean_model = (model or "").strip().casefold() or None
        clean_prompt = (prompt_version or "").strip().casefold() or None

        entries = self.repo.list_audit(clean_lead)
        matched = []
        for entry in entries:
            if clean_action is not None and (entry.action or "").casefold() != clean_action:
                continue
            if clean_model is not None and (entry.model or "").casefold() != clean_model:
                continue
            if clean_prompt is not None and (entry.prompt_version or "").casefold() != clean_prompt:
                continue
            created_at = _aware(entry.created_at)
            if start is not None and created_at < start:
                continue
            if end is not None and created_at > end:
                continue
            matched.append(entry)
        matched.sort(key=lambda entry: _aware(entry.created_at), reverse=True)
        total = len(matched)
        page = matched[offset : offset + limit]
        return AuditPage(
            items=[AuditView.model_validate(asdict(entry)) for entry in page],
            total=total,
            limit=limit,
            offset=offset,
        )

    def get_detail(self, lead_id: str) -> LeadDetail:
        lead = self.repo.get_lead(lead_id)
        if lead is None:
            raise LeadNotFound(f"lead {lead_id} not found")
        return LeadDetail(
            lead=lead,
            messages=[MessageView.model_validate(asdict(message)) for message in self.repo.list_messages(lead_id)],
            activities=[ActivityView.model_validate(asdict(activity)) for activity in self.repo.list_activities(lead_id)],
            audit=[AuditView.model_validate(asdict(entry)) for entry in self.repo.list_audit(lead_id)],
        )

    def reply(self, lead_id: str, request: ReplyRequest) -> PipelineDecision:
        lead = self.repo.get_lead(lead_id)
        if lead is None:
            raise LeadNotFound(f"lead {lead_id} not found")
        payload = IngestRequest(
            source=lead.source,
            source_event_id=request.source_event_id or f"chat:{uuid4()}",
            name=lead.name,
            email=lead.email,
            phone=lead.phone,
            ig_handle=lead.ig_handle,
            message=request.message,
        )
        return self.pipeline.process(payload)
