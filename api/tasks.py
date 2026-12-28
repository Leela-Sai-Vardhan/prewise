from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Callable

from pydantic import ValidationError

from api.guards import mask_pii
from api.pipeline import LeadPipeline
from api.replies import ReplyPoller, parse_email_reply
from api.repository import AuditEntry, Repository
from api.schemas import Extraction, LeadStatus, ScoreLabel, TickResult, utcnow
from api.scoring import score_lead
from api.state import transition

CLARIFICATION_WAIT = timedelta(hours=24)


class TaskRunner:
    def __init__(
        self,
        *,
        repo: Repository,
        pipeline: LeadPipeline,
        reply_poller: ReplyPoller | None = None,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self.repo = repo
        self.pipeline = pipeline
        self.reply_poller = reply_poller
        self.clock = clock

    def tick(self) -> TickResult:
        now = self.clock()
        result = TickResult()
        self._poll_replies(now, result)
        self._process_timeouts(now, result)
        return result

    def _poll_replies(self, now: datetime, result: TickResult) -> None:
        if self.reply_poller is None:
            return
        try:
            raw_messages = self.reply_poller.fetch_unseen()
        except Exception as exc:
            result.reply_errors += 1
            self.repo.add_error(
                stage="imap_poll",
                payload={},
                error=mask_pii(f"{type(exc).__name__}: {exc}")[:500],
                now=now,
            )
            return
        for raw in raw_messages:
            try:
                payload = parse_email_reply(raw)
            except Exception as exc:
                result.reply_errors += 1
                self.repo.add_error(
                    stage="reply_parse",
                    payload={},
                    error=mask_pii(f"{type(exc).__name__}: {exc}")[:500],
                    now=now,
                )
                continue
            result.replies_parsed += 1
            try:
                decision = self.pipeline.process(payload)
            except Exception as exc:
                result.reply_errors += 1
                self.repo.add_error(
                    stage="reply_process",
                    payload={"source_event_id": payload.source_event_id},
                    error=mask_pii(f"{type(exc).__name__}: {exc}", payload.email)[:500],
                    now=now,
                )
                continue
            if decision.duplicate_event:
                result.duplicate_replies += 1
            else:
                result.replies_processed += 1

    def _process_timeouts(self, now: datetime, result: TickResult) -> None:
        for lead in self.repo.list_leads():
            if lead.status != LeadStatus.QUALIFYING or lead.questions_asked <= 0 or lead.last_outbound_at is None:
                continue
            last_outbound = lead.last_outbound_at
            if last_outbound.tzinfo is None:
                last_outbound = last_outbound.replace(tzinfo=timezone.utc)
            if now - last_outbound < CLARIFICATION_WAIT:
                continue
            try:
                action = self._resolve_timeout(lead, now)
            except Exception as exc:
                self.repo.add_error(
                    stage="clarification_timeout",
                    payload={"lead_id": lead.id},
                    error=mask_pii(f"{type(exc).__name__}: {exc}", lead.email, lead.phone)[:500],
                    now=now,
                )
                continue
            result.clarification_timeouts += 1
            if action == "handover_clarification_timeout":
                result.handovers += 1
            else:
                result.closed += 1

    def _resolve_timeout(self, lead, now: datetime) -> str:
        try:
            extraction = Extraction.model_validate(lead.extracted)
        except ValidationError as exc:
            lead.status = transition(lead.status, LeadStatus.HANDED_OVER)
            lead.updated_at = now
            self.repo.update_lead(lead)
            action = "handover_clarification_timeout"
            detail = {"action": action, "error": mask_pii(str(exc), lead.email, lead.phone)[:500]}
            self.repo.add_activity(lead.id, "clarification_timeout", detail=detail, now=now)
            self._write_timeout_audit(lead.id, action, detail, now)
            return action

        score = score_lead(extraction, has_contact=bool(lead.email or lead.phone or lead.ig_handle))
        lead.score = score.label
        lead.points = score.points
        lead.reason = score.reason
        lead.confidence = score.confidence
        lead.signals = score.signals
        lead.status = transition(lead.status, LeadStatus.SCORED)
        if extraction.sensitive_flags or (not score.disqualified and score.label != ScoreLabel.COLD):
            target_status = LeadStatus.HANDED_OVER
            action = "handover_clarification_timeout"
        else:
            target_status = LeadStatus.CLOSED
            action = "close_clarification_timeout"
        lead.status = transition(lead.status, target_status)
        lead.updated_at = now
        self.repo.update_lead(lead)
        detail = {
            "action": action,
            "label": score.label.value,
            "points": score.points,
            "confidence": score.confidence,
        }
        self.repo.add_activity(lead.id, "clarification_timeout", detail=detail, now=now)
        self._write_timeout_audit(lead.id, action, detail, now)
        return action

    def _write_timeout_audit(self, lead_id: str, action: str, detail: dict, now: datetime) -> None:
        self.repo.add_audit(
            AuditEntry(
                lead_id=lead_id,
                event_id=None,
                input_masked="",
                model_output=None,
                decision=detail,
                action=action,
                model=None,
                prompt_version=None,
                latency_ms=None,
                created_at=now,
            )
        )
