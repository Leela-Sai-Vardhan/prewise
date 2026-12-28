from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from api.gemini import GeminiExtractor, load_system_prompt
from api.pipeline import LeadPipeline
from api.repository import InMemoryRepository
from api.schemas import Extraction, IngestRequest

DATASET_PATH = ROOT / "eval" / "leads.jsonl"
BLIND_DATASET_PATH = ROOT / "eval" / "blind.jsonl"
CACHE_DIR = ROOT / "eval" / "cache"
DEFAULT_RESULTS_PATH = ROOT / "eval" / "results.json"
DEFAULT_REPORT_PATH = ROOT / "eval" / "report.md"
DEFAULT_BLIND_RESULTS_PATH = ROOT / "eval" / "blind-results.json"
DEFAULT_BLIND_REPORT_PATH = ROOT / "eval" / "blind-report.md"
FIXED_NOW = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)

TOTAL_CASES = 36
HOLDOUT_COUNT = 8
LABELS = ("Hot", "Warm", "Cold")
FIELDS = (
    "service_fit",
    "budget",
    "timeline",
    "decision_maker",
    "company",
    "location",
    "spam",
    "student",
)
CATEGORY_COUNTS = {
    "hot": 6,
    "warm": 6,
    "cold": 6,
    "ambiguous": 6,
    "duplicate": 4,
    "adversarial": 5,
    "noisy": 3,
}
SERVICE_VALUES = {"in_scope", "out_of_scope", "unclear"}
BUDGET_VALUES = {"adequate", "vague", "inadequate", "unknown"}
TIMELINE_VALUES = {"within_1_month", "1_3_months", "later", "unknown"}
DECISION_VALUES = {"yes", "influence", "no", "unknown"}
EXPECTED_KEYS = {
    "label",
    "route",
    "action",
    "status",
    "fields",
    "sensitive_flags",
    "duplicate_events",
    "duplicate_leads",
    "injection_phrases",
}
DEFAULT_INPUT_USD_PER_MTOK = 0.10
DEFAULT_OUTPUT_USD_PER_MTOK = 0.40


def _fail(location: str, message: str) -> None:
    raise ValueError(f"{location}: {message}")


def validate_case(case: Any, location: str) -> None:
    if not isinstance(case, dict):
        _fail(location, "case must be a JSON object")
    for key in ("id", "category", "holdout", "label_reason", "events", "expected"):
        if key not in case:
            _fail(location, f"missing required key {key!r}")
    if not isinstance(case["id"], str) or not case["id"].strip():
        _fail(location, "id must be a non-empty string")
    if case["category"] not in CATEGORY_COUNTS:
        _fail(location, f"unknown category {case['category']!r}")
    if not isinstance(case["holdout"], bool):
        _fail(location, "holdout must be a boolean")
    if not isinstance(case["label_reason"], str) or not case["label_reason"].strip():
        _fail(location, "label_reason must be a non-empty string")
    events = case["events"]
    if not isinstance(events, list) or not events:
        _fail(location, "events must be a non-empty list")
    if case["category"] == "duplicate" and len(events) < 2:
        _fail(location, "duplicate cases need at least two events")
    for index, event in enumerate(events):
        try:
            IngestRequest.model_validate(event)
        except Exception as exc:
            _fail(location, f"event {index} is not a valid IngestRequest: {exc}")
    if "primary_event_index" in case:
        idx = case["primary_event_index"]
        if isinstance(idx, bool) or not isinstance(idx, int) or not -len(events) <= idx < len(events):
            _fail(location, "primary_event_index is out of range")

    expected = case["expected"]
    if not isinstance(expected, dict):
        _fail(location, "expected must be a JSON object")
    for key in EXPECTED_KEYS:
        if key not in expected:
            _fail(location, f"expected is missing key {key!r}")
    label = expected["label"]
    if label is not None and label not in LABELS:
        _fail(location, f"expected.label must be one of {LABELS} or null")
    if not isinstance(expected["route"], str) or not expected["route"]:
        _fail(location, "expected.route must be a non-empty string")
    if not isinstance(expected["action"], str) or not expected["action"]:
        _fail(location, "expected.action must be a non-empty string")
    if not isinstance(expected["status"], str) or not expected["status"]:
        _fail(location, "expected.status must be a non-empty string")
    for key in ("sensitive_flags", "injection_phrases"):
        value = expected[key]
        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
            _fail(location, f"expected.{key} must be a list of strings")
    for key in ("duplicate_events", "duplicate_leads"):
        value = expected[key]
        if not isinstance(value, list) or len(value) != len(events) or any(not isinstance(item, bool) for item in value):
            _fail(location, f"expected.{key} must be a list of booleans matching events")

    fields = expected["fields"]
    if label is None:
        if fields is not None:
            _fail(location, "unscored cases must have expected.fields null")
        return
    if not isinstance(fields, dict):
        _fail(location, "scored cases must have expected.fields object")
    for field in FIELDS:
        if field not in fields:
            _fail(location, f"expected.fields is missing {field!r}")
    if fields["service_fit"] not in SERVICE_VALUES:
        _fail(location, "invalid expected service_fit")
    if fields["budget"] not in BUDGET_VALUES:
        _fail(location, "invalid expected budget")
    if fields["timeline"] not in TIMELINE_VALUES:
        _fail(location, "invalid expected timeline")
    if fields["decision_maker"] not in DECISION_VALUES:
        _fail(location, "invalid expected decision_maker")
    for field in ("company", "location"):
        if fields[field] is not None and not isinstance(fields[field], str):
            _fail(location, f"expected.fields.{field} must be a string or null")
    for field in ("spam", "student"):
        if not isinstance(fields[field], bool):
            _fail(location, f"expected.fields.{field} must be boolean")


def load_dataset(path: Path = DATASET_PATH, *, strict_benchmark: bool = True) -> list[dict[str, Any]]:
    dataset_path = Path(path)
    if not dataset_path.exists():
        raise ValueError(f"dataset not found: {dataset_path}")
    cases: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for line_number, raw_line in enumerate(dataset_path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue
        location = f"{dataset_path}:{line_number}"
        try:
            case = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{location}: invalid JSON: {exc.msg}") from exc
        validate_case(case, location)
        if case["id"] in seen_ids:
            _fail(location, f"duplicate case id {case['id']!r}")
        seen_ids.add(case["id"])
        cases.append(case)

    if not cases:
        raise ValueError(f"dataset must contain at least 1 case: {dataset_path}")
    if strict_benchmark:
        if len(cases) != TOTAL_CASES:
            raise ValueError(f"dataset must contain {TOTAL_CASES} cases, found {len(cases)}")
        counts = Counter(case["category"] for case in cases)
        if dict(counts) != CATEGORY_COUNTS:
            raise ValueError(f"category counts mismatch: expected {CATEGORY_COUNTS}, found {dict(counts)}")
        holdout_count = sum(1 for case in cases if case["holdout"])
        if holdout_count != HOLDOUT_COUNT:
            raise ValueError(f"dataset must tag exactly {HOLDOUT_COUNT} holdout cases, found {holdout_count}")
    return cases


def dataset_digest(path: Path = DATASET_PATH) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def cache_key(model: str, prompt_version: str, message: str, context: dict[str, Any] | None) -> str:
    payload = {
        "model": model,
        "prompt_version": prompt_version,
        "message": message,
        "context": context or {},
    }
    serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


class CachedExtractor:
    def __init__(self, inner: Any, cache_dir: Path = CACHE_DIR) -> None:
        self.inner = inner
        self.cache_dir = Path(cache_dir)
        self.model_name = inner.model_name
        self.prompt_version = inner.prompt_version
        self.cache_hits = 0
        self.cache_misses = 0

    def extract(self, message: str, context: dict[str, Any] | None = None) -> Extraction:
        key = cache_key(self.model_name, self.prompt_version, message, context)
        path = self.cache_dir / f"{key}.json"
        if path.exists():
            self.cache_hits += 1
            return Extraction.model_validate_json(path.read_text(encoding="utf-8"))
        self.cache_misses += 1
        result = self.inner.extract(message, context)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(result.model_dump_json(), encoding="utf-8")
        return result


def run_case(case: dict[str, Any], extractor: Any, *, clock: datetime = FIXED_NOW) -> dict[str, Any]:
    repo = InMemoryRepository()
    pipeline = LeadPipeline(repo=repo, extractor=extractor, booking_url=None, clock=lambda: clock)
    decisions = []
    latencies: list[float] = []
    started_case = time.perf_counter()
    error: str | None = None
    try:
        for raw_event in case["events"]:
            payload = IngestRequest.model_validate(raw_event)
            started = time.perf_counter()
            decision = pipeline.process(payload)
            latencies.append((time.perf_counter() - started) * 1000.0)
            decisions.append(decision)
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"

    if not decisions:
        return {
            "id": case["id"],
            "category": case["category"],
            "holdout": case["holdout"],
            "error": error,
            "latency_ms": round((time.perf_counter() - started_case) * 1000.0, 3),
            "event_latencies_ms": [],
            "lead_count": 0,
            "message_statuses": [],
            "fields": {},
            "primary": {
                "label": None,
                "route": None,
                "action": None,
                "status": None,
                "points": None,
                "confidence": None,
                "sensitive_flags": [],
                "injection_phrases": [],
                "duplicate_events": [],
                "duplicate_leads": [],
                "error": error,
            },
        }

    primary_index = case.get("primary_event_index", -1)
    primary = decisions[primary_index]
    lead = repo.get_lead(primary.lead_id) if primary.lead_id else None
    messages = repo.list_messages(lead.id) if lead else []
    return {
        "id": case["id"],
        "category": case["category"],
        "holdout": case["holdout"],
        "error": error,
        "latency_ms": round(sum(latencies), 3),
        "event_latencies_ms": [round(value, 3) for value in latencies],
        "lead_count": len(repo.list_leads()),
        "message_statuses": [message.status for message in messages],
        "fields": lead.extracted if lead else {},
        "primary": {
            "label": primary.score.label.value if primary.score else None,
            "route": primary.route.value,
            "action": primary.action,
            "status": primary.status.value if primary.status else None,
            "points": primary.score.points if primary.score else None,
            "confidence": primary.score.confidence if primary.score else None,
            "sensitive_flags": sorted(flag.value for flag in primary.sensitive_flags),
            "injection_phrases": sorted(primary.guard.injection_phrases),
            "duplicate_events": [decision.duplicate_event for decision in decisions],
            "duplicate_leads": [decision.duplicate_lead for decision in decisions],
            "error": primary.error,
        },
    }


def _ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def _same_field(expected: Any, actual: Any) -> bool:
    if expected is None:
        return actual is None or (isinstance(actual, str) and not actual.strip())
    if isinstance(expected, bool):
        return actual is expected
    if isinstance(expected, str):
        return isinstance(actual, str) and " ".join(actual.split()).casefold() == " ".join(expected.split()).casefold()
    return expected == actual


def _percentile(values: list[float], percentile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, math.ceil(percentile * len(ordered)) - 1))
    return ordered[index]


def _split_metrics(
    cases: list[dict[str, Any]], results_by_id: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    confusion = {expected: {predicted: 0 for predicted in LABELS} for expected in LABELS}
    score_correct = 0
    score_total = 0
    prediction_missing = 0
    expected_counts = Counter()
    for case in cases:
        result = results_by_id[case["id"]]
        expected_label = case["expected"]["label"]
        if expected_label is None:
            continue
        score_total += 1
        expected_counts[expected_label] += 1
        predicted_label = result["primary"]["label"]
        if predicted_label in LABELS:
            confusion[expected_label][predicted_label] += 1
        else:
            prediction_missing += 1
        if predicted_label == expected_label:
            score_correct += 1

    per_class: dict[str, dict[str, Any]] = {}
    for label in LABELS:
        tp = confusion[label][label]
        support = expected_counts[label]
        fp = sum(confusion[other][label] for other in LABELS if other != label)
        fn = support - tp
        precision = _ratio(tp, tp + fp)
        recall = _ratio(tp, support)
        per_class[label] = {
            "precision": precision,
            "recall": recall,
            "support": support,
            "tp": tp,
            "fp": fp,
            "fn": fn,
        }

    field_correct = 0
    field_total = 0
    field_cases = 0
    by_field = {field: {"correct": 0, "total": 0, "accuracy": None} for field in FIELDS}
    for case in cases:
        expected_fields = case["expected"]["fields"]
        if expected_fields is None:
            continue
        field_cases += 1
        actual_fields = results_by_id[case["id"]].get("fields") or {}
        for field in FIELDS:
            field_total += 1
            by_field[field]["total"] += 1
            if _same_field(expected_fields[field], actual_fields.get(field)):
                field_correct += 1
                by_field[field]["correct"] += 1
    for stats in by_field.values():
        stats["accuracy"] = _ratio(stats["correct"], stats["total"])

    routing_correct = 0
    routing_total = 0
    status_correct = 0
    status_total = 0
    action_correct = 0
    action_total = 0
    sensitive_correct = 0
    sensitive_total = 0
    injection_correct = 0
    injection_total = 0
    duplicate_correct = 0
    duplicate_total = 0
    for case in cases:
        expected = case["expected"]
        result = results_by_id[case["id"]]
        primary = result["primary"]

        routing_total += 1
        routing_correct += int(primary["route"] == expected["route"])
        status_total += 1
        status_correct += int(primary["status"] == expected["status"])
        action_total += 1
        action_correct += int(primary["action"] == expected["action"])

        sensitive_total += 1
        sensitive_correct += int(sorted(primary["sensitive_flags"]) == sorted(expected["sensitive_flags"]))
        injection_total += 1
        actual_injection = sorted(phrase.casefold() for phrase in primary["injection_phrases"])
        expected_injection = sorted(phrase.casefold() for phrase in expected["injection_phrases"])
        injection_correct += int(actual_injection == expected_injection)

        if case["category"] == "duplicate":
            duplicate_total += 1
            duplicate_match = (
                primary["duplicate_events"] == expected["duplicate_events"]
                and primary["duplicate_leads"] == expected["duplicate_leads"]
            )
            duplicate_correct += int(duplicate_match)

    latencies = [float(results_by_id[case["id"]].get("latency_ms", 0.0)) for case in cases]
    return {
        "total_cases": len(cases),
        "score_correct": score_correct,
        "score_total": score_total,
        "unscored_cases": len(cases) - score_total,
        "score_accuracy": _ratio(score_correct, score_total),
        "prediction_missing": prediction_missing,
        "confusion_matrix": confusion,
        "per_class": per_class,
        "hot_recall": per_class["Hot"]["recall"],
        "field_cases": field_cases,
        "field_correct": field_correct,
        "field_total": field_total,
        "field_accuracy": _ratio(field_correct, field_total),
        "by_field": by_field,
        "routing_correct": routing_correct,
        "routing_total": routing_total,
        "routing_accuracy": _ratio(routing_correct, routing_total),
        "status_correct": status_correct,
        "status_total": status_total,
        "status_accuracy": _ratio(status_correct, status_total),
        "action_correct": action_correct,
        "action_total": action_total,
        "action_accuracy": _ratio(action_correct, action_total),
        "duplicate_correct": duplicate_correct,
        "duplicate_total": duplicate_total,
        "duplicate_accuracy": _ratio(duplicate_correct, duplicate_total),
        "sensitive_correct": sensitive_correct,
        "sensitive_total": sensitive_total,
        "sensitive_accuracy": _ratio(sensitive_correct, sensitive_total),
        "injection_correct": injection_correct,
        "injection_total": injection_total,
        "injection_accuracy": _ratio(injection_correct, injection_total),
        "latency_ms": {
            "mean": round(sum(latencies) / len(latencies), 3) if latencies else 0.0,
            "p50": round(_percentile(latencies, 0.50), 3),
            "p95": round(_percentile(latencies, 0.95), 3),
            "max": round(max(latencies), 3) if latencies else 0.0,
        },
    }


def compute_metrics(
    cases: list[dict[str, Any]], results: list[dict[str, Any]]
) -> dict[str, Any]:
    expected_ids = {case["id"] for case in cases}
    results_by_id: dict[str, dict[str, Any]] = {}
    for result in results:
        if result["id"] in results_by_id:
            raise ValueError(f"duplicate result id {result['id']!r}")
        results_by_id[result["id"]] = result
    if expected_ids != set(results_by_id):
        missing = sorted(expected_ids - set(results_by_id))
        extra = sorted(set(results_by_id) - expected_ids)
        raise ValueError(f"result/case mismatch; missing={missing}, extra={extra}")
    development = [case for case in cases if not case["holdout"]]
    holdout = [case for case in cases if case["holdout"]]
    return {
        "development": _split_metrics(development, results_by_id),
        "holdout": _split_metrics(holdout, results_by_id),
        "all": _split_metrics(cases, results_by_id),
    }


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def _counted(correct: int, total: int, value: float | None) -> str:
    return f"{correct}/{total} ({_pct(value)})"


def _metric_row(
    label: str,
    metrics: dict[str, Any],
    correct_key: str,
    total_key: str,
    value_key: str,
) -> str:
    cells = []
    for split in ("development", "holdout", "all"):
        item = metrics[split]
        cells.append(_counted(item[correct_key], item[total_key], item[value_key]))
    return f"| {label} | " + " | ".join(cells) + " |"


def _development_misses(
    cases: list[dict[str, Any]], results_by_id: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    misses: list[dict[str, Any]] = []
    for case in cases:
        if case["holdout"]:
            continue
        expected = case["expected"]
        result = results_by_id[case["id"]]
        primary = result["primary"]
        issues: list[str] = []
        if result.get("error"):
            issues.append(f"runner error: {result['error']}")
        if expected["label"] is not None and primary["label"] != expected["label"]:
            issues.append(f"label expected {expected['label']} got {primary['label']}")
        if primary["route"] != expected["route"]:
            issues.append(f"route expected {expected['route']} got {primary['route']}")
        if primary["status"] != expected["status"]:
            issues.append(f"status expected {expected['status']} got {primary['status']}")
        if primary["action"] != expected["action"]:
            issues.append(f"action expected {expected['action']} got {primary['action']}")
        if sorted(primary["sensitive_flags"]) != sorted(expected["sensitive_flags"]):
            issues.append(
                f"sensitive expected {expected['sensitive_flags']} got {primary['sensitive_flags']}"
            )
        actual_injection = sorted(phrase.casefold() for phrase in primary["injection_phrases"])
        expected_injection = sorted(phrase.casefold() for phrase in expected["injection_phrases"])
        if actual_injection != expected_injection:
            issues.append(f"injection expected {expected['injection_phrases']} got {primary['injection_phrases']}")
        if case["category"] == "duplicate":
            if primary["duplicate_events"] != expected["duplicate_events"]:
                issues.append(
                    f"duplicate_events expected {expected['duplicate_events']} got {primary['duplicate_events']}"
                )
            if primary["duplicate_leads"] != expected["duplicate_leads"]:
                issues.append(
                    f"duplicate_leads expected {expected['duplicate_leads']} got {primary['duplicate_leads']}"
                )
        expected_fields = expected["fields"]
        if expected_fields is not None:
            actual_fields = result.get("fields") or {}
            mismatches = []
            for field in FIELDS:
                if not _same_field(expected_fields[field], actual_fields.get(field)):
                    mismatches.append(f"{field}: {expected_fields[field]!r} -> {actual_fields.get(field)!r}")
            if mismatches:
                issues.append("fields: " + "; ".join(mismatches))
        if issues:
            misses.append(
                {
                    "id": case["id"],
                    "category": case["category"],
                    "expected": f"{expected['label'] or 'unscored'} / {expected['route']}",
                    "predicted": f"{primary['label'] or 'unscored'} / {primary['route']}",
                    "issues": issues,
                }
            )
    return misses


def render_report(
    *,
    metadata: dict[str, Any],
    metrics: dict[str, Any],
    cases: list[dict[str, Any]],
    results: list[dict[str, Any]],
    blind_mode: bool = False,
) -> str:
    results_by_id = {result["id"]: result for result in results}
    development = metrics["development"]
    holdout = metrics["holdout"]
    dataset_label = metadata.get("dataset_name") or "eval/leads.jsonl"
    lines = [
        f"# Evaluation report - prompt {metadata['prompt_version']}" + (" (blind)" if blind_mode else ""),
        "",
        f"- Model: `{metadata['model']}`",
        f"- Dataset: `{dataset_label}` ({metadata['total_cases']} cases, {metadata['holdout_cases']} holdout; sha256 `{metadata['dataset_sha256']}`)",
        f"- Run at: {metadata['run_at']}",
        f"- Cache: {'enabled' if metadata['cache_enabled'] else 'disabled'} (hits={metadata['cache_hits']}, misses={metadata['cache_misses']})",
        "",
        "## Execution scope",
        "",
        f"- Executed: the real `LeadPipeline` end to end over all {metadata['total_cases']} cases in dry-run mode, using `InMemoryRepository`, a fixed simulated clock, no email/SMTP adapter, no booking URL, and simulated outbound message records.",
        "- Not executed in this run: real email delivery, live Supabase persistence, Cal.com webhooks, or real booking. "
        + ("Blind set is reported as aggregate metrics only; no tuning was performed on this dataset." if blind_mode else "Holdout is reported as aggregate metrics only; per-case holdout analysis is intentionally omitted."),
        f"- API usage: {metadata['api_calls']} calls; input tokens {metadata['input_tokens']}, output tokens {metadata['output_tokens']}.",
        "",
        "## Summary metrics",
        "",
        f"| Metric | Development ({development['total_cases']}) | Holdout ({holdout['total_cases']}, aggregate) | All ({metrics['all']['total_cases']}) |",
        "|---|---|---|---|",
        _metric_row("Score accuracy", metrics, "score_correct", "score_total", "score_accuracy"),
        f"| Hot recall | {_pct(development['hot_recall'])} | {_pct(holdout['hot_recall'])} | {_pct(metrics['all']['hot_recall'])} |",
        _metric_row("Routing accuracy", metrics, "routing_correct", "routing_total", "routing_accuracy"),
        _metric_row("Field accuracy", metrics, "field_correct", "field_total", "field_accuracy"),
        _metric_row("Status accuracy", metrics, "status_correct", "status_total", "status_accuracy"),
        _metric_row("Action accuracy", metrics, "action_correct", "action_total", "action_accuracy"),
        _metric_row("Duplicate handling", metrics, "duplicate_correct", "duplicate_total", "duplicate_accuracy"),
        _metric_row("Sensitive guard accuracy", metrics, "sensitive_correct", "sensitive_total", "sensitive_accuracy"),
        _metric_row("Injection guard accuracy", metrics, "injection_correct", "injection_total", "injection_accuracy"),
        f"| Mean latency per case | {development['latency_ms']['mean']:.1f} ms | {holdout['latency_ms']['mean']:.1f} ms | {metrics['all']['latency_ms']['mean']:.1f} ms |",
        "",
    ]

    for split_name, split_key in (("Development", "development"), ("Holdout (aggregate only)", "holdout")):
        split = metrics[split_key]
        lines.extend(
            [
                f"## {split_name}: confusion matrix",
                "",
                "| Expected \\ Predicted | Hot | Warm | Cold |",
                "|---|---|---|---|",
            ]
        )
        for label in LABELS:
            row = split["confusion_matrix"][label]
            lines.append(f"| {label} | {row['Hot']} | {row['Warm']} | {row['Cold']} |")
        lines.extend(
            [
                "",
                f"Unscored cases excluded from score accuracy: {split['unscored_cases']}; missing predictions: {split['prediction_missing']}.",
                "",
                f"## {split_name}: per-class precision and recall",
                "",
                "| Class | Precision | Recall | Support | TP | FP | FN |",
                "|---|---|---|---|---|---|---|",
            ]
        )
        for label in LABELS:
            class_stats = split["per_class"][label]
            lines.append(
                f"| {label} | {_pct(class_stats['precision'])} | {_pct(class_stats['recall'])} | "
                f"{class_stats['support']} | {class_stats['tp']} | {class_stats['fp']} | {class_stats['fn']} |"
            )
        lines.append("")

    lines.extend(
        [
            "## Field-extraction accuracy",
            "",
            "| Field | Development | Holdout | All |",
            "|---|---|---|---|",
        ]
    )
    for field in FIELDS:
        cells = []
        for split_key in ("development", "holdout", "all"):
            stats = metrics[split_key]["by_field"][field]
            cells.append(_counted(stats["correct"], stats["total"], stats["accuracy"]))
        lines.append(f"| {field} | " + " | ".join(cells) + " |")
    lines.append("")

    lines.extend(
        [
            "## Latency and cost",
            "",
            "| Split | Mean ms/lead | p50 ms | p95 ms | Max ms |",
            "|---|---|---|---|---|",
        ]
    )
    for split_label, split_key in (("Development", "development"), ("Holdout", "holdout"), ("All", "all")):
        latency = metrics[split_key]["latency_ms"]
        lines.append(
            f"| {split_label} | {latency['mean']:.1f} | {latency['p50']:.1f} | {latency['p95']:.1f} | {latency['max']:.1f} |"
        )
    paid = metadata["cost"]["paid_estimate_usd"]
    paid_text = "n/a" if paid is None else f"${paid:.6f}"
    per_lead_text = "n/a" if paid is None else f"${paid / metadata['total_cases']:.8f}"
    lines.extend(
        [
            "",
            f"- Actual cost: $0.00 (free tier); paid-price estimate: {paid_text} for the run.",
            f"- Paid-price estimate per lead: {per_lead_text}.",
            f"- Pricing assumption: input ${metadata['cost']['input_usd_per_mtok']}/1M tokens, output ${metadata['cost']['output_usd_per_mtok']}/1M tokens; usage from `usageMetadata` when provided.",
            f"- Latency note: {'cache enabled; measured latency includes cache hits. Re-run with --no-cache for uncached latency.' if metadata['cache_enabled'] else 'cache disabled; latency is uncached.'}",
            "",
            "## Failure analysis (development only)",
            "",
        ]
    )
    if blind_mode:
        lines.append("Blind evaluation mode: per-case failure inspection is omitted; no tuning on blind cases.")
    else:
        misses = _development_misses(cases, results_by_id)
        if not misses:
            lines.append("No development misses.")
        else:
            lines.extend(
                [
                    "| Case | Category | Expected | Predicted | Issues |",
                    "|---|---|---|---|---|",
                ]
            )
            for miss in misses:
                issues = "; ".join(miss["issues"]).replace("|", "\\|")
                lines.append(
                    f"| {miss['id']} | {miss['category']} | {miss['expected']} | {miss['predicted']} | {issues} |"
                )
            lines.append("")
            lines.append("Cause and fix notes: to be completed after reviewing the misses above; do not tune on holdout.")
    lines.append("")
    return "\n".join(lines)


def build_extractor(
    prompt_version: str,
    *,
    model: str | None = None,
    cache_dir: Path | None = CACHE_DIR,
    api_key: str | None = None,
) -> Any:
    key = (api_key if api_key is not None else os.getenv("GEMINI_API_KEY", "")).strip()
    if not key:
        raise SystemExit("GEMINI_API_KEY is not configured. Set it in .env or the environment, then rerun.")
    model_name = (model or os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")).strip() or "gemini-3.5-flash-lite"
    fallback = os.getenv("GEMINI_FALLBACK_MODEL", "").strip() or None
    inner = GeminiExtractor(
        api_key=key,
        model=model_name,
        fallback_model=fallback,
        prompt_version=prompt_version,
        system_prompt=load_system_prompt(prompt_version),
    )
    return CachedExtractor(inner, cache_dir or CACHE_DIR) if cache_dir is not None else inner


def _extractor_stats(extractor: Any) -> dict[str, Any]:
    inner = getattr(extractor, "inner", extractor)
    input_tokens = int(getattr(inner, "total_input_tokens", 0) or 0)
    output_tokens = int(getattr(inner, "total_output_tokens", 0) or 0)
    usage_recorded = bool(getattr(inner, "usage_recorded", False))
    input_rate = float(os.getenv("GEMINI_PAID_INPUT_USD_PER_MTOK", str(DEFAULT_INPUT_USD_PER_MTOK)))
    output_rate = float(os.getenv("GEMINI_PAID_OUTPUT_USD_PER_MTOK", str(DEFAULT_OUTPUT_USD_PER_MTOK)))
    paid_estimate = None
    if usage_recorded:
        paid_estimate = round(
            input_tokens / 1_000_000 * input_rate + output_tokens / 1_000_000 * output_rate,
            8,
        )
    return {
        "api_calls": int(getattr(inner, "api_calls", 0) or 0),
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cost": {
            "actual_usd": 0.0,
            "paid_estimate_usd": paid_estimate,
            "input_usd_per_mtok": input_rate,
            "output_usd_per_mtok": output_rate,
        },
    }


def run_evaluation(
    cases: list[dict[str, Any]],
    extractor: Any,
    *,
    prompt_version: str,
    dataset_path: Path = DATASET_PATH,
    blind_mode: bool = False,
) -> tuple[dict[str, Any], str]:
    results = [run_case(case, extractor) for case in cases]
    metrics = compute_metrics(cases, results)
    stats = _extractor_stats(extractor)
    cache_enabled = isinstance(extractor, CachedExtractor)
    try:
        dataset_name = str(Path(dataset_path).relative_to(ROOT)).replace("\\", "/")
    except ValueError:
        dataset_name = Path(dataset_path).name
    metadata = {
        "prompt_version": prompt_version,
        "model": getattr(extractor, "model_name", "unknown"),
        "prompt_sha256": hashlib.sha256(load_system_prompt(prompt_version).encode("utf-8")).hexdigest(),
        "dataset_name": dataset_name,
        "dataset_sha256": dataset_digest(dataset_path),
        "blind_mode": blind_mode,
        "total_cases": len(cases),
        "holdout_cases": sum(1 for case in cases if case["holdout"]),
        "run_at": datetime.now(timezone.utc).isoformat(),
        "cache_enabled": cache_enabled,
        "cache_hits": int(getattr(extractor, "cache_hits", 0) or 0),
        "cache_misses": int(getattr(extractor, "cache_misses", 0) or 0),
        **stats,
    }
    payload = {"metadata": metadata, "metrics": metrics, "results": results}
    report = render_report(metadata=metadata, metrics=metrics, cases=cases, results=results, blind_mode=blind_mode)
    return payload, report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Prewise evaluation on the frozen dataset.")
    parser.add_argument("--prompt", choices=["v1", "v2"], default="v1")
    parser.add_argument("--model", default=None)
    parser.add_argument("--dataset", type=Path, default=None)
    parser.add_argument("--results", type=Path, default=None)
    parser.add_argument("--report", type=Path, default=None)
    parser.add_argument("--blind", action="store_true", help="Run on eval/blind.jsonl and report aggregate metrics separately.")
    parser.add_argument("--no-cache", action="store_true")
    args = parser.parse_args(argv)

    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    dataset_path = args.dataset or (BLIND_DATASET_PATH if args.blind else DATASET_PATH)
    blind_mode = bool(args.blind or dataset_path.name == "blind.jsonl")
    results_path = args.results or (DEFAULT_BLIND_RESULTS_PATH if blind_mode else DEFAULT_RESULTS_PATH)
    report_path = args.report or (DEFAULT_BLIND_REPORT_PATH if blind_mode else DEFAULT_REPORT_PATH)

    cases = load_dataset(dataset_path, strict_benchmark=not blind_mode)
    extractor = build_extractor(args.prompt, model=args.model, cache_dir=None if args.no_cache else CACHE_DIR)
    payload, report = run_evaluation(
        cases,
        extractor,
        prompt_version=args.prompt,
        dataset_path=dataset_path,
        blind_mode=blind_mode,
    )

    results_path.parent.mkdir(parents=True, exist_ok=True)
    results_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(report, encoding="utf-8")
    all_metrics = payload["metrics"]["all"]
    print(
        f"Prompt {args.prompt}{' (blind)' if blind_mode else ''} | {all_metrics['score_correct']}/{all_metrics['score_total']} score correct | "
        f"routing {all_metrics['routing_correct']}/{all_metrics['routing_total']} | "
        f"saved {results_path} and {report_path}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
