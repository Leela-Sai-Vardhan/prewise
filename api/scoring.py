from __future__ import annotations

from typing import Any

from api.schemas import (
    BudgetLevel,
    DecisionMaker,
    EvidenceField,
    EvidenceItem,
    Extraction,
    ScoreLabel,
    ScoreResult,
    ServiceFit,
    Timeline,
)

SERVICE_FIT_POINTS = {ServiceFit.IN_SCOPE: 25, ServiceFit.OUT_OF_SCOPE: 0, ServiceFit.UNCLEAR: 0}
BUDGET_POINTS = {
    BudgetLevel.ADEQUATE: 25,
    BudgetLevel.VAGUE: 10,
    BudgetLevel.INADEQUATE: 0,
    BudgetLevel.UNKNOWN: 0,
}
TIMELINE_POINTS = {
    Timeline.WITHIN_1_MONTH: 25,
    Timeline.ONE_TO_3_MONTHS: 15,
    Timeline.LATER: 5,
    Timeline.UNKNOWN: 0,
}
DECISION_MAKER_POINTS = {
    DecisionMaker.YES: 15,
    DecisionMaker.INFLUENCE: 15,
    DecisionMaker.NO: 0,
    DecisionMaker.UNKNOWN: 0,
}


def _normalize_quote(text: str) -> str:
    return " ".join(text.split()).casefold()


def validate_extraction(extraction: Extraction, message: str) -> Extraction:
    normalized_message = _normalize_quote(message)
    valid_evidence: list[EvidenceItem] = []
    fields_with_evidence: set[EvidenceField] = set()
    for item in extraction.evidence:
        quote = _normalize_quote(item.quote)
        if quote and quote in normalized_message:
            valid_evidence.append(item)
            fields_with_evidence.add(item.field)

    updates: dict[str, Any] = {}
    if EvidenceField.SERVICE_FIT not in fields_with_evidence:
        updates["service_fit"] = ServiceFit.UNCLEAR
    if EvidenceField.BUDGET not in fields_with_evidence:
        updates["budget"] = BudgetLevel.UNKNOWN
    if EvidenceField.TIMELINE not in fields_with_evidence:
        updates["timeline"] = Timeline.UNKNOWN
    if EvidenceField.DECISION_MAKER not in fields_with_evidence:
        updates["decision_maker"] = DecisionMaker.UNKNOWN
    if EvidenceField.COMPANY_LOCATION not in fields_with_evidence:
        updates["company"] = None
        updates["location"] = None
    if EvidenceField.SPAM not in fields_with_evidence:
        updates["spam"] = False
    if EvidenceField.STUDENT not in fields_with_evidence:
        updates["student"] = False
    if EvidenceField.SENSITIVE not in fields_with_evidence:
        updates["sensitive_flags"] = []
    updates["evidence"] = valid_evidence
    return extraction.model_copy(update=updates)


def _quotes(extraction: Extraction, field: EvidenceField) -> list[str]:
    return [item.quote for item in extraction.evidence if item.field == field]


def _confidence(extraction: Extraction, has_contact: bool, disqualified: bool) -> float:
    if disqualified:
        return 0.95
    penalty = 0.0
    if extraction.service_fit == ServiceFit.UNCLEAR:
        penalty += 0.30
    if extraction.budget == BudgetLevel.UNKNOWN:
        penalty += 0.20
    elif extraction.budget == BudgetLevel.VAGUE:
        penalty += 0.10
    if extraction.timeline == Timeline.UNKNOWN:
        penalty += 0.15
    if extraction.decision_maker == DecisionMaker.UNKNOWN:
        penalty += 0.10
    if not has_contact:
        penalty += 0.05
    if not extraction.company and not extraction.location:
        penalty += 0.05
    return round(max(0.30, min(0.98, 1.0 - penalty)), 2)


def score_lead(extraction: Extraction, *, has_contact: bool) -> ScoreResult:
    disqualified_reasons: list[str] = []
    if extraction.spam:
        disqualified_reasons.append("spam")
    if extraction.student:
        disqualified_reasons.append("student")
    if extraction.service_fit == ServiceFit.OUT_OF_SCOPE:
        disqualified_reasons.append("out_of_scope")
    disqualified = bool(disqualified_reasons)

    service_points = SERVICE_FIT_POINTS[extraction.service_fit]
    budget_points = BUDGET_POINTS[extraction.budget]
    timeline_points = TIMELINE_POINTS[extraction.timeline]
    decision_points = DECISION_MAKER_POINTS[extraction.decision_maker]
    company_points = 5 if extraction.company or extraction.location else 0
    contact_points = 5 if has_contact else 0
    points = (
        service_points
        + budget_points
        + timeline_points
        + decision_points
        + company_points
        + contact_points
    )

    if disqualified:
        label = ScoreLabel.COLD
    elif points >= 70 and extraction.service_fit == ServiceFit.IN_SCOPE:
        label = ScoreLabel.HOT
    elif points >= 40:
        label = ScoreLabel.WARM
    else:
        label = ScoreLabel.COLD

    confidence = _confidence(extraction, has_contact, disqualified)
    needs_human_review = confidence < 0.6

    signals = [
        {
            "signal": "service_fit",
            "value": extraction.service_fit.value,
            "points": service_points,
            "max_points": 25,
            "evidence": _quotes(extraction, EvidenceField.SERVICE_FIT),
        },
        {
            "signal": "budget",
            "value": extraction.budget.value,
            "points": budget_points,
            "max_points": 25,
            "evidence": _quotes(extraction, EvidenceField.BUDGET),
        },
        {
            "signal": "timeline",
            "value": extraction.timeline.value,
            "points": timeline_points,
            "max_points": 25,
            "evidence": _quotes(extraction, EvidenceField.TIMELINE),
        },
        {
            "signal": "decision_maker",
            "value": extraction.decision_maker.value,
            "points": decision_points,
            "max_points": 15,
            "evidence": _quotes(extraction, EvidenceField.DECISION_MAKER),
        },
        {
            "signal": "company_location",
            "value": extraction.company or extraction.location,
            "points": company_points,
            "max_points": 5,
            "evidence": _quotes(extraction, EvidenceField.COMPANY_LOCATION),
        },
        {
            "signal": "reachable_contact",
            "value": has_contact,
            "points": contact_points,
            "max_points": 5,
            "evidence": [],
        },
    ]

    reason_parts = [f"{label.value} ({points}/100)"]
    if disqualified:
        reason_parts.append("disqualified: " + ", ".join(disqualified_reasons))
    else:
        reason_parts.append(
            f"need={extraction.service_fit.value}, budget={extraction.budget.value}, "
            f"timeline={extraction.timeline.value}, decision_maker={extraction.decision_maker.value}"
        )
    if needs_human_review:
        reason_parts.append("low confidence -> human review")

    return ScoreResult(
        label=label,
        points=points,
        reason="; ".join(reason_parts),
        confidence=confidence,
        signals=signals,
        disqualified=disqualified,
        disqualified_reasons=disqualified_reasons,
        needs_human_review=needs_human_review,
    )
