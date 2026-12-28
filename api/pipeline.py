from __future__ import annotations

import os
import time
from datetime import datetime
from typing import Callable, Iterable

from api.extraction import ExtractionError, Extractor
from api.guards import mask_pii, run_guards
from api.mail import MailSender, is_email_allowed, parse_allowlist
from api.normalize import build_identities, normalize_lead
from api.repository import AuditEntry, Repository
from api.schemas import (
    Extraction,
    GuardResult,
    IngestRequest,
    LeadRecord,
    LeadStatus,
    NormalizedLead,
    PipelineDecision,
    Route,
    ScoreLabel,
    SensitiveFlag,
    Source,
    utcnow,
)
from api.scoring import score_lead, validate_extraction
from api.state import transition
from api.templates import (
    booking_body,
    build_clarifying_questions,
    clarification_body,
    email_subject,
    follow_up_body,
    nurture_body,
)


class LeadPipeline:
    def __init__(
        self,
        *,
        repo: Repository,
        extractor: Extractor,
        booking_url: str | None = None,
        clock: Callable[[], datetime] = utcnow,
        mail_sender: MailSender | None = None,
        email_allowlist: str | Iterable[str] | None = None,
        email_subject: str = "Your Prewise enquiry",
    ) -> None:
        self.repo = repo
        self.extractor = extractor
        self.booking_url = booking_url if booking_url is not None else os.getenv("CALCOM_EVENT_URL")
        self.clock = clock
        self.mail_sender = mail_sender
        if email_allowlist is None:
            self.email_allowlist = frozenset()
        elif isinstance(email_allowlist, str):
            self.email_allowlist = parse_allowlist(email_allowlist)
        else:
            self.email_allowlist = parse_allowlist(",".join(email_allowlist))
        self.email_subject = email_subject

    def process(self, payload: IngestRequest) -> PipelineDecision:
        started = time.perf_counter()
        now = self.clock()
        normalized = normalize_lead(payload)
        event_id, duplicate = self.repo.claim_event(
            idempotency_key=normalized.idempotency_key,
            source=normalized.source.value,
            payload=normalized.raw,
            now=now,
        )
        if duplicate:
            decision = PipelineDecision(
                event_id=event_id,
                action="ignored_duplicate_event",
                duplicate_event=True,
                route=Route.NONE,
            )
            self._write_audit(
                lead_id=None,
                event_id=event_id,
                normalized=normalized,
                raw_extraction=None,
                decision=decision,
                action=decision.action,
                started=started,
                now=now,
            )
            return decision

        try:
            decision = self._process_event(event_id, normalized, started, now)
        except Exception as exc:
            self.repo.mark_event(event_id, "failed", now, error=type(exc).__name__)
            raise
        self.repo.mark_event(event_id, "processed", now)
        return decision

    def _process_event(
        self, event_id: str, normalized: NormalizedLead, started: float, now: datetime
    ) -> PipelineDecision:
        guard = run_guards(normalized.message)
        identities = build_identities(normalized)
        matches = self.repo.find_lead_ids_by_identities(identities)
        if len(matches) > 1:
            return self._handle_identity_conflict(event_id, normalized, guard, matches, started, now)

        duplicate_lead = bool(matches)
        if matches:
            lead = self.repo.get_lead(next(iter(matches)))
            if lead is None:
                raise RuntimeError("matched lead disappeared")
            for identity in identities:
                self.repo.add_identity(lead.id, identity)
            if normalized.name and not lead.name:
                lead.name = normalized.name
            if normalized.email and not lead.email:
                lead.email = normalized.email
            if normalized.phone and not lead.phone:
                lead.phone = normalized.phone
            if normalized.ig_handle and not lead.ig_handle:
                lead.ig_handle = normalized.ig_handle
            lead.updated_at = now
            self.repo.update_lead(lead)
        else:
            lead = self.repo.create_lead(normalized, now)
            for identity in identities:
                self.repo.add_identity(lead.id, identity)
            lead = self.repo.get_lead(lead.id) or lead

        self.repo.add_message(
            lead_id=lead.id,
            direction="in",
            channel=normalized.source.value,
            body=normalized.message,
            send_key=None,
            status="received",
            now=now,
        )
        self.repo.add_activity(
            lead.id,
            "inbound_received",
            detail={"event_id": event_id, "source": normalized.source.value},
            now=now,
        )

        if guard.opt_out or lead.opted_out or lead.status == LeadStatus.OPTED_OUT:
            return self._handle_opt_out(lead, event_id, normalized, guard, duplicate_lead, started, now)

        if lead.status != LeadStatus.QUALIFYING:
            lead.status = transition(lead.status, LeadStatus.QUALIFYING)
            lead.updated_at = now
            self.repo.update_lead(lead)

        inbound_bodies = [
            msg.body.strip()
            for msg in self.repo.list_messages(lead.id)
            if msg.direction == "in" and msg.body and msg.body.strip()
        ]
        extraction_text = "\n\n".join(inbound_bodies) if inbound_bodies else normalized.message

        usage_before = self._usage_snapshot()
        try:
            extracted = self.extractor.extract(
                extraction_text,
                context={"source": normalized.source.value},
            )
            if isinstance(extracted, dict):
                raw_extraction = Extraction.model_validate(extracted)
            elif isinstance(extracted, Extraction):
                raw_extraction = extracted
            else:
                raise ExtractionError("extractor returned an invalid type")
        except Exception as exc:
            usage = self._usage_delta(usage_before)
            return self._handle_extraction_failure(
                lead, event_id, normalized, guard, duplicate_lead, exc, started, now, usage=usage
            )
        usage = self._usage_delta(usage_before)

        fresh = self.repo.get_lead(lead.id)
        if fresh is None:
            raise RuntimeError("lead disappeared during extraction")
        if fresh.opted_out or fresh.status == LeadStatus.OPTED_OUT:
            return self._handle_opt_out(fresh, event_id, normalized, guard, duplicate_lead, started, now)

        validated = validate_extraction(raw_extraction, extraction_text)
        sensitive_flags = sorted(
            {*[SensitiveFlag(reason) for reason in guard.sensitive_reasons], *validated.sensitive_flags},
            key=lambda flag: flag.value,
        )
        score = score_lead(
            validated,
            has_contact=bool(lead.email or lead.phone or lead.ig_handle),
        )

        questions: list[str] = []
        if (
            not sensitive_flags
            and not score.needs_human_review
            and not score.disqualified
            and lead.questions_asked < 2
        ):
            questions = build_clarifying_questions(validated, lead)[: 2 - lead.questions_asked]

        if questions:
            route = Route.CLARIFY
            action = "ask_clarifying_questions"
            target_status = LeadStatus.QUALIFYING
        elif sensitive_flags:
            route = Route.HUMAN
            action = "handover_sensitive"
            target_status = LeadStatus.HANDED_OVER
        elif score.needs_human_review:
            route = Route.HUMAN
            action = "handover_low_confidence"
            target_status = LeadStatus.HANDED_OVER
        elif score.disqualified:
            route = Route.PARK
            action = "park"
            target_status = LeadStatus.CLOSED
        elif score.label == ScoreLabel.HOT:
            route = Route.BOOK
            action = "start_booking"
            target_status = LeadStatus.FOLLOW_UP_SENT
        elif score.label == ScoreLabel.WARM:
            route = Route.FOLLOW_UP
            action = "send_follow_up"
            target_status = LeadStatus.FOLLOW_UP_SENT
        else:
            route = Route.NURTURE
            action = "send_nurture"
            target_status = LeadStatus.NURTURE

        outbound_actions = {"ask_clarifying_questions", "start_booking", "send_follow_up", "send_nurture"}
        if action in outbound_actions and lead.message_count >= 4:
            route = Route.HUMAN
            action = "handover_message_limit"
            target_status = LeadStatus.HANDED_OVER
            questions = []

        lead.extracted = validated.model_dump(mode="json")
        lead.score = score.label
        lead.points = score.points
        lead.reason = score.reason
        lead.confidence = score.confidence
        lead.signals = score.signals
        if route != Route.CLARIFY:
            lead.status = transition(lead.status, LeadStatus.SCORED)
            lead.status = transition(lead.status, target_status)
        lead.updated_at = now
        self.repo.update_lead(lead)
        self.repo.add_activity(
            lead.id,
            "scored",
            detail={
                "label": score.label.value,
                "points": score.points,
                "confidence": score.confidence,
                "needs_human_review": score.needs_human_review,
                "disqualified": score.disqualified,
                "route": route.value,
            },
            now=now,
        )

        if action in outbound_actions:
            if route == Route.CLARIFY:
                body = clarification_body(questions, name=lead.name)
            elif route == Route.BOOK:
                body = booking_body(self.booking_url, name=lead.name)
            elif route == Route.FOLLOW_UP:
                body = follow_up_body(name=lead.name)
            else:
                body = nurture_body(name=lead.name)
            if self._record_outbound(lead, normalized, body, action, now, subject=email_subject(route)):
                if route == Route.CLARIFY:
                    lead.questions_asked += len(questions)
                lead.updated_at = now
                self.repo.update_lead(lead)

        self.repo.add_activity(
            lead.id,
            action,
            detail={"route": route.value, "status": lead.status.value, "message_count": lead.message_count},
            now=now,
        )

        decision = PipelineDecision(
            lead_id=lead.id,
            event_id=event_id,
            action=action,
            duplicate_lead=duplicate_lead,
            route=route,
            status=lead.status,
            score=score,
            clarifying_questions=questions,
            guard=guard,
            sensitive_flags=sensitive_flags,
        )
        self._write_audit(
            lead_id=lead.id,
            event_id=event_id,
            normalized=normalized,
            raw_extraction=raw_extraction,
            decision=decision,
            action=action,
            started=started,
            now=now,
            input_tokens=usage[0],
            output_tokens=usage[1],
        )
        return decision

    def _handle_identity_conflict(
        self,
        event_id: str,
        normalized: NormalizedLead,
        guard: GuardResult,
        matched_ids: set[str],
        started: float,
        now: datetime,
    ) -> PipelineDecision:
        conflict_lead = self.repo.create_lead(
            normalized,
            now,
            extracted={"identity_conflict": sorted(matched_ids)},
        )
        conflict_lead.status = transition(conflict_lead.status, LeadStatus.HANDED_OVER)
        conflict_lead.updated_at = now
        self.repo.update_lead(conflict_lead)
        self.repo.add_message(
            lead_id=conflict_lead.id,
            direction="in",
            channel=normalized.source.value,
            body=normalized.message,
            send_key=None,
            status="received",
            now=now,
        )
        for matched_id in sorted(matched_ids):
            self.repo.add_activity(
                matched_id,
                "identity_conflict_flagged",
                detail={"event_id": event_id, "conflict_lead_id": conflict_lead.id},
                now=now,
            )
        self.repo.add_activity(
            conflict_lead.id,
            "identity_conflict",
            detail={"matched_lead_ids": sorted(matched_ids)},
            now=now,
        )
        decision = PipelineDecision(
            lead_id=conflict_lead.id,
            event_id=event_id,
            action="identity_conflict",
            route=Route.HUMAN,
            status=conflict_lead.status,
            guard=guard,
            error="identities match multiple existing leads",
        )
        self._write_audit(
            lead_id=conflict_lead.id,
            event_id=event_id,
            normalized=normalized,
            raw_extraction=None,
            decision=decision,
            action=decision.action,
            started=started,
            now=now,
        )
        return decision

    def _handle_opt_out(
        self,
        lead: LeadRecord,
        event_id: str,
        normalized: NormalizedLead,
        guard: GuardResult,
        duplicate_lead: bool,
        started: float,
        now: datetime,
    ) -> PipelineDecision:
        if lead.status != LeadStatus.OPTED_OUT:
            lead.status = transition(lead.status, LeadStatus.OPTED_OUT)
            lead.opted_out = True
            lead.updated_at = now
            self.repo.update_lead(lead)
            self.repo.add_activity(lead.id, "opted_out", detail={"event_id": event_id}, now=now)
            action = "opted_out"
        else:
            if not lead.opted_out:
                lead.opted_out = True
                lead.updated_at = now
                self.repo.update_lead(lead)
            action = "already_opted_out"
        decision = PipelineDecision(
            lead_id=lead.id,
            event_id=event_id,
            action=action,
            duplicate_lead=duplicate_lead,
            route=Route.OPT_OUT,
            status=lead.status,
            guard=guard,
        )
        self._write_audit(
            lead_id=lead.id,
            event_id=event_id,
            normalized=normalized,
            raw_extraction=None,
            decision=decision,
            action=action,
            started=started,
            now=now,
        )
        return decision

    def _handle_extraction_failure(
        self,
        lead: LeadRecord,
        event_id: str,
        normalized: NormalizedLead,
        guard: GuardResult,
        duplicate_lead: bool,
        exc: Exception,
        started: float,
        now: datetime,
        *,
        usage: tuple[int | None, int | None] = (None, None),
    ) -> PipelineDecision:
        error_message = mask_pii(f"{type(exc).__name__}: {exc}", normalized.email, normalized.phone)[:500]
        lead.status = transition(lead.status, LeadStatus.HANDED_OVER)
        lead.updated_at = now
        self.repo.update_lead(lead)
        self.repo.add_error(
            stage="extraction",
            payload={
                "lead_id": lead.id,
                "event_id": event_id,
                "source": normalized.source.value,
                "message_masked": mask_pii(normalized.message, normalized.email, normalized.phone),
            },
            error=error_message,
            now=now,
        )
        self.repo.add_activity(
            lead.id,
            "extraction_failed",
            detail={"event_id": event_id, "error": error_message},
            now=now,
        )
        decision = PipelineDecision(
            lead_id=lead.id,
            event_id=event_id,
            action="handover_extraction_failed",
            duplicate_lead=duplicate_lead,
            route=Route.HUMAN,
            status=lead.status,
            guard=guard,
            error=error_message,
        )
        self._write_audit(
            lead_id=lead.id,
            event_id=event_id,
            normalized=normalized,
            raw_extraction=None,
            decision=decision,
            action=decision.action,
            started=started,
            now=now,
            input_tokens=usage[0],
            output_tokens=usage[1],
        )
        return decision

    def _record_outbound(
        self,
        lead: LeadRecord,
        normalized: NormalizedLead,
        body: str,
        action: str,
        now: datetime,
        *,
        subject: str | None = None,
    ) -> bool:
        fresh = self.repo.get_lead(lead.id)
        if fresh is None or fresh.opted_out or fresh.status == LeadStatus.OPTED_OUT:
            self.repo.add_activity(lead.id, "send_blocked_opt_out", detail={"action": action}, now=now)
            return False
        if fresh.message_count >= 4:
            self.repo.add_activity(lead.id, "send_blocked_message_limit", detail={"action": action}, now=now)
            return False
        if fresh.status not in {LeadStatus.QUALIFYING, LeadStatus.FOLLOW_UP_SENT, LeadStatus.NURTURE}:
            self.repo.add_activity(
                lead.id,
                "send_blocked_status",
                detail={"action": action, "status": fresh.status.value},
                now=now,
            )
            return False

        next_count = lead.message_count + 1
        send_key = f"{lead.id}:{action}:{next_count}"
        if self.repo.has_send_key(send_key):
            return False
        if lead.email:
            channel = "email"
        elif normalized.source == Source.INSTAGRAM:
            channel = "instagram"
        else:
            channel = "chat"

        status = "simulated"
        provider_id: str | None = None
        send_error: str | None = None
        if channel == "email" and self.mail_sender is not None and is_email_allowed(lead.email, self.email_allowlist):
            try:
                result = self.mail_sender.send(
                    to=lead.email or "",
                    subject=subject or self.email_subject,
                    body=body,
                    send_key=send_key,
                )
                status = result.status
                provider_id = result.provider_id
            except Exception as exc:
                status = "failed"
                send_error = mask_pii(str(exc), lead.email, lead.phone)[:500]
                self.repo.add_error(
                    stage="email_send",
                    payload={"lead_id": lead.id, "send_key": send_key, "action": action},
                    error=send_error,
                    now=now,
                )
                self.repo.add_activity(
                    lead.id,
                    "email_send_failed",
                    detail={"send_key": send_key, "action": action, "error": send_error},
                    now=now,
                )

        self.repo.add_message(
            lead_id=lead.id,
            direction="out",
            channel=channel,
            body=body,
            send_key=send_key,
            status=status,
            now=now,
            provider_id=provider_id,
            error=send_error,
        )
        lead.message_count = next_count
        lead.last_outbound_at = now
        return True

    def _usage_snapshot(self) -> tuple[int, int, int]:
        return (
            int(getattr(self.extractor, "api_calls", 0) or 0),
            int(getattr(self.extractor, "total_input_tokens", 0) or 0),
            int(getattr(self.extractor, "total_output_tokens", 0) or 0),
        )

    def _usage_delta(self, before: tuple[int, int, int]) -> tuple[int | None, int | None]:
        after = self._usage_snapshot()
        input_delta = max(0, after[1] - before[1])
        output_delta = max(0, after[2] - before[2])
        return (input_delta or None, output_delta or None)

    def _write_audit(
        self,
        *,
        lead_id: str | None,
        event_id: str | None,
        normalized: NormalizedLead,
        raw_extraction: Extraction | None,
        decision: PipelineDecision,
        action: str,
        started: float,
        now: datetime,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
    ) -> None:
        self.repo.add_audit(
            AuditEntry(
                lead_id=lead_id,
                event_id=event_id,
                input_masked=mask_pii(normalized.message, normalized.email, normalized.phone),
                model_output=raw_extraction.model_dump(mode="json") if raw_extraction else None,
                decision=decision.model_dump(mode="json"),
                action=action,
                model=getattr(self.extractor, "model_name", None),
                prompt_version=getattr(self.extractor, "prompt_version", None),
                latency_ms=max(1, round((time.perf_counter() - started) * 1000)),
                created_at=now,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
            )
        )
