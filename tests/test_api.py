from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

import httpx

from api.index import app
from api.pipeline import LeadPipeline
from api.repository import InMemoryRepository
from api.runtime import get_pipeline
from api.schemas import (
    BudgetLevel,
    DecisionMaker,
    EvidenceField,
    EvidenceItem,
    Extraction,
    ServiceFit,
    Timeline,
)

FIXED_NOW = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)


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


def _hot_body() -> dict[str, Any]:
    return {
        "source": "website",
        "source_event_id": "api-evt-1",
        "name": "Asha",
        "email": "lead+tag@gmail.com",
        "message": (
            "We need a website redesign. Budget is 5000 dollars. We want to launch within 2 weeks. "
            "I am the founder. Acme in Bengaluru."
        ),
    }


async def _post(path: str, json: dict[str, Any]) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.post(path, json=json)


def test_health_still_works() -> None:
    async def get() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.get("/health")

    response = asyncio.run(get())
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ingest_endpoint_returns_pipeline_decision() -> None:
    pipeline = LeadPipeline(
        repo=InMemoryRepository(),
        extractor=StaticExtractor(_hot_extraction()),
        booking_url=None,
        clock=lambda: FIXED_NOW,
    )
    app.dependency_overrides[get_pipeline] = lambda: pipeline
    try:
        response = asyncio.run(_post("/webhooks/leads", _hot_body()))
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 200
    data = response.json()
    assert data["route"] == "book"
    assert data["action"] == "start_booking"
    assert data["status"] == "Follow-up Sent"
    assert data["score"]["label"] == "Hot"
    assert data["score"]["points"] == 100
    assert data["lead_id"]


def test_ingest_endpoint_rejects_invalid_payload() -> None:
    pipeline = LeadPipeline(
        repo=InMemoryRepository(),
        extractor=StaticExtractor(_hot_extraction()),
        booking_url=None,
        clock=lambda: FIXED_NOW,
    )
    app.dependency_overrides[get_pipeline] = lambda: pipeline
    try:
        response = asyncio.run(_post("/webhooks/leads", {"source": "website", "message": ""}))
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 422


def test_ingest_endpoint_returns_503_when_gemini_key_missing(monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    get_pipeline.cache_clear()
    try:
        response = asyncio.run(_post("/webhooks/leads", _hot_body()))
    finally:
        get_pipeline.cache_clear()
    assert response.status_code == 503
    assert "GEMINI_API_KEY" in response.json()["detail"]
