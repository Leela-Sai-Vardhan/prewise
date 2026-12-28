from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from api.dashboard import DashboardService
from api.index import app
from api.pipeline import LeadPipeline
from api.repository import InMemoryRepository
from api.runtime import DemoClock, get_clock, get_dashboard_service, get_task_runner
from api.schemas import (
    BudgetLevel,
    DecisionMaker,
    EvidenceField,
    EvidenceItem,
    Extraction,
    IngestRequest,
    ServiceFit,
    Source,
    TickResult,
    Timeline,
)

FIXED_NOW = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
HOT_MESSAGE = (
    "We need a website redesign. Budget is 5000 dollars. We want to launch within 2 weeks. "
    "I am the founder. Acme in Bengaluru."
)


class StaticExtractor:
    model_name = "static-model"
    prompt_version = "v1"

    def extract(self, message: str, context: dict[str, Any] | None = None) -> Extraction:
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


async def _request(method: str, path: str, **kwargs: Any) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.request(method, path, **kwargs)


def _seed() -> tuple[InMemoryRepository, LeadPipeline, str]:
    repo = InMemoryRepository()
    pipeline = LeadPipeline(
        repo=repo,
        extractor=StaticExtractor(),
        booking_url=None,
        clock=lambda: FIXED_NOW,
    )
    decision = pipeline.process(
        IngestRequest(
            source=Source.WEBSITE,
            source_event_id="dash-seed-1",
            name="Asha",
            email="lead+tag@gmail.com",
            message=HOT_MESSAGE,
        )
    )
    assert decision.lead_id is not None
    return repo, pipeline, decision.lead_id


def test_admin_lead_detail_and_reply_endpoints(monkeypatch) -> None:
    repo, pipeline, lead_id = _seed()
    service = DashboardService(repo=repo, pipeline=pipeline)
    monkeypatch.setenv("ADMIN_TOKEN", "admin-dash")
    app.dependency_overrides[get_dashboard_service] = lambda: service
    try:
        unauthorized = asyncio.run(_request("GET", "/admin/leads"))
        assert unauthorized.status_code == 401

        headers = {"X-Admin-Token": "admin-dash"}
        listed = asyncio.run(_request("GET", "/admin/leads", headers=headers))
        assert listed.status_code == 200
        rows = listed.json()
        assert [row["id"] for row in rows] == [lead_id]
        assert rows[0]["status"] == "Follow-up Sent"

        detail = asyncio.run(_request("GET", f"/admin/leads/{lead_id}", headers=headers))
        assert detail.status_code == 200
        body = detail.json()
        assert body["lead"]["id"] == lead_id
        assert len(body["messages"]) == 2
        assert len(body["activities"]) >= 2
        assert len(body["audit"]) == 1
        assert body["audit"][0]["action"] == "start_booking"

        replied = asyncio.run(
            _request(
                "POST",
                f"/admin/leads/{lead_id}/reply",
                headers=headers,
                json={"message": HOT_MESSAGE, "source_event_id": "chat-reply-1"},
            )
        )
        assert replied.status_code == 200
        assert replied.json()["route"] == "book"
        assert replied.json()["duplicate_lead"] is True

        detail_after = asyncio.run(_request("GET", f"/admin/leads/{lead_id}", headers=headers))
        assert detail_after.status_code == 200
        after = detail_after.json()
        assert len(after["messages"]) == 4
        assert [message["direction"] for message in after["messages"]] == ["in", "out", "in", "out"]
        assert len(after["audit"]) == 2

        missing_detail = asyncio.run(_request("GET", "/admin/leads/missing", headers=headers))
        assert missing_detail.status_code == 404
        missing_reply = asyncio.run(
            _request("POST", "/admin/leads/missing/reply", headers=headers, json={"message": "Hello"})
        )
        assert missing_reply.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_admin_tick_uses_admin_token(monkeypatch) -> None:
    class FakeRunner:
        def tick(self) -> TickResult:
            return TickResult(replies_processed=2, duplicate_replies=1)

    monkeypatch.setenv("ADMIN_TOKEN", "admin-tick")
    app.dependency_overrides[get_task_runner] = lambda: FakeRunner()
    try:
        unauthorized = asyncio.run(_request("POST", "/admin/tick"))
        assert unauthorized.status_code == 401
        ok = asyncio.run(_request("POST", "/admin/tick", headers={"X-Admin-Token": "admin-tick"}))
    finally:
        app.dependency_overrides.clear()
    assert ok.status_code == 200
    assert ok.json()["replies_processed"] == 2
    assert ok.json()["duplicate_replies"] == 1


def test_cors_allows_only_configured_web_origin_with_admin_header() -> None:
    allowed = asyncio.run(
        _request(
            "OPTIONS",
            "/admin/leads",
            headers={
                "Origin": "http://localhost:5500",
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "x-admin-token",
            },
        )
    )
    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == "http://localhost:5500"
    assert "x-admin-token" in allowed.headers["access-control-allow-headers"].lower()
    blocked = asyncio.run(
        _request(
            "OPTIONS",
            "/admin/leads",
            headers={
                "Origin": "https://evil.example",
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "x-admin-token",
            },
        )
    )
    assert "access-control-allow-origin" not in blocked.headers


def test_fast_forward_clock_admin_endpoint(monkeypatch) -> None:
    clock = DemoClock()
    start = clock()
    monkeypatch.setenv("ADMIN_TOKEN", "admin-clock")
    app.dependency_overrides[get_clock] = lambda: clock
    try:
        unauthorized = asyncio.run(_request("POST", "/admin/clock/fast-forward", json={"hours": 24}))
        assert unauthorized.status_code == 401

        headers = {"X-Admin-Token": "admin-clock"}
        advanced = asyncio.run(
            _request("POST", "/admin/clock/fast-forward", headers=headers, json={"hours": 24})
        )
        assert advanced.status_code == 200
        data = advanced.json()
        assert data["offset_hours"] == 24
        now = datetime.fromisoformat(data["now"])
        assert now >= start + timedelta(hours=24)

        bad = asyncio.run(
            _request("POST", "/admin/clock/fast-forward", headers=headers, json={"hours": 0})
        )
        assert bad.status_code == 422
    finally:
        app.dependency_overrides.clear()
