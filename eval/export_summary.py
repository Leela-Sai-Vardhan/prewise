from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DATASET_PATH = ROOT / "eval" / "leads.jsonl"
RESULTS = {"v1": ROOT / "eval" / "results.json", "v2": ROOT / "eval" / "v2-results.json"}
OUTPUT_PATH = ROOT / "web" / "data" / "evaluation.json"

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
COMPARED_METRICS = (
    ("score_accuracy", "Score accuracy"),
    ("hot_recall", "Hot recall"),
    ("field_accuracy", "Field accuracy"),
    ("routing_accuracy", "Routing accuracy"),
    ("action_accuracy", "Action accuracy"),
    ("status_accuracy", "Status accuracy"),
    ("duplicate_accuracy", "Duplicate handling"),
    ("sensitive_accuracy", "Sensitive guard accuracy"),
    ("injection_accuracy", "Injection guard accuracy"),
)
NOTES = [
    "Dataset is synthetic and frozen before the first model run; 8 of 36 cases are holdout.",
    "Holdout appears as aggregate metrics only; per-case holdout analysis is intentionally excluded.",
    "The harness runs the real LeadPipeline in dry-run mode (InMemoryRepository, simulated clock, no SMTP, no booking URL).",
    "Cost figures are paid-price estimates at $0.10 / 1M input tokens and $0.40 / 1M output tokens; the live run used the free tier.",
]


def _load_dataset() -> list[dict[str, Any]]:
    cases = []
    with DATASET_PATH.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                cases.append(json.loads(line))
    return cases


def _result_map(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {case["id"]: case for case in report["results"]}


def _same_field(expected: Any, actual: Any) -> bool:
    if expected is None:
        return actual is None or (isinstance(actual, str) and not actual.strip())
    if isinstance(expected, bool):
        return actual is expected
    if isinstance(expected, str):
        return isinstance(actual, str) and " ".join(actual.split()).casefold() == " ".join(expected.split()).casefold()
    return expected == actual


def _issues(case: dict[str, Any], result: dict[str, Any]) -> list[dict[str, Any]]:
    expected = case["expected"]
    primary = result["primary"]
    issues: list[dict[str, Any]] = []
    if result.get("error"):
        issues.append({"type": "error", "expected": None, "actual": result["error"]})
    if expected["label"] != primary["label"]:
        issues.append({"type": "score", "expected": expected["label"], "actual": primary["label"]})
    if expected["route"] != primary["route"]:
        issues.append({"type": "route", "expected": expected["route"], "actual": primary["route"]})
    if expected["action"] != primary["action"]:
        issues.append({"type": "action", "expected": expected["action"], "actual": primary["action"]})
    if expected["status"] != primary["status"]:
        issues.append({"type": "status", "expected": expected["status"], "actual": primary["status"]})
    if expected["fields"]:
        actual_fields = result.get("fields") or {}
        for field in FIELDS:
            if not _same_field(expected["fields"].get(field), actual_fields.get(field)):
                issues.append(
                    {
                        "type": "field",
                        "field": field,
                        "expected": expected["fields"].get(field),
                        "actual": actual_fields.get(field),
                    }
                )
    if sorted(primary["sensitive_flags"]) != sorted(expected["sensitive_flags"]):
        issues.append(
            {
                "type": "sensitive",
                "expected": sorted(expected["sensitive_flags"]),
                "actual": sorted(primary["sensitive_flags"]),
            }
        )
    actual_injection = sorted(phrase.casefold() for phrase in primary["injection_phrases"])
    expected_injection = sorted(phrase.casefold() for phrase in expected["injection_phrases"])
    if actual_injection != expected_injection:
        issues.append({"type": "injection", "expected": expected_injection, "actual": actual_injection})
    if case["category"] == "duplicate" and (
        primary["duplicate_events"] != expected["duplicate_events"]
        or primary["duplicate_leads"] != expected["duplicate_leads"]
    ):
        issues.append(
            {
                "type": "duplicate",
                "expected": {
                    "events": expected["duplicate_events"],
                    "leads": expected["duplicate_leads"],
                },
                "actual": {"events": primary["duplicate_events"], "leads": primary["duplicate_leads"]},
            }
        )
    return issues


def _development_failures(cases: list[dict[str, Any]], report: dict[str, Any]) -> list[dict[str, Any]]:
    results = _result_map(report)
    failures = []
    for case in cases:
        if case["holdout"]:
            continue
        result = results[case["id"]]
        issues = _issues(case, result)
        if not issues:
            continue
        failures.append(
            {
                "id": case["id"],
                "category": case["category"],
                "label_reason": case.get("label_reason", ""),
                "issues": issues,
                "predicted": {
                    "label": result["primary"]["label"],
                    "route": result["primary"]["route"],
                    "action": result["primary"]["action"],
                    "status": result["primary"]["status"],
                    "points": result["primary"]["points"],
                    "confidence": result["primary"]["confidence"],
                },
                "latency_ms": result.get("latency_ms"),
            }
        )
    return failures


def _prompt_entry(report: dict[str, Any], cases: list[dict[str, Any]]) -> dict[str, Any]:
    metadata = report["metadata"]
    return {
        "version": metadata["prompt_version"],
        "model": metadata["model"],
        "prompt_sha256": metadata.get("prompt_sha256"),
        "run_at": metadata.get("run_at"),
        "usage": {
            "api_calls": metadata.get("api_calls"),
            "input_tokens": metadata.get("input_tokens"),
            "output_tokens": metadata.get("output_tokens"),
            "cache_hits": metadata.get("cache_hits"),
            "cache_misses": metadata.get("cache_misses"),
            "cost": metadata.get("cost"),
        },
        "development": report["metrics"]["development"],
        "holdout": report["metrics"]["holdout"],
        "all": report["metrics"]["all"],
        "failures": _development_failures(cases, report),
    }


def _metric_cell(split: dict[str, Any], key: str) -> dict[str, Any]:
    if key == "hot_recall":
        hot = split["per_class"]["Hot"]
        return {"correct": hot["tp"], "total": hot["support"], "rate": split["hot_recall"]}
    stem = key.removesuffix("_accuracy")
    return {
        "correct": split[f"{stem}_correct"],
        "total": split[f"{stem}_total"],
        "rate": split[key],
    }


def _comparison(prompts: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for key, label in COMPARED_METRICS:
        v1 = _metric_cell(prompts["v1"]["development"], key)
        v2 = _metric_cell(prompts["v2"]["development"], key)
        rows.append(
            {
                "key": key,
                "label": label,
                "v1": v1,
                "v2": v2,
                "delta": round(v2["rate"] - v1["rate"], 4)
                if v1["rate"] is not None and v2["rate"] is not None
                else None,
            }
        )
    return rows


def build_summary() -> dict[str, Any]:
    cases = _load_dataset()
    reports = {version: json.loads(path.read_text(encoding="utf-8")) for version, path in RESULTS.items()}
    dataset_sha = reports["v2"]["metadata"].get("dataset_sha256")
    dev_cases = [case for case in cases if not case["holdout"]]
    holdout_cases = [case for case in cases if case["holdout"]]
    category_counts: dict[str, int] = {}
    for case in cases:
        category_counts[case["category"]] = category_counts.get(case["category"], 0) + 1
    prompts = {version: _prompt_entry(report, cases) for version, report in reports.items()}
    return {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "dataset": {
            "path": "eval/leads.jsonl",
            "sha256": dataset_sha,
            "total_cases": len(cases),
            "development_cases": len(dev_cases),
            "holdout_cases": len(holdout_cases),
            "category_counts": dict(sorted(category_counts.items())),
        },
        "prompts": prompts,
        "comparison": _comparison(prompts),
        "holdout_policy": "Holdout is reported as aggregate metrics only; per-case holdout rows are excluded from this summary.",
        "notes": NOTES,
    }


def main() -> Path:
    summary = build_summary()
    serialized = json.dumps(summary, indent=2, ensure_ascii=False) + "\n"
    cases = _load_dataset()
    holdout_ids = [case["id"] for case in cases if case["holdout"]]
    leaked = [case_id for case_id in holdout_ids if f'"{case_id}"' in serialized]
    if leaked:
        raise SystemExit(f"holdout case data leaked into summary: {leaked}")
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(serialized, encoding="utf-8")
    print(f"wrote {OUTPUT_PATH.relative_to(ROOT)} ({len(serialized):,} bytes)")
    return OUTPUT_PATH


if __name__ == "__main__":
    main()
