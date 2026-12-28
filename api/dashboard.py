from __future__ import annotations

from dataclasses import asdict
from uuid import uuid4

from api.pipeline import LeadPipeline
from api.repository import Repository
from api.review import LeadNotFound
from api.schemas import (
    ActivityView,
    AuditView,
    IngestRequest,
    LeadDetail,
    LeadRecord,
    MessageView,
    PipelineDecision,
    ReplyRequest,
)


class DashboardService:
    def __init__(self, *, repo: Repository, pipeline: LeadPipeline) -> None:
        self.repo = repo
        self.pipeline = pipeline

    def list_leads(self) -> list[LeadRecord]:
        return sorted(self.repo.list_leads(), key=lambda lead: lead.updated_at, reverse=True)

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
