from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime
from typing import Any

from api.guards import mask_email
from api.normalize import normalize_email
from api.repository import Repository
from api.schemas import CalcomResult, Identity, LeadStatus, utcnow
from api.state import can_transition, transition

SUPPORTED_TRIGGERS = {"BOOKING_CREATED", "BOOKING_RESCHEDULED", "BOOKING_CANCELLED"}


def verify_calcom_signature(raw_body: bytes, signature: str | None, secret: str) -> bool:
    if not secret or not signature:
        return False
    provided = signature.strip()
    if provided.lower().startswith("sha256="):
        provided = provided[7:]
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, provided.lower())


def _attendee_emails(body: dict[str, Any]) -> list[str]:
    emails: set[str] = set()
    attendees = body.get("attendees")
    if isinstance(attendees, list):
        for attendee in attendees:
            if isinstance(attendee, dict):
                email = normalize_email(attendee.get("email"))
                if email:
                    emails.add(email)
    attendee = body.get("attendee")
    if isinstance(attendee, dict):
        email = normalize_email(attendee.get("email"))
        if email:
            emails.add(email)
    return sorted(emails)


def process_calcom_event(repo: Repository, payload: Any, *, now: datetime | None = None) -> CalcomResult:
    now = now or utcnow()
    if not isinstance(payload, dict):
        raise ValueError("Cal.com payload must be a JSON object")
    trigger = str(payload.get("triggerEvent") or payload.get("trigger") or "").strip().upper()
    if trigger not in SUPPORTED_TRIGGERS:
        return CalcomResult(status="ignored_event", action="ignored_event", trigger_event=trigger or None)

    body = payload.get("payload") if isinstance(payload.get("payload"), dict) else {}
    booking_uid = str(body.get("uid") or body.get("bookingId") or body.get("id") or "").strip() or None
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    fallback_id = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]
    event_id, duplicate = repo.claim_event(
        idempotency_key=f"calcom:{booking_uid or fallback_id}:{trigger}",
        source="calcom",
        payload=payload,
        now=now,
    )
    if duplicate:
        return CalcomResult(
            status="ignored_duplicate",
            action="ignored_duplicate_event",
            booking_uid=booking_uid,
            trigger_event=trigger,
        )

    emails = _attendee_emails(body)
    identities = [Identity(type="email", value=email) for email in emails]
    matched_ids = repo.find_lead_ids_by_identities(identities) if identities else set()
    if not matched_ids:
        error = "no matching lead for booking attendee"
        repo.mark_event(event_id, "failed", now, error=error)
        repo.add_error(
            stage="calcom",
            payload={
                "trigger_event": trigger,
                "booking_uid": booking_uid,
                "attendee_emails_masked": [mask_email(email) for email in emails],
            },
            error=error,
            now=now,
        )
        return CalcomResult(
            status="unmatched",
            action="unmatched_booking",
            booking_uid=booking_uid,
            trigger_event=trigger,
            error=error,
        )
    if len(matched_ids) > 1:
        error = "booking attendee matches multiple leads"
        repo.mark_event(event_id, "failed", now, error=error)
        repo.add_error(
            stage="calcom",
            payload={
                "trigger_event": trigger,
                "booking_uid": booking_uid,
                "matched_lead_ids": sorted(matched_ids),
            },
            error=error,
            now=now,
        )
        return CalcomResult(
            status="conflict",
            action="identity_conflict",
            booking_uid=booking_uid,
            trigger_event=trigger,
            error=error,
        )

    lead = repo.get_lead(next(iter(matched_ids)))
    if lead is None:
        error = "matched lead disappeared"
        repo.mark_event(event_id, "failed", now, error=error)
        repo.add_error(
            stage="calcom",
            payload={"trigger_event": trigger, "booking_uid": booking_uid},
            error=error,
            now=now,
        )
        return CalcomResult(status="failed", action="failed", booking_uid=booking_uid, trigger_event=trigger, error=error)

    if lead.status == LeadStatus.OPTED_OUT:
        repo.add_activity(
            lead.id,
            "calcom_booking_on_opted_out",
            detail={"trigger_event": trigger, "booking_uid": booking_uid},
            now=now,
        )
        repo.mark_event(event_id, "processed", now)
        return CalcomResult(
            status="ignored_opted_out",
            action="opted_out_lead_booking_recorded",
            lead_id=lead.id,
            booking_uid=booking_uid,
            trigger_event=trigger,
        )

    if trigger == "BOOKING_CANCELLED":
        repo.add_activity(
            lead.id,
            "calcom_cancelled",
            detail={"booking_uid": booking_uid, "start_time": body.get("startTime")},
            now=now,
        )
        repo.mark_event(event_id, "processed", now)
        return CalcomResult(
            status="processed",
            action="booking_cancelled",
            lead_id=lead.id,
            booking_uid=booking_uid,
            trigger_event=trigger,
        )

    if lead.status != LeadStatus.HANDED_OVER:
        if not can_transition(lead.status, LeadStatus.HANDED_OVER):
            if can_transition(lead.status, LeadStatus.QUALIFYING):
                lead.status = transition(lead.status, LeadStatus.QUALIFYING)
            lead.status = transition(lead.status, LeadStatus.HANDED_OVER)
        else:
            lead.status = transition(lead.status, LeadStatus.HANDED_OVER)
        lead.updated_at = now
        repo.update_lead(lead)

    activity_type = "calcom_booked" if trigger == "BOOKING_CREATED" else "calcom_rescheduled"
    repo.add_activity(
        lead.id,
        activity_type,
        detail={
            "booking_uid": booking_uid,
            "start_time": body.get("startTime"),
            "event_type": body.get("type"),
        },
        now=now,
    )
    repo.mark_event(event_id, "processed", now)
    return CalcomResult(
        status="processed",
        action="booking_handover" if trigger == "BOOKING_CREATED" else "reschedule_handover",
        lead_id=lead.id,
        booking_uid=booking_uid,
        trigger_event=trigger,
    )
