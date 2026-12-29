from __future__ import annotations

import os
from datetime import datetime
from typing import Any, Sequence
from uuid import UUID, uuid4

import httpx

from api.repository import (
    ActivityRecord,
    AuditEntry,
    DuplicateSendKey,
    ErrorRecord,
    EventRecord,
    IdentityConflictError,
    MessageRecord,
    Repository,
)
from api.schemas import Identity, LeadRecord, LeadStatus, NormalizedLead


def _dt(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    raise ValueError(f"expected datetime, got {value!r}")


def _message_record(row: dict[str, Any]) -> MessageRecord:
    return MessageRecord(
        id=str(row["id"]),
        lead_id=str(row["lead_id"]),
        direction=row["direction"],
        channel=row["channel"],
        body=row["body"],
        send_key=row.get("send_key"),
        status=row["status"],
        created_at=_dt(row["created_at"]),
        provider_id=row.get("provider_id"),
        error=row.get("error"),
    )


def _activity_record(row: dict[str, Any]) -> ActivityRecord:
    return ActivityRecord(
        lead_id=str(row["lead_id"]),
        type=row["type"],
        actor=row["actor"],
        detail=row.get("detail") or {},
        created_at=_dt(row["created_at"]),
    )


def _audit_entry(row: dict[str, Any]) -> AuditEntry:
    event_id = row.get("event_id")
    return AuditEntry(
        lead_id=str(row["lead_id"]) if row.get("lead_id") else None,
        event_id=str(event_id) if event_id is not None else None,
        input_masked=row.get("input_masked") or "",
        model_output=row.get("model_output"),
        decision=row.get("decision"),
        action=row.get("action"),
        model=row.get("model"),
        prompt_version=row.get("prompt_version"),
        latency_ms=row.get("latency_ms"),
        created_at=_dt(row["created_at"]),
        input_tokens=row.get("input_tokens"),
        output_tokens=row.get("output_tokens"),
    )


def _event_record(row: dict[str, Any]) -> EventRecord:
    return EventRecord(
        id=str(row["id"]),
        source=row["source"],
        idempotency_key=row["idempotency_key"],
        payload=row.get("payload") or {},
        state=row["state"],
        created_at=_dt(row["created_at"]),
        error=row.get("error"),
        processed_at=_dt(row["processed_at"]) if row.get("processed_at") else None,
    )


def _error_record(row: dict[str, Any]) -> ErrorRecord:
    return ErrorRecord(
        stage=row["stage"],
        payload=row.get("payload") or {},
        attempts=int(row["attempts"]),
        last_error=row.get("last_error") or "",
        next_retry_at=_dt(row["next_retry_at"]),
        state=row["state"],
        created_at=_dt(row["created_at"]),
    )


class SupabaseRepository(Repository):
    def __init__(self, *, url: str, service_role_key: str, timeout: float = 20.0, transport: httpx.BaseTransport | None = None) -> None:
        if not url.strip() or not service_role_key.strip():
            raise ValueError("Supabase URL and service role key are required")
        self._client = httpx.Client(
            base_url=url.rstrip("/") + "/rest/v1/",
            headers={
                "apikey": service_role_key,
                "Authorization": f"Bearer {service_role_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            timeout=timeout,
            transport=transport,
        )

    @classmethod
    def from_env(cls) -> "SupabaseRepository":
        url = os.getenv("SUPABASE_URL", "").strip()
        key = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
        if not url or not key:
            raise ValueError("SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are required")
        return cls(url=url, service_role_key=key)

    def close(self) -> None:
        self._client.close()

    @staticmethod
    def _first(response: httpx.Response, record: str) -> dict[str, Any]:
        if not response.is_success:
            response.raise_for_status()
        rows = response.json() if response.content else []
        if not rows:
            raise KeyError(f"{record} not found")
        return rows[0]

    def claim_event(self, *, idempotency_key: str, source: str, payload: dict[str, Any], now: datetime) -> tuple[str, bool]:
        response = self._client.post(
            "webhook_events",
            params={"on_conflict": "idempotency_key"},
            headers={"Prefer": "resolution=ignore-duplicates,return=representation"},
            json={
                "source": source,
                "idempotency_key": idempotency_key,
                "payload": payload,
                "state": "received",
                "created_at": now.isoformat(),
            },
        )
        if response.is_success:
            rows = response.json() if response.content else []
            if rows:
                return str(rows[0]["id"]), False
        elif response.status_code != 409:
            response.raise_for_status()
        existing = self._client.get(
            "webhook_events",
            params={"select": "id", "idempotency_key": f"eq.{idempotency_key}", "limit": 1},
        )
        row = self._first(existing, "webhook event")
        return str(row["id"]), True

    def mark_event(self, event_id: str, state: str, now: datetime, error: str | None = None) -> None:
        body: dict[str, Any] = {"state": state, "error": error}
        if state == "processed":
            body["processed_at"] = now.isoformat()
        response = self._client.patch("webhook_events", params={"id": f"eq.{event_id}"}, json=body, headers={"Prefer": "return=minimal"})
        response.raise_for_status()

    def find_lead_ids_by_identities(self, identities: Sequence[Identity]) -> set[str]:
        lead_ids: set[str] = set()
        for identity in identities:
            response = self._client.get(
                "lead_identities",
                params={"select": "lead_id", "type": f"eq.{identity.type}", "value": f"eq.{identity.value}", "limit": 1},
            )
            response.raise_for_status()
            rows = response.json() if response.content else []
            if rows:
                lead_ids.add(str(rows[0]["lead_id"]))
        return lead_ids

    def get_lead(self, lead_id: str) -> LeadRecord | None:
        try:
            UUID(lead_id)
        except ValueError:
            return None
        response = self._client.get("leads", params={"select": "*", "id": f"eq.{lead_id}", "limit": 1})
        response.raise_for_status()
        rows = response.json() if response.content else []
        return LeadRecord.model_validate(rows[0]) if rows else None

    def create_lead(
        self,
        normalized: NormalizedLead,
        now: datetime,
        *,
        status: LeadStatus = LeadStatus.NEW,
        extracted: dict[str, Any] | None = None,
    ) -> LeadRecord:
        lead = LeadRecord(
            id=str(uuid4()),
            source=normalized.source,
            name=normalized.name,
            email=normalized.email,
            phone=normalized.phone,
            ig_handle=normalized.ig_handle,
            extracted=extracted or {},
            status=status,
            created_at=now,
            updated_at=now,
        )
        response = self._client.post("leads", json=lead.model_dump(mode="json"), headers={"Prefer": "return=representation"})
        row = self._first(response, "lead")
        return LeadRecord.model_validate(row)

    def update_lead(self, lead: LeadRecord) -> None:
        body = lead.model_dump(mode="json")
        body.pop("id", None)
        body.pop("created_at", None)
        body.pop("updated_at", None)
        response = self._client.patch(
            "leads",
            params={"id": f"eq.{lead.id}"},
            json=body,
            headers={"Prefer": "return=representation"},
        )
        self._first(response, f"lead {lead.id}")

    def add_identity(self, lead_id: str, identity: Identity) -> None:
        existing = self._client.get(
            "lead_identities",
            params={"select": "lead_id", "type": f"eq.{identity.type}", "value": f"eq.{identity.value}", "limit": 1},
        )
        existing.raise_for_status()
        rows = existing.json() if existing.content else []
        if rows:
            existing_lead_id = str(rows[0]["lead_id"])
            if existing_lead_id != lead_id:
                raise IdentityConflictError(identity, {existing_lead_id, lead_id})
            return
        response = self._client.post(
            "lead_identities",
            json={"lead_id": lead_id, "type": identity.type, "value": identity.value},
            headers={"Prefer": "return=minimal"},
        )
        if response.status_code == 409:
            existing = self._client.get(
                "lead_identities",
                params={"select": "lead_id", "type": f"eq.{identity.type}", "value": f"eq.{identity.value}", "limit": 1},
            )
            existing.raise_for_status()
            rows = existing.json() if existing.content else []
            existing_lead_id = str(rows[0]["lead_id"]) if rows else lead_id
            if existing_lead_id != lead_id:
                raise IdentityConflictError(identity, {existing_lead_id, lead_id})
            return
        response.raise_for_status()

    def add_message(
        self,
        *,
        lead_id: str,
        direction: str,
        channel: str,
        body: str,
        send_key: str | None,
        status: str,
        now: datetime,
        provider_id: str | None = None,
        error: str | None = None,
    ) -> MessageRecord:
        response = self._client.post(
            "messages",
            json={
                "lead_id": lead_id,
                "direction": direction,
                "channel": channel,
                "body": body,
                "send_key": send_key,
                "status": status,
                "provider_id": provider_id,
                "error": error,
                "created_at": now.isoformat(),
            },
            headers={"Prefer": "return=representation"},
        )
        if response.status_code == 409:
            raise DuplicateSendKey(send_key or "")
        return _message_record(self._first(response, "message"))

    def has_send_key(self, send_key: str) -> bool:
        response = self._client.get("messages", params={"select": "id", "send_key": f"eq.{send_key}", "limit": 1})
        response.raise_for_status()
        return bool(response.json() if response.content else [])

    def get_message_by_send_key(self, send_key: str) -> MessageRecord | None:
        response = self._client.get("messages", params={"select": "*", "send_key": f"eq.{send_key}", "limit": 1})
        response.raise_for_status()
        rows = response.json() if response.content else []
        return _message_record(rows[0]) if rows else None

    def update_message(self, send_key: str, *, status: str, provider_id: str | None = None, error: str | None = None) -> MessageRecord:
        response = self._client.patch(
            "messages",
            params={"send_key": f"eq.{send_key}"},
            json={"status": status, "provider_id": provider_id, "error": error},
            headers={"Prefer": "return=representation"},
        )
        return _message_record(self._first(response, f"message {send_key}"))

    def add_activity(
        self, lead_id: str, activity_type: str, *, now: datetime, actor: str = "system", detail: dict[str, Any] | None = None
    ) -> None:
        response = self._client.post(
            "activities",
            json={"lead_id": lead_id, "type": activity_type, "actor": actor, "detail": detail or {}, "created_at": now.isoformat()},
            headers={"Prefer": "return=minimal"},
        )
        response.raise_for_status()

    def add_audit(self, entry: AuditEntry) -> None:
        response = self._client.post(
            "audit_log",
            json={
                "lead_id": entry.lead_id,
                "event_id": int(entry.event_id) if entry.event_id is not None else None,
                "input_masked": entry.input_masked,
                "model_output": entry.model_output,
                "decision": entry.decision,
                "action": entry.action,
                "model": entry.model,
                "prompt_version": entry.prompt_version,
                "latency_ms": entry.latency_ms,
                "input_tokens": entry.input_tokens,
                "output_tokens": entry.output_tokens,
                "created_at": entry.created_at.isoformat(),
            },
            headers={"Prefer": "return=minimal"},
        )
        response.raise_for_status()

    def add_error(self, *, stage: str, payload: dict[str, Any], error: str, now: datetime) -> None:
        response = self._client.post(
            "error_queue",
            json={
                "stage": stage,
                "payload": payload,
                "attempts": 1,
                "last_error": error,
                "next_retry_at": now.isoformat(),
                "state": "pending",
                "created_at": now.isoformat(),
            },
            headers={"Prefer": "return=minimal"},
        )
        response.raise_for_status()

    def list_messages(self, lead_id: str) -> list[MessageRecord]:
        response = self._client.get(
            "messages", params={"select": "*", "lead_id": f"eq.{lead_id}", "order": "created_at.asc,id.asc"}
        )
        response.raise_for_status()
        return [_message_record(row) for row in (response.json() if response.content else [])]

    def list_all_messages(self) -> list[MessageRecord]:
        # ponytail: PostgREST row cap; switch to SQL aggregates/ranges if message volume outgrows the dashboard.
        response = self._client.get("messages", params={"select": "*", "order": "created_at.asc,id.asc"})
        response.raise_for_status()
        return [_message_record(row) for row in (response.json() if response.content else [])]

    def list_activities(self, lead_id: str) -> list[ActivityRecord]:
        response = self._client.get(
            "activities", params={"select": "*", "lead_id": f"eq.{lead_id}", "order": "created_at.asc,id.asc"}
        )
        response.raise_for_status()
        return [_activity_record(row) for row in (response.json() if response.content else [])]

    def list_all_activities(self) -> list[ActivityRecord]:
        response = self._client.get("activities", params={"select": "*", "order": "created_at.asc,id.asc"})
        response.raise_for_status()
        return [_activity_record(row) for row in (response.json() if response.content else [])]

    def list_events(self) -> list[EventRecord]:
        response = self._client.get("webhook_events", params={"select": "*", "order": "created_at.asc,id.asc"})
        response.raise_for_status()
        return [_event_record(row) for row in (response.json() if response.content else [])]

    def list_audit(self, lead_id: str | None = None) -> list[AuditEntry]:
        params: dict[str, Any] = {"select": "*", "order": "created_at.asc,id.asc"}
        if lead_id is not None:
            params["lead_id"] = f"eq.{lead_id}"
        response = self._client.get("audit_log", params=params)
        response.raise_for_status()
        return [_audit_entry(row) for row in (response.json() if response.content else [])]

    def list_errors(self) -> list[ErrorRecord]:
        response = self._client.get("error_queue", params={"select": "*", "order": "created_at.asc,id.asc"})
        response.raise_for_status()
        return [_error_record(row) for row in (response.json() if response.content else [])]

    def list_leads(self) -> list[LeadRecord]:
        # ponytail: PostgREST default row cap (1000); add range pagination if lead volume grows.
        response = self._client.get("leads", params={"select": "*", "order": "updated_at.desc"})
        response.raise_for_status()
        return [LeadRecord.model_validate(row) for row in (response.json() if response.content else [])]

    def dashboard_snapshot(self, kind: str, start: datetime, end: datetime) -> dict[str, Any] | None:
        response = self._client.post(
            "rpc/dashboard_snapshot",
            json={"p_kind": kind, "p_from": start.isoformat(), "p_to": end.isoformat()},
        )
        response.raise_for_status()
        payload = response.json() if response.content else {}
        if not isinstance(payload, dict):
            raise ValueError("dashboard_snapshot returned an unexpected payload")
        if kind == "automation":
            payload["recent_audit"] = [_audit_entry(row) for row in payload.get("recent_audit", [])]
            payload["error_queue"] = [_error_record(row) for row in payload.get("error_queue", [])]
            return payload
        if kind != "metrics":
            return payload
        return {
            "leads": [LeadRecord.model_validate(row) for row in payload.get("leads", [])],
            "messages": [_message_record(row) for row in payload.get("messages", [])],
            "activities": [_activity_record(row) for row in payload.get("activities", [])],
            "audit": [_audit_entry(row) for row in payload.get("audit", [])],
            "review_leads": [LeadRecord.model_validate(row) for row in payload.get("review_leads", [])],
            "review_activities": [_activity_record(row) for row in payload.get("review_activities", [])],
            "review_messages": payload.get("review_messages", []),
        }
