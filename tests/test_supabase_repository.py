from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

import httpx

from api.normalize import normalize_lead
from api.pipeline import LeadPipeline
from api.repository import DuplicateSendKey, IdentityConflictError
from api.schemas import (
    BudgetLevel,
    DecisionMaker,
    EvidenceField,
    EvidenceItem,
    Extraction,
    Identity,
    IngestRequest,
    Route,
    ServiceFit,
    Source,
    Timeline,
)
from api.supabase_repository import SupabaseRepository

FIXED_NOW = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
HOT_MESSAGE = (
    "We need a website redesign. Budget is 5000 dollars. We want to launch within 2 weeks. "
    "I am the founder. Acme in Bengaluru."
)


class FakePostgrest:
    def __init__(self) -> None:
        self.tables: dict[str, list[dict[str, Any]]] = {
            name: []
            for name in (
                "leads",
                "lead_identities",
                "webhook_events",
                "messages",
                "activities",
                "audit_log",
                "error_queue",
            )
        }
        self.next_id = {name: 1 for name in ("lead_identities", "webhook_events", "messages", "activities", "audit_log", "error_queue")}
        self.requests: list[httpx.Request] = []

    @staticmethod
    def _conflicts(table: str, row: dict[str, Any], rows: list[dict[str, Any]]) -> bool:
        if table == "webhook_events":
            return any(existing["idempotency_key"] == row["idempotency_key"] for existing in rows)
        if table == "lead_identities":
            return any(existing["type"] == row["type"] and existing["value"] == row["value"] for existing in rows)
        if table == "messages" and row.get("send_key") is not None:
            return any(existing.get("send_key") == row["send_key"] for existing in rows)
        return False

    @staticmethod
    def _filter(table: str, rows: list[dict[str, Any]], params: dict[str, str]) -> list[dict[str, Any]]:
        filtered = list(rows)
        for key, value in params.items():
            if key in {"select", "order", "limit", "on_conflict"} or not value.startswith("eq."):
                continue
            target = value[3:]
            filtered = [row for row in filtered if str(row.get(key)) == target]
        order = params.get("order")
        if order:
            for part in reversed(order.split(",")):
                field, _, direction = part.partition(".")
                filtered.sort(key=lambda row: (row.get(field) is None, row.get(field)), reverse=direction == "desc")
        if "limit" in params:
            filtered = filtered[: int(params["limit"])]
        return filtered

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        table = request.url.path.split("/rest/v1/", 1)[1]
        rows = self.tables[table]
        params = dict(request.url.params)
        prefer = request.headers.get("prefer", "").lower()
        body = json.loads(request.content) if request.content else None

        if request.method == "POST":
            row = dict(body)
            if self._conflicts(table, row, rows):
                if "resolution=ignore-duplicates" in prefer:
                    return httpx.Response(201, json=[], request=request)
                return httpx.Response(409, json={"message": "duplicate key value violates unique constraint"}, request=request)
            if table in self.next_id:
                row["id"] = self.next_id[table]
                self.next_id[table] += 1
            rows.append(row)
            if "return=representation" in prefer:
                return httpx.Response(201, json=[row], request=request)
            return httpx.Response(201, request=request)

        if request.method == "GET":
            selected = self._filter(table, rows, params)
            select = params.get("select", "*")
            if select != "*":
                fields = [field.strip() for field in select.split(",")]
                selected = [{field: row.get(field) for field in fields} for row in selected]
            return httpx.Response(200, json=selected, request=request)

        if request.method == "PATCH":
            selected = self._filter(table, rows, params)
            for row in selected:
                row.update(body)
                if table == "leads":
                    row["updated_at"] = "2026-12-28T12:30:00+00:00"
            if "return=representation" in prefer:
                return httpx.Response(200, json=selected, request=request)
            return httpx.Response(204, request=request)

        return httpx.Response(405, request=request)


class StaticExtractor:
    model_name = "static-model"
    prompt_version = "v1"

    def __init__(self, extraction: Extraction) -> None:
        self.extraction = extraction

    def extract(self, message: str, context: dict[str, Any] | None = None) -> Extraction:
        return self.extraction


def _hot_extraction() -> Extraction:
    return Extraction(
        service_fit=ServiceFit.IN_SCOPE,
        need_summary="website redesign",
        budget=BudgetLevel.ADEQUATE,
        timeline=Timeline.WITHIN_1_MONTH,
        decision_maker=DecisionMaker.YES,
        company="Acme",
        location="Bengaluru",
        evidence=[
            EvidenceItem(field=EvidenceField.SERVICE_FIT, quote="website redesign"),
            EvidenceItem(field=EvidenceField.BUDGET, quote="Budget is 5000 dollars"),
            EvidenceItem(field=EvidenceField.TIMELINE, quote="within 2 weeks"),
            EvidenceItem(field=EvidenceField.DECISION_MAKER, quote="I am the founder"),
            EvidenceItem(field=EvidenceField.COMPANY_LOCATION, quote="Acme in Bengaluru"),
        ],
    )


def _repo(fake: FakePostgrest) -> SupabaseRepository:
    return SupabaseRepository(
        url="https://demo.supabase.co",
        service_role_key="service-role-test",
        transport=httpx.MockTransport(fake.handler),
    )


def test_supabase_repository_round_trip_workflow() -> None:
    fake = FakePostgrest()
    repo = _repo(fake)
    pipeline = LeadPipeline(
        repo=repo,
        extractor=StaticExtractor(_hot_extraction()),
        booking_url=None,
        clock=lambda: FIXED_NOW,
    )
    payload = IngestRequest(
        source=Source.WEBSITE,
        source_event_id="sb-evt-1",
        name="Asha",
        email="lead+tag@gmail.com",
        message=HOT_MESSAGE,
    )

    first = pipeline.process(payload)
    assert first.route == Route.BOOK
    assert first.action == "start_booking"
    assert first.lead_id is not None
    assert len(fake.tables["leads"]) == 1
    assert fake.tables["webhook_events"][0]["state"] == "processed"
    assert [message["status"] for message in fake.tables["messages"]] == ["received", "simulated"]
    assert fake.requests[0].headers["apikey"] == "service-role-test"

    lead = repo.get_lead(first.lead_id)
    assert lead is not None
    assert lead.email == "lead+tag@gmail.com"
    assert lead.status.value == "Follow-up Sent"

    messages = repo.list_messages(first.lead_id)
    assert len(messages) == 2
    outbound = messages[-1]
    assert outbound.id.isdigit()
    assert repo.has_send_key(outbound.send_key or "") is True
    assert repo.get_message_by_send_key(outbound.send_key or "") is not None
    updated_message = repo.update_message(outbound.send_key or "", status="sent", provider_id="smtp-1")
    assert updated_message.status == "sent"
    assert updated_message.provider_id == "smtp-1"

    activities = repo.list_activities(first.lead_id)
    assert activities and isinstance(activities[0].created_at, datetime)
    audit = repo.list_audit(first.lead_id)
    assert len(audit) == 1
    assert audit[0].event_id == str(fake.tables["webhook_events"][0]["id"])
    assert isinstance(audit[0].created_at, datetime)

    assert len(repo.list_all_messages()) == 2
    assert [activity.type for activity in repo.list_all_activities()] == [a.type for a in activities]
    events = repo.list_events()
    assert len(events) == 1
    assert events[0].state == "processed"
    assert events[0].source == "website"
    assert isinstance(events[0].created_at, datetime)
    assert isinstance(events[0].processed_at, datetime)

    duplicate_event = pipeline.process(payload)
    assert duplicate_event.duplicate_event is True
    assert len(fake.tables["webhook_events"]) == 1
    assert len(fake.tables["leads"]) == 1

    duplicate_lead = pipeline.process(payload.model_copy(update={"source_event_id": "sb-evt-2"}))
    assert duplicate_lead.duplicate_lead is True
    assert duplicate_lead.lead_id == first.lead_id
    assert len(fake.tables["leads"]) == 1
    assert len(fake.tables["lead_identities"]) == 1


def test_supabase_identity_conflict_message_duplicate_and_errors() -> None:
    fake = FakePostgrest()
    repo = _repo(fake)
    first = repo.create_lead(normalize_lead(IngestRequest(source=Source.WEBSITE, source_event_id="e1", email="a@example.com", message="hi")), FIXED_NOW)
    second = repo.create_lead(normalize_lead(IngestRequest(source=Source.WEBSITE, source_event_id="e2", email="b@example.com", message="hi")), FIXED_NOW)
    repo.add_identity(first.id, Identity(type="email", value="a@example.com"))
    repo.add_identity(first.id, Identity(type="email", value="a@example.com"))
    try:
        repo.add_identity(second.id, Identity(type="email", value="a@example.com"))
    except IdentityConflictError as exc:
        assert exc.lead_ids == {first.id, second.id}
    else:
        raise AssertionError("expected IdentityConflictError")

    first.status = first.status.CLOSED
    repo.update_lead(first)
    reloaded = repo.get_lead(first.id)
    assert reloaded is not None and reloaded.status.value == "Closed"
    assert repo.get_lead("not-a-uuid") is None

    sent = repo.add_message(
        lead_id=first.id, direction="out", channel="email", body="hello", send_key="msg-1", status="queued", now=FIXED_NOW
    )
    assert sent.id.isdigit()
    try:
        repo.add_message(
            lead_id=first.id, direction="out", channel="email", body="again", send_key="msg-1", status="queued", now=FIXED_NOW
        )
    except DuplicateSendKey:
        pass
    else:
        raise AssertionError("expected DuplicateSendKey")
    try:
        repo.update_message("missing-key", status="sent")
    except KeyError:
        pass
    else:
        raise AssertionError("expected KeyError")

    repo.add_error(stage="extraction", payload={"lead_id": first.id}, error="timeout", now=FIXED_NOW)
    errors = repo.list_errors()
    assert len(errors) == 1
    assert errors[0].attempts == 1
    assert errors[0].state == "pending"
    assert isinstance(errors[0].next_retry_at, datetime)

    leads = repo.list_leads()
    assert {lead.id for lead in leads} == {first.id, second.id}
    assert all(isinstance(lead, type(first)) for lead in leads)


def test_dashboard_snapshot_rpc_posts_range_and_parses_rows() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        payload = json.loads(request.content)
        if payload["p_kind"] == "automation":
            return httpx.Response(
                200,
                json={
                    "event_stats": {"total": 3, "processed": 2, "failed": 1},
                    "recent_audit": [
                        {
                            "lead_id": "lead-1",
                            "event_id": 7,
                            "input_masked": "hello",
                            "created_at": "2026-12-28T11:00:00+00:00",
                        }
                    ],
                    "error_queue": [
                        {
                            "stage": "extraction",
                            "payload": {},
                            "attempts": 1,
                            "last_error": "timeout",
                            "next_retry_at": "2026-12-28T12:05:00+00:00",
                            "state": "pending",
                            "created_at": "2026-12-28T12:00:00+00:00",
                        }
                    ],
                },
                request=request,
            )
        return httpx.Response(
            200,
            json={
                "leads": [],
                "messages": [],
                "activities": [],
                "audit": [],
                "review_leads": [],
                "review_activities": [],
                "review_messages": [],
            },
            request=request,
        )

    repo = SupabaseRepository(
        url="https://demo.supabase.co",
        service_role_key="service-role-test",
        transport=httpx.MockTransport(handler),
    )
    start = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)
    snapshot = repo.dashboard_snapshot("automation", start, FIXED_NOW)
    assert snapshot is not None
    assert snapshot["event_stats"]["total"] == 3
    assert snapshot["recent_audit"][0].event_id == "7"
    assert snapshot["error_queue"][0].stage == "extraction"
    assert requests[0].url.path.endswith("/rest/v1/rpc/dashboard_snapshot")
    assert json.loads(requests[0].content) == {
        "p_kind": "automation",
        "p_from": start.isoformat(),
        "p_to": FIXED_NOW.isoformat(),
    }

    metrics = repo.dashboard_snapshot("metrics", start, FIXED_NOW)
    assert metrics == {
        "leads": [],
        "messages": [],
        "activities": [],
        "audit": [],
        "review_leads": [],
        "review_activities": [],
        "review_messages": [],
    }
