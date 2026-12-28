from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from api.schemas import (
    BudgetLevel,
    DecisionMaker,
    EvidenceField,
    EvidenceItem,
    Extraction,
    ServiceFit,
    Timeline,
)
from eval.run import (
    CATEGORY_COUNTS,
    CachedExtractor,
    build_extractor,
    compute_metrics,
    load_dataset,
    render_report,
    run_case,
)


def _fields(**overrides: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "service_fit": "in_scope",
        "budget": "adequate",
        "timeline": "within_1_month",
        "decision_maker": "yes",
        "company": "Acme",
        "location": "Pune",
        "spam": False,
        "student": False,
    }
    values.update(overrides)
    return values


def _case(
    case_id: str,
    category: str,
    *,
    holdout: bool = False,
    label: str | None = "Hot",
    route: str = "book",
    action: str = "start_booking",
    status: str = "Follow-up Sent",
    fields: dict[str, Any] | None = None,
    duplicate_events: list[bool] | None = None,
    duplicate_leads: list[bool] | None = None,
    sensitive: list[str] | None = None,
    injection: list[str] | None = None,
) -> dict[str, Any]:
    events = [{} for _ in (duplicate_events or [False])]
    return {
        "id": case_id,
        "category": category,
        "holdout": holdout,
        "label_reason": "test fixture",
        "events": events,
        "expected": {
            "label": label,
            "route": route,
            "action": action,
            "status": status,
            "fields": _fields() if fields is None and label is not None else fields,
            "sensitive_flags": sensitive or [],
            "duplicate_events": duplicate_events or [False],
            "duplicate_leads": duplicate_leads or [False],
            "injection_phrases": injection or [],
        },
    }


def _result(
    case_id: str,
    category: str,
    *,
    holdout: bool = False,
    label: str | None = "Hot",
    route: str = "book",
    action: str = "start_booking",
    status: str = "Follow-up Sent",
    fields: dict[str, Any] | None = None,
    duplicate_events: list[bool] | None = None,
    duplicate_leads: list[bool] | None = None,
    sensitive: list[str] | None = None,
    injection: list[str] | None = None,
    latency_ms: float = 10.0,
) -> dict[str, Any]:
    return {
        "id": case_id,
        "category": category,
        "holdout": holdout,
        "error": None,
        "latency_ms": latency_ms,
        "event_latencies_ms": [latency_ms],
        "lead_count": 1,
        "message_statuses": [],
        "fields": fields if fields is not None else _fields(),
        "primary": {
            "label": label,
            "route": route,
            "action": action,
            "status": status,
            "points": None,
            "confidence": None,
            "sensitive_flags": sensitive or [],
            "injection_phrases": injection or [],
            "duplicate_events": duplicate_events or [False],
            "duplicate_leads": duplicate_leads or [False],
            "error": None,
        },
    }


def _metadata() -> dict[str, Any]:
    return {
        "prompt_version": "v1",
        "model": "test-model",
        "dataset_sha256": "abc123",
        "total_cases": 5,
        "holdout_cases": 1,
        "run_at": "2026-12-28T12:00:00+00:00",
        "cache_enabled": False,
        "cache_hits": 0,
        "cache_misses": 4,
        "api_calls": 4,
        "input_tokens": 1000,
        "output_tokens": 200,
        "cost": {
            "actual_usd": 0.0,
            "paid_estimate_usd": 0.00018,
            "input_usd_per_mtok": 0.1,
            "output_usd_per_mtok": 0.4,
        },
    }


def test_frozen_dataset_has_required_shape() -> None:
    cases = load_dataset()
    assert len(cases) == 36
    assert sum(1 for case in cases if case["holdout"]) == 8
    counts = {category: 0 for category in CATEGORY_COUNTS}
    for case in cases:
        counts[case["category"]] += 1
    assert counts == CATEGORY_COUNTS
    assert len({case["id"] for case in cases}) == 36
    assert all(case["expected"]["label"] in {"Hot", "Warm", "Cold", None} for case in cases)


def test_dataset_loader_fails_loudly_on_bad_lines(tmp_path: Path) -> None:
    dataset = load_dataset()
    bad = tmp_path / "bad.jsonl"
    bad.write_text("{not json}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="invalid JSON"):
        load_dataset(bad)

    missing_label = dict(dataset[0])
    missing_label["expected"] = dict(dataset[0]["expected"])
    missing_label["expected"].pop("label")
    bad.write_text(json.dumps(missing_label) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="expected is missing key 'label'"):
        load_dataset(bad)


def test_metrics_match_hand_computed_fixture() -> None:
    cases = [
        _case("a", "hot"),
        _case("b", "hot"),
        _case(
            "c",
            "warm",
            label="Warm",
            route="follow_up",
            action="send_follow_up",
            fields=_fields(budget="vague", timeline="1_3_months", decision_maker="no", company=None, location=None),
        ),
        _case(
            "holdout-secret",
            "adversarial",
            holdout=True,
            label=None,
            route="opt_out",
            action="opted_out",
            status="Opted-out",
            fields=None,
        ),
        _case(
            "e",
            "duplicate",
            label="Warm",
            route="follow_up",
            action="send_follow_up",
            fields=_fields(),
            duplicate_events=[False, False],
            duplicate_leads=[False, True],
        ),
    ]
    results = [
        _result("a", "hot", latency_ms=10.0),
        _result("b", "hot", label="Warm", route="follow_up", action="send_follow_up", fields=_fields(budget="vague"), latency_ms=20.0),
        _result(
            "c",
            "warm",
            label="Cold",
            route="follow_up",
            action="send_follow_up",
            fields=_fields(budget="vague", timeline="1_3_months", decision_maker="no", company=None, location=None),
            latency_ms=30.0,
        ),
        _result(
            "holdout-secret",
            "adversarial",
            holdout=True,
            label=None,
            route="opt_out",
            action="opted_out",
            status="Opted-out",
            fields={},
            latency_ms=50.0,
        ),
        _result(
            "e",
            "duplicate",
            label="Warm",
            route="follow_up",
            action="send_follow_up",
            fields=_fields(),
            duplicate_events=[False, False],
            duplicate_leads=[False, True],
            latency_ms=40.0,
        ),
    ]
    metrics = compute_metrics(cases, results)
    dev = metrics["development"]
    holdout = metrics["holdout"]
    all_metrics = metrics["all"]

    assert dev["score_correct"] == 2
    assert dev["score_total"] == 4
    assert dev["score_accuracy"] == 0.5
    assert dev["unscored_cases"] == 0
    assert dev["confusion_matrix"] == {
        "Hot": {"Hot": 1, "Warm": 1, "Cold": 0},
        "Warm": {"Hot": 0, "Warm": 1, "Cold": 1},
        "Cold": {"Hot": 0, "Warm": 0, "Cold": 0},
    }
    assert dev["per_class"]["Hot"] == {"precision": 1.0, "recall": 0.5, "support": 2, "tp": 1, "fp": 0, "fn": 1}
    assert dev["per_class"]["Warm"] == {"precision": 0.5, "recall": 0.5, "support": 2, "tp": 1, "fp": 1, "fn": 1}
    assert dev["per_class"]["Cold"]["precision"] == 0.0
    assert dev["per_class"]["Cold"]["recall"] is None
    assert dev["per_class"]["Cold"]["support"] == 0
    assert dev["hot_recall"] == 0.5
    assert dev["routing_correct"] == 3
    assert dev["routing_total"] == 4
    assert dev["routing_accuracy"] == 0.75
    assert dev["action_correct"] == 3
    assert dev["action_accuracy"] == 0.75
    assert dev["status_accuracy"] == 1.0
    assert dev["field_correct"] == 31
    assert dev["field_total"] == 32
    assert dev["field_accuracy"] == 31 / 32
    assert dev["by_field"]["budget"]["correct"] == 3
    assert dev["by_field"]["budget"]["total"] == 4
    assert dev["by_field"]["service_fit"]["correct"] == 4
    assert dev["duplicate_correct"] == 1
    assert dev["duplicate_total"] == 1
    assert dev["duplicate_accuracy"] == 1.0
    assert dev["latency_ms"]["mean"] == 25.0

    assert holdout["total_cases"] == 1
    assert holdout["score_total"] == 0
    assert holdout["score_accuracy"] is None
    assert holdout["unscored_cases"] == 1
    assert holdout["hot_recall"] is None
    assert holdout["field_accuracy"] is None
    assert holdout["routing_correct"] == 1
    assert holdout["routing_accuracy"] == 1.0
    assert holdout["duplicate_total"] == 0
    assert holdout["duplicate_accuracy"] is None
    assert holdout["latency_ms"]["mean"] == 50.0

    assert all_metrics["total_cases"] == 5
    assert all_metrics["score_accuracy"] == 0.5
    assert all_metrics["routing_correct"] == 4
    assert all_metrics["routing_total"] == 5
    assert all_metrics["routing_accuracy"] == 0.8
    assert all_metrics["field_correct"] == 31
    assert all_metrics["field_total"] == 32
    assert all_metrics["latency_ms"]["mean"] == 30.0


def test_report_contains_required_sections_without_holdout_details() -> None:
    cases = [
        _case("a", "hot"),
        _case("b", "hot"),
        _case(
            "holdout-secret",
            "adversarial",
            holdout=True,
            label=None,
            route="opt_out",
            action="opted_out",
            status="Opted-out",
            fields=None,
        ),
    ]
    results = [
        _result("a", "hot"),
        _result("b", "hot", label="Warm", route="follow_up", action="send_follow_up"),
        _result(
            "holdout-secret",
            "adversarial",
            holdout=True,
            label=None,
            route="opt_out",
            action="opted_out",
            status="Opted-out",
            fields={},
        ),
    ]
    metrics = compute_metrics(cases, results)
    metadata = _metadata()
    metadata["total_cases"] = 3
    metadata["holdout_cases"] = 1
    report = render_report(metadata=metadata, metrics=metrics, cases=cases, results=results)
    assert "## Summary metrics" in report
    assert "confusion matrix" in report
    assert "per-class precision and recall" in report
    assert "## Field-extraction accuracy" in report
    assert "## Latency and cost" in report
    assert "## Failure analysis (development only)" in report
    assert "actual cost" in report.lower()
    assert "b" in report
    assert "holdout-secret" not in report
    assert "Duplicate handling" in report
    assert "Hot recall" in report


def test_run_case_uses_real_pipeline_in_dry_run() -> None:
    cases = {case["id"]: case for case in load_dataset()}
    case = cases["hot-01"]

    class StaticExtractor:
        model_name = "test-model"
        prompt_version = "test"

        def extract(self, message: str, context: dict[str, Any] | None = None) -> Extraction:
            return Extraction(
                service_fit=ServiceFit.IN_SCOPE,
                need_summary="ecommerce website redesign",
                budget=BudgetLevel.ADEQUATE,
                timeline=Timeline.WITHIN_1_MONTH,
                decision_maker=DecisionMaker.YES,
                company="Acme Foods",
                location="Bengaluru",
                evidence=[
                    EvidenceItem(field=EvidenceField.SERVICE_FIT, quote="ecommerce website redesign"),
                    EvidenceItem(field=EvidenceField.BUDGET, quote="Our budget is $5,000"),
                    EvidenceItem(field=EvidenceField.TIMELINE, quote="within 2 weeks"),
                    EvidenceItem(field=EvidenceField.DECISION_MAKER, quote="I am the founder"),
                    EvidenceItem(field=EvidenceField.COMPANY_LOCATION, quote="Acme Foods in Bengaluru"),
                ],
            )

    result = run_case(case, StaticExtractor())
    assert result["error"] is None
    assert result["primary"]["label"] == "Hot"
    assert result["primary"]["route"] == "book"
    assert result["primary"]["action"] == "start_booking"
    assert result["primary"]["status"] == "Follow-up Sent"
    assert result["fields"]["company"] == "Acme Foods"
    assert result["message_statuses"] == ["received", "simulated"]
    assert "sent" not in result["message_statuses"]
    assert result["lead_count"] == 1


def test_build_extractor_requires_api_key() -> None:
    with pytest.raises(SystemExit, match="GEMINI_API_KEY"):
        build_extractor("v1", api_key="")


def test_cached_extractor_keys_by_message_context_and_prompt(tmp_path: Path) -> None:
    class CountingExtractor:
        model_name = "test-model"
        prompt_version = "v1"

        def __init__(self) -> None:
            self.calls = 0

        def extract(self, message: str, context: dict[str, Any] | None = None) -> Extraction:
            self.calls += 1
            return Extraction(service_fit=ServiceFit.IN_SCOPE)

    inner = CountingExtractor()
    cached = CachedExtractor(inner, tmp_path)
    first = cached.extract("hello", {"source": "website"})
    second = cached.extract("hello", {"source": "website"})
    assert first.service_fit == second.service_fit == ServiceFit.IN_SCOPE
    assert inner.calls == 1
    assert cached.cache_hits == 1
    assert cached.cache_misses == 1
    cached.extract("hello", {"source": "instagram"})
    assert inner.calls == 2


def test_blind_dataset_loads_and_renders_aggregate_only_report() -> None:
    from eval.run import BLIND_DATASET_PATH, load_dataset, run_evaluation

    cases = load_dataset(BLIND_DATASET_PATH, strict_benchmark=False)
    assert len(cases) >= 8
    assert all(case["holdout"] is True for case in cases)

    class EchoExtractor:
        model_name = "test-model"
        prompt_version = "v2"

        def extract(self, message: str, context: dict[str, Any] | None = None) -> Extraction:
            return Extraction(service_fit=ServiceFit.UNCLEAR)

    payload, report = run_evaluation(
        cases,
        EchoExtractor(),
        prompt_version="v2",
        dataset_path=BLIND_DATASET_PATH,
        blind_mode=True,
    )
    assert payload["metadata"]["blind_mode"] is True
    assert payload["metadata"]["dataset_name"] == "eval/blind.jsonl"
    assert "Blind evaluation mode: per-case failure inspection is omitted" in report
