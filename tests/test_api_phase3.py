from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
from datetime import datetime, timezone
from typing import Any

import httpx

from api.index import app
from api.pipeline import LeadPipeline
from api.repository import InMemoryRepository
from api.review import ReviewService
from api.runtime import get_pipeline, get_review_service, get_task_runner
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


def _seed_pipeline(message: str = HOT_MESSAGE) -> tuple[InMemoryRepository, LeadPipeline, str]:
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
            source_event_id="seed-evt-1",
            name="Asha",
            email="lead+tag@gmail.com",
            message=message,
        )
    )
    assert decision.lead_id is not None
    return repo, pipeline, decision.lead_id


def test_tasks_tick_requires_configured_cron_secret(monkeypatch) -> None:
    class FakeRunner:
        def tick(self) -> TickResult:
            return TickResult(replies_processed=1, clarification_timeouts=1, handovers=1)

    monkeypatch.delenv("CRON_SECRET", raising=False)
    app.dependency_overrides[get_task_runner] = lambda: FakeRunner()
    try:
        missing_config = asyncio.run(_request("POST", "/tasks/tick"))
        assert missing_config.status_code == 503
        assert "CRON_SECRET" in missing_config.json()["detail"]

        monkeypatch.setenv("CRON_SECRET", "cron-test")
        unauthorized = asyncio.run(_request("POST", "/tasks/tick"))
        assert unauthorized.status_code == 401
        wrong = asyncio.run(_request("POST", "/tasks/tick", headers={"X-Cron-Secret": "nope"}))
        assert wrong.status_code == 401
        ok = asyncio.run(_request("POST", "/tasks/tick", headers={"X-Cron-Secret": "cron-test"}))
    finally:
        app.dependency_overrides.clear()
    assert ok.status_code == 200
    assert ok.json() == {
        "replies_parsed": 0,
        "replies_processed": 1,
        "duplicate_replies": 0,
        "reply_errors": 0,
        "clarification_timeouts": 1,
        "handovers": 1,
        "closed": 0,
    }


def test_calcom_webhook_verifies_signature_and_hands_over_lead(monkeypatch) -> None:
    repo, pipeline, lead_id = _seed_pipeline()
    payload = {
        "triggerEvent": "BOOKING_CREATED",
        "payload": {
            "uid": "api-booking-1",
            "type": "30min",
            "startTime": FIXED_NOW.isoformat(),
            "attendees": [{"email": "lead+tag@gmail.com", "name": "Asha"}],
        },
    }
    raw = json.dumps(payload).encode("utf-8")
    monkeypatch.setenv("CALCOM_WEBHOOK_SECRET", "cal-api-secret")
    signature = hmac.new(b"cal-api-secret", raw, hashlib.sha256).hexdigest()
    app.dependency_overrides[get_pipeline] = lambda: pipeline
    try:
        unsigned = asyncio.run(_request("POST", "/webhooks/calcom", content=raw))
        assert unsigned.status_code == 401

        bad = asyncio.run(
            _request("POST", "/webhooks/calcom", content=raw, headers={"x-cal-signature-256": "bad"})
        )
        assert bad.status_code == 401

        ok = asyncio.run(
            _request("POST", "/webhooks/calcom", content=raw, headers={"x-cal-signature-256": signature})
        )
        assert ok.status_code == 200
        assert ok.json()["status"] == "processed"
        assert ok.json()["lead_id"] == lead_id
        lead = repo.get_lead(lead_id)
        assert lead is not None and lead.status.value == "Handed Over"

        duplicate = asyncio.run(
            _request("POST", "/webhooks/calcom", content=raw, headers={"x-cal-signature-256": signature})
        )
        assert duplicate.status_code == 200
        assert duplicate.json()["status"] == "ignored_duplicate"

        invalid_raw = b"{not json"
        invalid_sig = hmac.new(b"cal-api-secret", invalid_raw, hashlib.sha256).hexdigest()
        invalid = asyncio.run(
            _request(
                "POST",
                "/webhooks/calcom",
                content=invalid_raw,
                headers={"x-cal-signature-256": invalid_sig},
            )
        )
        assert invalid.status_code == 422

        monkeypatch.delenv("CALCOM_WEBHOOK_SECRET", raising=False)
        unconfigured = asyncio.run(
            _request("POST", "/webhooks/calcom", content=raw, headers={"x-cal-signature-256": signature})
        )
        assert unconfigured.status_code == 503
    finally:
        app.dependency_overrides.clear()


def test_admin_review_routes_require_token_and_enforce_review_state(monkeypatch) -> None:
    repo, _pipeline_obj, lead_id = _seed_pipeline(message="I want a refund. " + HOT_MESSAGE)
    service = ReviewService(repo=repo, clock=lambda: FIXED_NOW)
    monkeypatch.setenv("ADMIN_TOKEN", "admin-test")
    app.dependency_overrides[get_review_service] = lambda: service
    try:
        no_token = asyncio.run(_request("GET", "/admin/review"))
        assert no_token.status_code == 401
        wrong_token = asyncio.run(_request("GET", "/admin/review", headers={"X-Admin-Token": "wrong"}))
        assert wrong_token.status_code == 401

        listed = asyncio.run(_request("GET", "/admin/review", headers={"X-Admin-Token": "admin-test"}))
        assert listed.status_code == 200
        assert [row["id"] for row in listed.json()] == [lead_id]

        claimed = asyncio.run(
            _request(
                "POST",
                f"/admin/leads/{lead_id}/claim",
                headers={"X-Admin-Token": "admin-test"},
                json={"reviewer": "alice"},
            )
        )
        assert claimed.status_code == 200
        assert claimed.json()["owner"] == "alice"

        conflict = asyncio.run(
            _request(
                "POST",
                f"/admin/leads/{lead_id}/claim",
                headers={"X-Admin-Token": "admin-test"},
                json={"reviewer": "bob"},
            )
        )
        assert conflict.status_code == 409

        missing = asyncio.run(
            _request(
                "POST",
                "/admin/leads/missing/claim",
                headers={"X-Admin-Token": "admin-test"},
                json={"reviewer": "alice"},
            )
        )
        assert missing.status_code == 404

        resolved = asyncio.run(
            _request(
                "POST",
                f"/admin/leads/{lead_id}/outcome",
                headers={"X-Admin-Token": "admin-test"},
                json={"reviewer": "alice", "outcome": "accepted"},
            )
        )
        assert resolved.status_code == 200
        assert resolved.json()["status"] == "Closed"

        after_close = asyncio.run(
            _request(
                "POST",
                f"/admin/leads/{lead_id}/outcome",
                headers={"X-Admin-Token": "admin-test"},
                json={"reviewer": "alice", "outcome": "rejected"},
            )
        )
        assert after_close.status_code == 409

        monkeypatch.delenv("ADMIN_TOKEN", raising=False)
        unconfigured = asyncio.run(
            _request("GET", "/admin/review", headers={"X-Admin-Token": "admin-test"})
        )
        assert unconfigured.status_code == 503
    finally:
        app.dependency_overrides.clear()
