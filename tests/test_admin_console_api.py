from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import pytest

from api.analytics import REPLY_ERROR_STAGES, ROUTING_ACTIONS, AnalyticsService, resolve_range
from api.dashboard import DashboardService
from api.index import app
from api.pipeline import LeadPipeline
from api.repository import InMemoryRepository
from api.review import RequalifyFailed, ReviewService
from api.runtime import get_analytics_service, get_dashboard_service, get_review_service
from api.schemas import (
    BudgetLevel,
    DecisionMaker,
    EvidenceField,
    EvidenceItem,
    Extraction,
    HumanOutcome,
    IngestRequest,
    SensitiveFlag,
    ServiceFit,
    Source,
    Timeline,
)

T0 = datetime(2026, 12, 20, 9, 0, tzinfo=timezone.utc)
HOT_MESSAGE = (
    "We need a website redesign. Budget is 5000 dollars. We want to launch within 2 weeks. "
    "I am the founder. Acme in Bengaluru."
)
MEDIUM_MESSAGE = (
    "We need a website redesign. Budget is around 2000 dollars maybe. "
    "We want to launch later this year. I handle marketing decisions."
)
ADMIN = {"X-Admin-Token": "console-test"}


class MutableClock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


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


def _warm_extraction() -> Extraction:
    return Extraction(
        service_fit=ServiceFit.IN_SCOPE,
        need_summary="website redesign",
        budget=BudgetLevel.VAGUE,
        timeline=Timeline.LATER,
        decision_maker=DecisionMaker.INFLUENCE,
        evidence=[
            EvidenceItem(field=EvidenceField.SERVICE_FIT, quote="website redesign"),
            EvidenceItem(field=EvidenceField.BUDGET, quote="Budget is around 2000 dollars maybe"),
            EvidenceItem(field=EvidenceField.TIMELINE, quote="later this year"),
            EvidenceItem(field=EvidenceField.DECISION_MAKER, quote="I handle marketing decisions"),
        ],
    )


def _low_confidence_extraction() -> Extraction:
    return Extraction(
        service_fit=ServiceFit.IN_SCOPE,
        need_summary="website help",
        evidence=[EvidenceItem(field=EvidenceField.SERVICE_FIT, quote="website redesign")],
    )


def _sensitive_extraction() -> Extraction:
    extraction = _hot_extraction()
    return extraction.model_copy(
        update={
            "sensitive_flags": [SensitiveFlag.WANTS_HUMAN],
            "evidence": [
                *extraction.evidence,
                EvidenceItem(field=EvidenceField.SENSITIVE, quote="talk to a real person"),
            ],
        }
    )


class StaticExtractor:
    model_name = "static-model"
    prompt_version = "v1"

    def __init__(self, extraction: Extraction | None = None, error: Exception | None = None) -> None:
        self.extraction = extraction
        self.error = error

    def extract(self, message: str, context: dict[str, Any] | None = None) -> Extraction:
        if self.error is not None:
            raise self.error
        assert self.extraction is not None
        return self.extraction


class UsageExtractor(StaticExtractor):
    model_name = "usage-model"
    prompt_version = "v2"

    def __init__(self, extraction: Extraction | None = None, error: Exception | None = None) -> None:
        super().__init__(extraction=extraction, error=error)
        self.api_calls = 0
        self.total_input_tokens = 0
        self.total_output_tokens = 0

    def extract(self, message: str, context: dict[str, Any] | None = None) -> Extraction:
        self.api_calls += 1
        self.total_input_tokens += 100
        self.total_output_tokens += 20
        return super().extract(message, context)


async def _request(method: str, path: str, **kwargs: Any) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.request(method, path, **kwargs)


def _pipeline(repo: InMemoryRepository, extractor: StaticExtractor, clock: MutableClock) -> LeadPipeline:
    return LeadPipeline(repo=repo, extractor=extractor, booking_url=None, clock=clock)


def _ingest(
    pipeline: LeadPipeline,
    *,
    source_event_id: str,
    message: str,
    email: str | None = None,
    phone: str | None = None,
    source: Source = Source.WEBSITE,
    name: str = "Lead",
) -> str:
    decision = pipeline.process(
        IngestRequest(
            source=source,
            source_event_id=source_event_id,
            name=name,
            email=email,
            phone=phone,
            message=message,
        )
    )
    assert decision.lead_id is not None
    return decision.lead_id


def test_query_leads_filters_paginates_and_sets_total_header(monkeypatch) -> None:
    repo = InMemoryRepository()
    clock = MutableClock(T0)
    hot_pipeline = _pipeline(repo, StaticExtractor(_hot_extraction()), clock)
    warm_pipeline = _pipeline(repo, StaticExtractor(_warm_extraction()), clock)
    failing_pipeline = _pipeline(repo, StaticExtractor(error=RuntimeError("upstream down")), clock)

    clock.now = T0 - timedelta(days=2)
    hot_id = _ingest(hot_pipeline, source_event_id="q-hot", email="asha@example.com", name="Asha", message=HOT_MESSAGE)
    clock.now = T0 - timedelta(days=1)
    warm_id = _ingest(warm_pipeline, source_event_id="q-warm", email="ben@example.com", name="Ben", message=MEDIUM_MESSAGE)
    clock.now = T0
    unscored_id = _ingest(
        failing_pipeline,
        source_event_id="q-fail",
        email="cara@example.com",
        name="Cara",
        source=Source.INSTAGRAM,
        message="Hi there, what do you do?",
    )
    pipeline = hot_pipeline
    service = DashboardService(repo=repo, pipeline=pipeline)
    monkeypatch.setenv("ADMIN_TOKEN", "console-test")
    app.dependency_overrides[get_dashboard_service] = lambda: service
    try:
        page = asyncio.run(
            _request(
                "GET",
                "/admin/leads",
                headers={**ADMIN, "Origin": "http://localhost:5500"},
                params={"limit": 2, "sort": "created_at", "order": "desc"},
            )
        )
        assert page.status_code == 200
        assert page.headers["x-total-count"] == "3"
        assert "X-Total-Count" in page.headers.get("access-control-expose-headers", "")
        assert [row["id"] for row in page.json()] == [unscored_id, warm_id]

        second = asyncio.run(
            _request("GET", "/admin/leads", headers=ADMIN, params={"limit": 2, "offset": 2, "sort": "created_at", "order": "desc"})
        )
        assert second.headers["x-total-count"] == "3"
        assert [row["id"] for row in second.json()] == [hot_id]

        legacy = asyncio.run(_request("GET", "/admin/leads", headers=ADMIN))
        assert legacy.status_code == 200
        assert len(legacy.json()) == 3

        hot = asyncio.run(_request("GET", "/admin/leads", headers=ADMIN, params={"classification": "hot"}))
        assert [row["id"] for row in hot.json()] == [hot_id]
        unscored = asyncio.run(_request("GET", "/admin/leads", headers=ADMIN, params={"classification": "unscored"}))
        assert [row["id"] for row in unscored.json()] == [unscored_id]

        searched = asyncio.run(_request("GET", "/admin/leads", headers=ADMIN, params={"q": "ASHA"}))
        assert [row["id"] for row in searched.json()] == [hot_id]

        by_source = asyncio.run(_request("GET", "/admin/leads", headers=ADMIN, params={"source": "instagram"}))
        assert [row["id"] for row in by_source.json()] == [unscored_id]

        handed = asyncio.run(
            _request("GET", "/admin/leads", headers=ADMIN, params={"status": "Handed Over"})
        )
        assert [row["id"] for row in handed.json()] == [unscored_id]

        confident = asyncio.run(_request("GET", "/admin/leads", headers=ADMIN, params={"confidence_min": 0.9}))
        assert [row["id"] for row in confident.json()] == [hot_id]

        windowed = asyncio.run(
            _request(
                "GET",
                "/admin/leads",
                headers=ADMIN,
                params={"from": (T0 - timedelta(hours=36)).isoformat(), "to": T0.isoformat(), "sort": "created_at"},
            )
        )
        assert {row["id"] for row in windowed.json()} == {warm_id, unscored_id}

        by_points = asyncio.run(
            _request("GET", "/admin/leads", headers=ADMIN, params={"sort": "points", "order": "desc"})
        )
        assert [row["id"] for row in by_points.json()] == [hot_id, warm_id, unscored_id]

        for bad_params in (
            {"sort": "bogus"},
            {"order": "sideways"},
            {"classification": "lukewarm"},
            {"source": "tiktok"},
            {"status": "Nope"},
            {"from": T0.isoformat(), "to": (T0 - timedelta(days=1)).isoformat()},
            {"limit": 0},
            {"offset": -1},
        ):
            bad = asyncio.run(_request("GET", "/admin/leads", headers=ADMIN, params=bad_params))
            assert bad.status_code == 422, bad_params
    finally:
        app.dependency_overrides.clear()


@dataclass
class ReviewScenario:
    repo: InMemoryRepository
    clock: MutableClock
    sensitive_id: str
    low_id: str
    ai_failure_id: str
    conflict_id: str
    message_limit_id: str
    hot_id: str


def _review_scenario() -> ReviewScenario:
    repo = InMemoryRepository()
    clock = MutableClock(T0)
    hot_pipeline = _pipeline(repo, StaticExtractor(_hot_extraction()), clock)
    hot_id = _ingest(hot_pipeline, source_event_id="rv-hot", email="hot@example.com", name="Hot", message=HOT_MESSAGE)

    sensitive_message = (
        HOT_MESSAGE + " This is unacceptable, I want to talk to a real person."
    )
    sensitive_pipeline = _pipeline(repo, StaticExtractor(_sensitive_extraction()), clock)
    sensitive_id = _ingest(
        sensitive_pipeline,
        source_event_id="rv-sensitive",
        email="sensitive@example.com",
        name="Sensitive",
        message=sensitive_message,
    )

    low_message = HOT_MESSAGE + " Reach me at lead+tag@gmail.com"
    low_pipeline = _pipeline(repo, StaticExtractor(_low_confidence_extraction()), clock)
    low_id = _ingest(
        low_pipeline,
        source_event_id="rv-low",
        email="low@example.com",
        name="Low",
        message=low_message,
    )

    failing_pipeline = _pipeline(repo, StaticExtractor(error=RuntimeError("upstream down")), clock)
    ai_failure_id = _ingest(
        failing_pipeline,
        source_event_id="rv-ai-fail",
        email="fail@example.com",
        name="Fail",
        message="Hello, can you help me with something?",
    )

    conflict_a = _ingest(hot_pipeline, source_event_id="rv-conf-a", email="alice@example.com", name="Alice", message=HOT_MESSAGE)
    conflict_b = _ingest(
        hot_pipeline,
        source_event_id="rv-conf-b",
        email="bob@example.com",
        phone="+14155550100",
        name="Bob",
        message=HOT_MESSAGE,
    )
    assert conflict_a != conflict_b
    conflict_id = _ingest(
        hot_pipeline,
        source_event_id="rv-conf-c",
        email="alice@example.com",
        phone="+14155550100",
        name="Merge",
        message="Combining contacts",
    )

    limit_ids = set()
    for index in range(1, 6):
        limit_ids.add(
            _ingest(
                hot_pipeline,
                source_event_id=f"rv-limit-{index}",
                email="limit@example.com",
                name="Limit",
                message=HOT_MESSAGE,
            )
        )
    assert len(limit_ids) == 1
    message_limit_id = next(iter(limit_ids))

    return ReviewScenario(
        repo=repo,
        clock=clock,
        sensitive_id=sensitive_id,
        low_id=low_id,
        ai_failure_id=ai_failure_id,
        conflict_id=conflict_id,
        message_limit_id=message_limit_id,
        hot_id=hot_id,
    )


def test_review_queue_categories_and_primary_ordering(monkeypatch) -> None:
    scenario = _review_scenario()
    service = ReviewService(repo=scenario.repo, clock=scenario.clock)
    monkeypatch.setenv("ADMIN_TOKEN", "console-test")
    app.dependency_overrides[get_review_service] = lambda: service
    try:
        response = asyncio.run(_request("GET", "/admin/review/queue", headers=ADMIN))
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 5
    items = {item["lead"]["id"]: item for item in body["items"]}
    assert set(items) == {
        scenario.sensitive_id,
        scenario.low_id,
        scenario.ai_failure_id,
        scenario.conflict_id,
        scenario.message_limit_id,
    }
    assert items[scenario.sensitive_id]["categories"] == ["sensitive", "human_requested", "high_potential"]
    assert items[scenario.sensitive_id]["primary_category"] == "sensitive"
    assert "real person" in items[scenario.sensitive_id]["last_message"]
    assert items[scenario.low_id]["categories"] == ["low_confidence"]
    assert items[scenario.ai_failure_id]["primary_category"] == "ai_failure"
    assert items[scenario.conflict_id]["primary_category"] == "data_conflict"
    assert items[scenario.message_limit_id]["categories"] == ["message_limit", "high_potential"]
    categories = {row["key"]: row["count"] for row in body["categories"]}
    assert categories["sensitive"] == 1
    assert categories["human_requested"] == 1
    assert categories["ai_failure"] == 1
    assert categories["data_conflict"] == 1
    assert categories["message_limit"] == 1
    assert categories["high_potential"] == 2
    assert categories["low_confidence"] == 1
    assert categories["other"] == 0
    assert items[scenario.low_id]["summary"]


def test_review_actions_assign_correct_requalify_and_outcome(monkeypatch) -> None:
    scenario = _review_scenario()
    repo = scenario.repo
    clock = scenario.clock
    hot_extractor = StaticExtractor(_hot_extraction())
    service = ReviewService(repo=repo, clock=clock, extractor=hot_extractor)
    monkeypatch.setenv("ADMIN_TOKEN", "console-test")
    app.dependency_overrides[get_review_service] = lambda: service
    try:
        assigned = asyncio.run(
            _request(
                "POST",
                f"/admin/leads/{scenario.low_id}/assign",
                headers=ADMIN,
                json={"reviewer": "alice", "assignee": "bob"},
            )
        )
        assert assigned.status_code == 200
        assert assigned.json()["owner"] == "bob"
        assert repo.list_activities(scenario.low_id)[-1].type == "human_assigned"

        wrong_owner = asyncio.run(
            _request(
                "POST",
                f"/admin/leads/{scenario.low_id}/correct",
                headers=ADMIN,
                json={"reviewer": "alice", "points": 10},
            )
        )
        assert wrong_owner.status_code == 409

        empty_correct = asyncio.run(
            _request(
                "POST",
                f"/admin/leads/{scenario.low_id}/correct",
                headers=ADMIN,
                json={"reviewer": "bob"},
            )
        )
        assert empty_correct.status_code == 409

        corrected = asyncio.run(
            _request(
                "POST",
                f"/admin/leads/{scenario.low_id}/correct",
                headers=ADMIN,
                json={
                    "reviewer": "bob",
                    "score": "Warm",
                    "points": 55,
                    "reason": "Manual override after call",
                    "notes": "Customer confirmed budget on the phone",
                },
            )
        )
        assert corrected.status_code == 200
        corrected_lead = corrected.json()
        assert corrected_lead["score"] == "Warm"
        assert corrected_lead["points"] == 55
        assert corrected_lead["reason"] == "Manual override after call"
        assert corrected_lead["status"] == "Handed Over"
        correction_audit = repo.list_audit(scenario.low_id)[-1]
        assert correction_audit.action == "human_correction"
        assert correction_audit.decision["previous"]["score"] == "Cold"

        wrong_requalify = asyncio.run(
            _request(
                "POST",
                f"/admin/leads/{scenario.low_id}/requalify",
                headers=ADMIN,
                json={"reviewer": "alice"},
            )
        )
        assert wrong_requalify.status_code == 409

        requalified = asyncio.run(
            _request(
                "POST",
                f"/admin/leads/{scenario.low_id}/requalify",
                headers=ADMIN,
                json={"reviewer": "bob"},
            )
        )
        assert requalified.status_code == 200
        requalified_lead = requalified.json()
        assert requalified_lead["score"] == "Hot"
        assert requalified_lead["points"] == 100
        assert requalified_lead["status"] == "Handed Over"
        assert repo.list_activities(scenario.low_id)[-1].type == "requalified"
        requalify_audit = repo.list_audit(scenario.low_id)[-1]
        assert requalify_audit.action == "requalified"
        assert requalify_audit.model == "static-model"
        assert requalify_audit.prompt_version == "v1"
        assert requalify_audit.model_output["service_fit"] == "in_scope"
        assert "l***@gmail.com" in requalify_audit.input_masked
        assert "lead+tag@gmail.com" not in requalify_audit.input_masked

        claimed = asyncio.run(
            _request(
                "POST",
                f"/admin/leads/{scenario.ai_failure_id}/claim",
                headers=ADMIN,
                json={"reviewer": "bob"},
            )
        )
        assert claimed.status_code == 200
        assert repo.list_audit(scenario.ai_failure_id)[-1].action == "human_claimed"

        failing_service = ReviewService(repo=repo, clock=clock, extractor=StaticExtractor(error=RuntimeError("model down")))
        app.dependency_overrides[get_review_service] = lambda: failing_service
        failed_requalify = asyncio.run(
            _request(
                "POST",
                f"/admin/leads/{scenario.ai_failure_id}/requalify",
                headers=ADMIN,
                json={"reviewer": "bob"},
            )
        )
        assert failed_requalify.status_code == 502
        assert "model down" in failed_requalify.json()["detail"]
        failed_lead = repo.get_lead(scenario.ai_failure_id)
        assert failed_lead is not None and failed_lead.status.value == "Handed Over"
        assert repo.list_activities(scenario.ai_failure_id)[-1].type == "requalify_failed"
        assert repo.list_audit(scenario.ai_failure_id)[-1].action == "requalify_failed"

        rejected_without_reason = asyncio.run(
            _request(
                "POST",
                f"/admin/leads/{scenario.ai_failure_id}/outcome",
                headers=ADMIN,
                json={"reviewer": "bob", "outcome": "rejected"},
            )
        )
        assert rejected_without_reason.status_code == 409

        rejected = asyncio.run(
            _request(
                "POST",
                f"/admin/leads/{scenario.ai_failure_id}/outcome",
                headers=ADMIN,
                json={"reviewer": "bob", "outcome": "rejected", "reason": "Out of service area"},
            )
        )
        assert rejected.status_code == 200
        assert rejected.json()["status"] == "Closed"
        outcome_audit = repo.list_audit(scenario.ai_failure_id)[-1]
        assert outcome_audit.action == "human_outcome"
        assert outcome_audit.decision == {"outcome": "rejected", "reason": "Out of service area"}

        missing = asyncio.run(
            _request(
                "POST",
                "/admin/leads/missing/assign",
                headers=ADMIN,
                json={"reviewer": "alice", "assignee": "bob"},
            )
        )
        assert missing.status_code == 404
        not_in_review = asyncio.run(
            _request(
                "POST",
                f"/admin/leads/{scenario.hot_id}/assign",
                headers=ADMIN,
                json={"reviewer": "alice", "assignee": "bob"},
            )
        )
        assert not_in_review.status_code == 409

        resolved = service.resolve(scenario.conflict_id, "bob", HumanOutcome.RESOLVED)
        assert resolved.status == "Closed" if isinstance(resolved.status, str) else resolved.status.value == "Closed"
        assert repo.list_audit(scenario.conflict_id)[-1].decision == {"outcome": "resolved"}

        no_extractor = ReviewService(repo=repo, clock=clock)
        with pytest.raises(RequalifyFailed, match="extractor is not configured"):
            no_extractor.requalify(scenario.low_id, "bob")
    finally:
        app.dependency_overrides.clear()


def _metrics_scenario(monkeypatch) -> tuple[InMemoryRepository, MutableClock, dict[str, str]]:
    for name in ("GMAIL_ADDRESS", "GMAIL_APP_PASSWORD", "EMAIL_ALLOWLIST", "CALCOM_EVENT_URL", "CALCOM_WEBHOOK_SECRET"):
        monkeypatch.delenv(name, raising=False)
    repo = InMemoryRepository()
    t0 = datetime(2026, 12, 10, 10, 0, tzinfo=timezone.utc)
    clock = MutableClock(t0)
    usage_extractor = UsageExtractor(_hot_extraction())
    success_pipeline = LeadPipeline(repo=repo, extractor=usage_extractor, booking_url=None, clock=clock)
    failing_pipeline = LeadPipeline(
        repo=repo, extractor=UsageExtractor(error=RuntimeError("upstream down")), booking_url=None, clock=clock
    )
    first_id = _ingest(success_pipeline, source_event_id="m-1", email="one@example.com", name="One", message=HOT_MESSAGE)
    clock.now = t0 + timedelta(days=1)
    second_id = _ingest(success_pipeline, source_event_id="m-2", email="two@example.com", name="Two", message=HOT_MESSAGE)
    clock.now = t0 + timedelta(days=2, hours=1)
    third_id = _ingest(failing_pipeline, source_event_id="m-3", email="three@example.com", name="Three", message=HOT_MESSAGE)
    ids = {"first": first_id, "second": second_id, "third": third_id}
    return repo, clock, ids


def test_metrics_endpoint_overview_analytics_and_validation(monkeypatch) -> None:
    repo, clock, ids = _metrics_scenario(monkeypatch)
    usage_pipeline = LeadPipeline(repo=repo, extractor=StaticExtractor(_hot_extraction()), booking_url=None, clock=clock)
    analytics_service = AnalyticsService(repo=repo, clock=clock)
    dashboard_service = DashboardService(repo=repo, pipeline=usage_pipeline)
    monkeypatch.setenv("ADMIN_TOKEN", "console-test")
    app.dependency_overrides[get_analytics_service] = lambda: analytics_service
    app.dependency_overrides[get_dashboard_service] = lambda: dashboard_service
    try:
        response = asyncio.run(_request("GET", "/admin/metrics", headers=ADMIN))
        assert response.status_code == 200
        body = response.json()
        assert body["range"]["granularity"] == "day"
        assert body["generated_at"].startswith("2026-12-12T11:00:00")

        overview = {kpi["key"]: kpi for kpi in body["overview"]["kpis"]}
        assert list(overview) == [
            "total_leads",
            "hot_leads",
            "warm_leads",
            "cold_leads",
            "human_review_leads",
            "automated_messages",
            "reply_rate",
            "avg_ai_latency_ms",
        ]
        assert overview["total_leads"]["value"] == 3
        assert overview["total_leads"]["display"] == "3"
        assert overview["hot_leads"]["value"] == 2
        assert overview["warm_leads"]["value"] == 0
        assert overview["cold_leads"]["value"] == 0
        assert overview["human_review_leads"]["value"] == 1
        assert overview["automated_messages"]["value"] == 2
        assert overview["reply_rate"]["value"] == 0.0
        assert overview["reply_rate"]["display"] == "0.0%"
        assert overview["avg_ai_latency_ms"]["value"] is not None
        assert all(kpi["formula"] for kpi in overview.values())

        analytics = {kpi["key"]: kpi for kpi in body["analytics"]["kpis"]}
        assert list(analytics) == [
            "qualification_rate",
            "hot_lead_rate",
            "handover_rate",
            "automation_coverage",
            "reply_rate",
            "opt_out_rate",
            "avg_first_response_seconds",
            "avg_messages_per_lead",
            "avg_ai_latency_ms",
            "avg_confidence",
        ]
        assert analytics["qualification_rate"]["value"] == pytest.approx(0.6667)
        assert analytics["hot_lead_rate"]["value"] == 1.0
        assert analytics["handover_rate"]["value"] == pytest.approx(0.3333)
        assert analytics["automation_coverage"]["value"] == pytest.approx(0.6667)
        assert analytics["reply_rate"]["value"] == 0.0
        assert analytics["opt_out_rate"]["value"] == 0.0
        assert analytics["avg_first_response_seconds"]["value"] == 0.0
        assert analytics["avg_messages_per_lead"]["value"] == 1.0
        assert analytics["avg_confidence"]["value"] == pytest.approx(0.98)
        assert all(kpi["formula"] for kpi in analytics.values())

        trend = body["overview"]["trend"]
        assert sum(bucket["leads"] for bucket in trend) == 3
        assert sum(bucket["hot"] for bucket in trend) == 2
        assert sum(bucket["inbound_messages"] for bucket in trend) == 3
        assert sum(bucket["outbound_messages"] for bucket in trend) == 2
        assert body["analytics"]["trend"] == trend

        scores = {item["key"]: item["count"] for item in body["overview"]["score_distribution"]}
        assert scores == {"hot": 2, "warm": 0, "cold": 0, "unscored": 1}
        sources = {item["key"]: item["count"] for item in body["overview"]["source_distribution"]}
        assert sources == {"website": 3, "instagram": 0, "email": 0}
        statuses = {item["key"]: item["count"] for item in body["analytics"]["status_distribution"]}
        assert statuses["Follow-up Sent"] == 2
        assert statuses["Handed Over"] == 1
        routing = {item["key"]: item["count"] for item in body["analytics"]["routing_distribution"]}
        assert routing == {"start_booking": 2}
        channels = {item["key"]: item["count"] for item in body["analytics"]["channel_distribution"]}
        assert channels == {"email:out": 2, "website:in": 3}
        funnel = {stage["key"]: stage for stage in body["analytics"]["funnel"]}
        assert funnel["captured"]["count"] == 3
        assert funnel["scored"]["count"] == 2
        assert funnel["contacted"]["count"] == 2
        assert funnel["replied"]["count"] == 0
        assert funnel["handed_over"]["count"] == 1
        assert funnel["closed"]["count"] == 0

        latency = body["analytics"]["latency"]
        assert latency["count"] == 3
        assert latency["p50_ms"] is not None and latency["max_ms"] is not None
        usage = body["analytics"]["usage"]
        assert usage["calls"] == 3
        assert usage["input_tokens"] == 300
        assert usage["output_tokens"] == 60
        assert usage["estimated_cost_usd"] == pytest.approx(0.000054)
        assert usage["input_usd_per_mtok"] == 0.1
        assert usage["output_usd_per_mtok"] == 0.4

        assert len(body["overview"]["recent_activity"]) > 0
        assert len(body["overview"]["recent_executions"]) == 3
        assert len(body["overview"]["review_alerts"]) == 1
        assert body["overview"]["review_alerts"][0]["lead"]["id"] == ids["third"]
        assert body["overview"]["review_alerts"][0]["categories"] == ["ai_failure"]

        hourly = asyncio.run(
            _request(
                "GET",
                "/admin/metrics",
                headers=ADMIN,
                params={"from": "2026-12-10T10:00:00+00:00", "to": "2026-12-10T13:00:00+00:00"},
            )
        )
        assert hourly.status_code == 200
        hourly_body = hourly.json()
        assert hourly_body["range"]["granularity"] == "hour"
        assert len(hourly_body["overview"]["trend"]) == 4
        hourly_overview = {kpi["key"]: kpi for kpi in hourly_body["overview"]["kpis"]}
        assert hourly_overview["total_leads"]["value"] == 1
        assert hourly_overview["hot_leads"]["value"] == 1

        for bad_params in (
            {"from": "2026-12-10T10:00:00+00:00", "to": "2026-12-10T10:00:00+00:00"},
            {"from": "2025-01-01T00:00:00+00:00", "to": "2026-12-10T10:00:00+00:00"},
        ):
            bad = asyncio.run(_request("GET", "/admin/metrics", headers=ADMIN, params=bad_params))
            assert bad.status_code == 422, bad_params
    finally:
        app.dependency_overrides.clear()


def test_metrics_counts_replies_and_first_response() -> None:
    repo = InMemoryRepository()
    t0 = datetime(2026, 12, 20, 9, 0, tzinfo=timezone.utc)
    clock = MutableClock(t0)
    pipeline = _pipeline(repo, StaticExtractor(_hot_extraction()), clock)
    first = _ingest(pipeline, source_event_id="reply-1", email="reply@example.com", name="Reply", message=HOT_MESSAGE)
    clock.now = t0 + timedelta(seconds=45)
    second = _ingest(pipeline, source_event_id="reply-2", email="reply@example.com", name="Reply", message=HOT_MESSAGE)
    assert first == second

    service = AnalyticsService(repo=repo, clock=clock)
    response = service.metrics()
    analytics = {kpi.key: kpi for kpi in response.analytics.kpis}
    overview = {kpi.key: kpi for kpi in response.overview.kpis}
    assert analytics["reply_rate"].value == 1.0
    assert analytics["automation_coverage"].value == 1.0
    assert analytics["avg_first_response_seconds"].value == 0.0
    assert analytics["avg_messages_per_lead"].value == 2.0
    assert overview["automated_messages"].value == 2
    assert overview["total_leads"].value == 1


def test_resolve_range_defaults_and_validation() -> None:
    now = datetime(2026, 12, 20, 9, 0, tzinfo=timezone.utc)
    start, end, granularity = resolve_range(None, None, now)
    assert end == now
    assert start == now - timedelta(days=7)
    assert granularity == "day"

    naive = datetime(2026, 12, 20, 9, 0)
    start, end, granularity = resolve_range(naive, naive + timedelta(hours=2), now)
    assert start.tzinfo is not None and end.tzinfo is not None
    assert granularity == "hour"

    with pytest.raises(ValueError):
        resolve_range(now, now, now)
    with pytest.raises(ValueError):
        resolve_range(now - timedelta(days=367), now, now)


def test_audit_endpoint_filters_and_paginates(monkeypatch) -> None:
    repo, clock, ids = _metrics_scenario(monkeypatch)
    pipeline = LeadPipeline(repo=repo, extractor=StaticExtractor(_hot_extraction()), booking_url=None, clock=clock)
    service = DashboardService(repo=repo, pipeline=pipeline)
    monkeypatch.setenv("ADMIN_TOKEN", "console-test")
    app.dependency_overrides[get_dashboard_service] = lambda: service
    try:
        all_entries = asyncio.run(_request("GET", "/admin/audit", headers=ADMIN))
        assert all_entries.status_code == 200
        body = all_entries.json()
        assert body["total"] == 3
        assert body["limit"] == 50 and body["offset"] == 0
        assert [item["action"] for item in body["items"]] == [
            "handover_extraction_failed",
            "start_booking",
            "start_booking",
        ]
        assert body["items"][0]["input_tokens"] == 100
        assert body["items"][0]["output_tokens"] == 20

        by_action = asyncio.run(_request("GET", "/admin/audit", headers=ADMIN, params={"action": "start_booking"}))
        assert by_action.json()["total"] == 2

        by_lead = asyncio.run(_request("GET", "/admin/audit", headers=ADMIN, params={"lead_id": ids["first"]}))
        assert by_lead.json()["total"] == 1
        assert by_lead.json()["items"][0]["lead_id"] == ids["first"]

        by_model = asyncio.run(_request("GET", "/admin/audit", headers=ADMIN, params={"model": "usage-model"}))
        assert by_model.json()["total"] == 3
        assert by_model.json()["items"][0]["model"] == "usage-model"
        no_model = asyncio.run(_request("GET", "/admin/audit", headers=ADMIN, params={"model": "other"}))
        assert no_model.json()["total"] == 0

        by_prompt = asyncio.run(_request("GET", "/admin/audit", headers=ADMIN, params={"prompt_version": "v2"}))
        assert by_prompt.json()["total"] == 3

        windowed = asyncio.run(
            _request(
                "GET",
                "/admin/audit",
                headers=ADMIN,
                params={"from": "2026-12-10T00:00:00+00:00", "to": "2026-12-10T23:59:59+00:00"},
            )
        )
        assert windowed.json()["total"] == 1
        assert windowed.json()["items"][0]["lead_id"] == ids["first"]

        page = asyncio.run(_request("GET", "/admin/audit", headers=ADMIN, params={"limit": 1, "offset": 1}))
        assert page.json()["total"] == 3
        assert page.json()["limit"] == 1 and page.json()["offset"] == 1
        assert len(page.json()["items"]) == 1

        for bad_params in (
            {"limit": 201},
            {"offset": -1},
            {"from": "2026-12-12T00:00:00+00:00", "to": "2026-12-10T00:00:00+00:00"},
        ):
            bad = asyncio.run(_request("GET", "/admin/audit", headers=ADMIN, params=bad_params))
            assert bad.status_code == 422, bad_params
    finally:
        app.dependency_overrides.clear()


def test_automation_endpoint_stages_errors_and_capabilities(monkeypatch) -> None:
    repo, clock, _ids = _metrics_scenario(monkeypatch)
    analytics_service = AnalyticsService(repo=repo, clock=clock)
    monkeypatch.setenv("ADMIN_TOKEN", "console-test")
    app.dependency_overrides[get_analytics_service] = lambda: analytics_service
    try:
        response = asyncio.run(_request("GET", "/admin/automation", headers=ADMIN))
        assert response.status_code == 200
        body = response.json()
        counts = body["counts"]
        assert counts["webhook_events_total"] == 3
        assert counts["webhook_events_processed"] == 3
        assert counts["webhook_events_failed"] == 0
        assert counts["messages_inbound"] == 3
        assert counts["messages_outbound"] == 2
        assert counts["messages_failed"] == 0
        assert counts["audit_entries"] == 3
        assert counts["ai_calls"] == 3
        assert counts["errors_pending"] == 1

        stages = {stage["key"]: stage for stage in body["stages"]}
        assert set(stages) == {
            "capture",
            "extraction",
            "scoring",
            "routing",
            "outbound",
            "replies",
            "booking",
            "human_review",
            "timeouts",
        }
        assert stages["capture"]["status"] == "ok"
        assert stages["capture"]["errors"] == 0
        assert stages["capture"]["count"] == 3
        assert stages["extraction"]["status"] == "attention"
        assert stages["extraction"]["errors"] == 1
        assert stages["extraction"]["count"] == 3
        assert stages["scoring"]["status"] == "ok"
        assert stages["scoring"]["count"] == 2
        assert stages["routing"]["status"] == "ok"
        assert stages["routing"]["count"] == 2
        assert stages["outbound"]["status"] == "ok"
        assert stages["outbound"]["count"] == 2
        assert "2 simulated" in stages["outbound"]["summary"]
        assert stages["replies"]["status"] == "ok"
        assert stages["replies"]["count"] == 3
        assert stages["booking"]["status"] == "unconfigured"
        assert stages["human_review"]["status"] == "attention"
        assert stages["human_review"]["count"] == 1
        assert stages["timeouts"]["status"] == "idle"

        capabilities = body["capabilities"]
        assert capabilities["email_delivery_configured"] is False
        assert capabilities["calcom_configured"] is False
        assert capabilities["manual_retry_supported"] is False
        assert capabilities["note"]

        assert len(body["error_queue"]) == 1
        error = body["error_queue"][0]
        assert error["stage"] == "extraction"
        assert error["state"] == "pending"
        assert error["attempts"] == 1
        assert "three@example.com" not in str(error["payload"])

        message_status = {item["key"]: item["count"] for item in body["message_status"]}
        assert message_status == {"received": 3, "simulated": 2}
        status_distribution = {item["key"]: item["count"] for item in body["status_distribution"]}
        assert status_distribution["Follow-up Sent"] == 2
        assert status_distribution["Handed Over"] == 1
        assert len(body["recent_executions"]) == 3

        monkeypatch.setenv("GMAIL_ADDRESS", "ops@example.com")
        monkeypatch.setenv("GMAIL_APP_PASSWORD", "app-password")
        monkeypatch.setenv("EMAIL_ALLOWLIST", "lead@example.com")
        monkeypatch.setenv("CALCOM_EVENT_URL", "https://cal.com/demo/intro")
        monkeypatch.setenv("CALCOM_WEBHOOK_SECRET", "cal-secret")
        configured = asyncio.run(_request("GET", "/admin/automation", headers=ADMIN))
        configured_body = configured.json()
        assert configured_body["capabilities"]["email_delivery_configured"] is True
        assert configured_body["capabilities"]["calcom_configured"] is True
        configured_stages = {stage["key"]: stage for stage in configured_body["stages"]}
        assert configured_stages["booking"]["status"] == "idle"

        bad = asyncio.run(
            _request(
                "GET",
                "/admin/automation",
                headers=ADMIN,
                params={"from": "2026-12-12T00:00:00+00:00", "to": "2026-12-10T00:00:00+00:00"},
            )
        )
        assert bad.status_code == 422
    finally:
        app.dependency_overrides.clear()


def _snapshot_from(repo: InMemoryRepository, kind: str, start: datetime, end: datetime) -> dict[str, Any]:
    def in_range(value: datetime) -> bool:
        return start <= value <= end

    leads = repo.list_leads()
    if kind == "metrics":
        leads_in_range = [lead for lead in leads if in_range(lead.created_at)]
        lead_ids = {lead.id for lead in leads_in_range}
        review_leads = sorted(
            (lead for lead in leads if lead.status.value == "Handed Over"),
            key=lambda lead: lead.updated_at,
            reverse=True,
        )[:5]
        review_ids = {lead.id for lead in review_leads}
        review_messages: dict[str, dict[str, Any]] = {}
        for message in repo.list_all_messages():
            if message.lead_id in review_ids and message.direction == "in":
                review_messages[message.lead_id] = {
                    "lead_id": message.lead_id,
                    "body": message.body,
                }
        return {
            "leads": leads_in_range,
            "messages": [m for m in repo.list_all_messages() if m.lead_id in lead_ids],
            "activities": [a for a in repo.list_all_activities() if in_range(a.created_at)],
            "audit": [a for a in repo.list_audit() if in_range(a.created_at)],
            "review_leads": review_leads,
            "review_activities": [a for a in repo.list_all_activities() if a.lead_id in review_ids],
            "review_messages": list(review_messages.values()),
        }

    messages = [m for m in repo.list_all_messages() if in_range(m.created_at)]
    activities = [a for a in repo.list_all_activities() if in_range(a.created_at)]
    audit = [a for a in repo.list_audit() if in_range(a.created_at)]
    errors = [e for e in repo.list_errors() if in_range(e.created_at)]
    events = [e for e in repo.list_events() if in_range(e.created_at)]
    route_labels = {key for key, _ in ROUTING_ACTIONS}

    def stage_counts(stages: set[str]) -> int:
        return sum(1 for error in errors if error.stage in stages)

    status_counts: dict[str, int] = {}
    for lead in leads:
        status_counts[lead.status.value] = status_counts.get(lead.status.value, 0) + 1
    message_counts: dict[str, int] = {}
    for message in messages:
        message_counts[message.status] = message_counts.get(message.status, 0) + 1
    error_stage_counts: dict[str, int] = {}
    for error in errors:
        error_stage_counts[error.stage] = error_stage_counts.get(error.stage, 0) + 1
    return {
        "leads_total": sum(1 for lead in leads if in_range(lead.created_at)),
        "scored_count": sum(1 for lead in leads if in_range(lead.created_at) and lead.score is not None),
        "pending_review": sum(1 for lead in leads if lead.status.value == "Handed Over"),
        "status_counts": [{"status": key, "count": count} for key, count in status_counts.items()],
        "event_stats": {
            "total": len(events),
            "processed": sum(1 for event in events if event.state == "processed"),
            "failed": sum(1 for event in events if event.state == "failed"),
        },
        "message_stats": {
            "inbound": sum(1 for m in messages if m.direction == "in"),
            "outbound": sum(1 for m in messages if m.direction == "out"),
            "failed": sum(1 for m in messages if m.direction == "out" and m.status == "failed"),
            "simulated": sum(1 for m in messages if m.direction == "out" and m.status == "simulated"),
            "by_status": [{"status": key, "count": count} for key, count in message_counts.items()],
        },
        "activity_stats": {
            "routing": sum(1 for a in activities if a.type in route_labels),
            "bookings": sum(1 for a in activities if a.type in {"calcom_booked", "calcom_rescheduled", "calcom_cancelled"}),
            "timeouts": sum(1 for a in activities if a.type == "clarification_timeout"),
        },
        "audit_stats": {
            "entries": len(audit),
            "ai_calls": sum(1 for a in audit if a.latency_ms is not None),
        },
        "recent_audit": sorted(audit, key=lambda a: a.created_at, reverse=True)[:20],
        "error_stats": {
            "pending": sum(1 for e in repo.list_errors() if e.state == "pending"),
            "by_stage": [{"stage": key, "count": count} for key, count in error_stage_counts.items()],
        },
        "error_queue": sorted(repo.list_errors(), key=lambda e: e.created_at, reverse=True)[:50],
    }


def test_snapshot_paths_match_in_memory_metrics_and_automation(monkeypatch) -> None:
    repo, clock, _ = _metrics_scenario(monkeypatch)
    service = AnalyticsService(repo=repo, clock=clock)
    plain_metrics = service.metrics()
    plain_automation = service.automation()
    repo.dashboard_snapshot = lambda kind, start, end: _snapshot_from(repo, kind, start, end)
    assert service.metrics().model_dump(mode="json") == plain_metrics.model_dump(mode="json")
    assert service.automation().model_dump(mode="json") == plain_automation.model_dump(mode="json")


def test_admin_get_responses_set_private_cache_and_support_etag_304(monkeypatch) -> None:
    repo, clock, _ = _metrics_scenario(monkeypatch)
    analytics_service = AnalyticsService(repo=repo, clock=clock)
    monkeypatch.setenv("ADMIN_TOKEN", "console-test")
    app.dependency_overrides[get_analytics_service] = lambda: analytics_service
    try:
        first = asyncio.run(_request("GET", "/admin/metrics", headers=ADMIN))
        assert first.status_code == 200
        assert first.headers["cache-control"] == "private, max-age=15, stale-while-revalidate=30"
        etag = first.headers["etag"]
        assert etag

        second = asyncio.run(_request("GET", "/admin/metrics", headers={**ADMIN, "If-None-Match": etag}))
        assert second.status_code == 304
        assert second.content == b""
        assert second.headers["etag"] == etag

        health = asyncio.run(_request("GET", "/health"))
        assert "private" not in health.headers.get("cache-control", "")
    finally:
        app.dependency_overrides.clear()
