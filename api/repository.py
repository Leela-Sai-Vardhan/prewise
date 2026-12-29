from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol, Sequence
from uuid import uuid4

from api.schemas import Identity, LeadRecord, LeadStatus, NormalizedLead


class IdentityConflictError(ValueError):
    def __init__(self, identity: Identity, lead_ids: set[str]) -> None:
        self.identity = identity
        self.lead_ids = lead_ids
        super().__init__(f"identity {identity.type}:{identity.value} already belongs to another lead")


class DuplicateSendKey(ValueError):
    pass


@dataclass
class EventRecord:
    id: str
    source: str
    idempotency_key: str
    payload: dict[str, Any]
    state: str
    created_at: datetime
    error: str | None = None
    processed_at: datetime | None = None


@dataclass
class MessageRecord:
    id: str
    lead_id: str
    direction: str
    channel: str
    body: str
    send_key: str | None
    status: str
    created_at: datetime
    provider_id: str | None = None
    error: str | None = None


@dataclass
class ActivityRecord:
    lead_id: str
    type: str
    actor: str
    detail: dict[str, Any]
    created_at: datetime


@dataclass
class AuditEntry:
    lead_id: str | None
    event_id: str | None
    input_masked: str
    model_output: dict[str, Any] | None
    decision: dict[str, Any] | None
    action: str | None
    model: str | None
    prompt_version: str | None
    latency_ms: int | None
    created_at: datetime
    input_tokens: int | None = None
    output_tokens: int | None = None


@dataclass
class ErrorRecord:
    stage: str
    payload: dict[str, Any]
    attempts: int
    last_error: str
    next_retry_at: datetime
    state: str
    created_at: datetime


class Repository(Protocol):
    def claim_event(
        self, *, idempotency_key: str, source: str, payload: dict[str, Any], now: datetime
    ) -> tuple[str, bool]: ...

    def mark_event(self, event_id: str, state: str, now: datetime, error: str | None = None) -> None: ...

    def find_lead_ids_by_identities(self, identities: Sequence[Identity]) -> set[str]: ...

    def get_lead(self, lead_id: str) -> LeadRecord | None: ...

    def create_lead(
        self,
        normalized: NormalizedLead,
        now: datetime,
        *,
        status: LeadStatus = LeadStatus.NEW,
        extracted: dict[str, Any] | None = None,
    ) -> LeadRecord: ...

    def update_lead(self, lead: LeadRecord) -> None: ...

    def add_identity(self, lead_id: str, identity: Identity) -> None: ...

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
    ) -> MessageRecord: ...

    def has_send_key(self, send_key: str) -> bool: ...

    def get_message_by_send_key(self, send_key: str) -> MessageRecord | None: ...

    def update_message(
        self,
        send_key: str,
        *,
        status: str,
        provider_id: str | None = None,
        error: str | None = None,
    ) -> MessageRecord: ...

    def add_activity(
        self, lead_id: str, activity_type: str, *, now: datetime, actor: str = "system", detail: dict[str, Any] | None = None
    ) -> None: ...

    def add_audit(self, entry: AuditEntry) -> None: ...

    def add_error(self, *, stage: str, payload: dict[str, Any], error: str, now: datetime) -> None: ...

    def list_messages(self, lead_id: str) -> list[MessageRecord]: ...

    def list_all_messages(self) -> list[MessageRecord]: ...

    def list_activities(self, lead_id: str) -> list[ActivityRecord]: ...

    def list_all_activities(self) -> list[ActivityRecord]: ...

    def list_events(self) -> list[EventRecord]: ...

    def list_audit(self, lead_id: str | None = None) -> list[AuditEntry]: ...

    def list_errors(self) -> list[ErrorRecord]: ...

    def list_leads(self) -> list[LeadRecord]: ...

    def dashboard_snapshot(self, kind: str, start: datetime, end: datetime) -> dict[str, Any] | None: ...


# ponytail: in-memory repository for local/tests; add SupabaseRepository when credentials exist
class InMemoryRepository:
    def __init__(self) -> None:
        self.events: dict[str, EventRecord] = {}
        self.event_ids_by_key: dict[str, str] = {}
        self.leads: dict[str, LeadRecord] = {}
        self.identities: dict[tuple[str, str], str] = {}
        self.messages: list[MessageRecord] = []
        self.activities: list[ActivityRecord] = []
        self.audit: list[AuditEntry] = []
        self.errors: list[ErrorRecord] = []

    def claim_event(
        self, *, idempotency_key: str, source: str, payload: dict[str, Any], now: datetime
    ) -> tuple[str, bool]:
        existing_id = self.event_ids_by_key.get(idempotency_key)
        if existing_id:
            return existing_id, True
        event_id = str(uuid4())
        self.events[event_id] = EventRecord(
            id=event_id,
            source=source,
            idempotency_key=idempotency_key,
            payload=payload,
            state="received",
            created_at=now,
        )
        self.event_ids_by_key[idempotency_key] = event_id
        return event_id, False

    def mark_event(self, event_id: str, state: str, now: datetime, error: str | None = None) -> None:
        event = self.events[event_id]
        event.state = state
        event.error = error
        event.processed_at = now if state == "processed" else event.processed_at

    def find_lead_ids_by_identities(self, identities: Sequence[Identity]) -> set[str]:
        return {
            self.identities[(identity.type, identity.value)]
            for identity in identities
            if (identity.type, identity.value) in self.identities
        }

    def get_lead(self, lead_id: str) -> LeadRecord | None:
        lead = self.leads.get(lead_id)
        return lead.model_copy(deep=True) if lead else None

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
        self.leads[lead.id] = lead
        return lead.model_copy(deep=True)

    def update_lead(self, lead: LeadRecord) -> None:
        if lead.id not in self.leads:
            raise KeyError(f"unknown lead {lead.id}")
        self.leads[lead.id] = lead.model_copy(deep=True)

    def add_identity(self, lead_id: str, identity: Identity) -> None:
        key = (identity.type, identity.value)
        existing_lead_id = self.identities.get(key)
        if existing_lead_id and existing_lead_id != lead_id:
            raise IdentityConflictError(identity, {existing_lead_id, lead_id})
        self.identities[key] = lead_id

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
        if send_key and any(message.send_key == send_key for message in self.messages):
            raise DuplicateSendKey(send_key)
        record = MessageRecord(
            id=str(uuid4()),
            lead_id=lead_id,
            direction=direction,
            channel=channel,
            body=body,
            send_key=send_key,
            status=status,
            created_at=now,
            provider_id=provider_id,
            error=error,
        )
        self.messages.append(record)
        return record

    def has_send_key(self, send_key: str) -> bool:
        return any(message.send_key == send_key for message in self.messages)

    def get_message_by_send_key(self, send_key: str) -> MessageRecord | None:
        return next((message for message in self.messages if message.send_key == send_key), None)

    def update_message(
        self,
        send_key: str,
        *,
        status: str,
        provider_id: str | None = None,
        error: str | None = None,
    ) -> MessageRecord:
        message = self.get_message_by_send_key(send_key)
        if message is None:
            raise KeyError(f"unknown send_key {send_key}")
        message.status = status
        message.provider_id = provider_id
        message.error = error
        return message

    def add_activity(
        self, lead_id: str, activity_type: str, *, now: datetime, actor: str = "system", detail: dict[str, Any] | None = None
    ) -> None:
        self.activities.append(
            ActivityRecord(
                lead_id=lead_id,
                type=activity_type,
                actor=actor,
                detail=detail or {},
                created_at=now,
            )
        )

    def add_audit(self, entry: AuditEntry) -> None:
        self.audit.append(entry)

    def add_error(self, *, stage: str, payload: dict[str, Any], error: str, now: datetime) -> None:
        self.errors.append(
            ErrorRecord(
                stage=stage,
                payload=payload,
                attempts=1,
                last_error=error,
                next_retry_at=now,
                state="pending",
                created_at=now,
            )
        )

    def list_messages(self, lead_id: str) -> list[MessageRecord]:
        return [message for message in self.messages if message.lead_id == lead_id]

    def list_all_messages(self) -> list[MessageRecord]:
        return list(self.messages)

    def list_activities(self, lead_id: str) -> list[ActivityRecord]:
        return [activity for activity in self.activities if activity.lead_id == lead_id]

    def list_all_activities(self) -> list[ActivityRecord]:
        return list(self.activities)

    def list_events(self) -> list[EventRecord]:
        return list(self.events.values())

    def list_audit(self, lead_id: str | None = None) -> list[AuditEntry]:
        if lead_id is None:
            return list(self.audit)
        return [entry for entry in self.audit if entry.lead_id == lead_id]

    def list_errors(self) -> list[ErrorRecord]:
        return list(self.errors)

    def list_leads(self) -> list[LeadRecord]:
        return [lead.model_copy(deep=True) for lead in self.leads.values()]

    def dashboard_snapshot(self, kind: str, start: datetime, end: datetime) -> dict[str, Any] | None:
        return None
