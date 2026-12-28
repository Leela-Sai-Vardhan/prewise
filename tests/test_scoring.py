from __future__ import annotations

from api.schemas import (
    BudgetLevel,
    DecisionMaker,
    EvidenceField,
    EvidenceItem,
    Extraction,
    ScoreLabel,
    ServiceFit,
    Timeline,
)
from api.scoring import score_lead, validate_extraction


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


HOT_MESSAGE = (
    "We need a website redesign. Budget is 5000 dollars. "
    "We want to launch within 2 weeks. I am the founder. Acme in Bengaluru."
)


def test_hot_lead_scores_100() -> None:
    validated = validate_extraction(_hot_extraction(), HOT_MESSAGE)
    score = score_lead(validated, has_contact=True)
    assert score.label == ScoreLabel.HOT
    assert score.points == 100
    assert score.confidence >= 0.9
    assert not score.needs_human_review
    assert not score.disqualified
    assert len(score.signals) == 6


def test_missing_evidence_drops_signals_and_lowers_score() -> None:
    extraction = _hot_extraction().model_copy(
        update={"evidence": [EvidenceItem(field=EvidenceField.SERVICE_FIT, quote="not in message")]}
    )
    validated = validate_extraction(extraction, HOT_MESSAGE)
    assert validated.service_fit == ServiceFit.UNCLEAR
    assert validated.budget == BudgetLevel.UNKNOWN
    assert validated.timeline == Timeline.UNKNOWN
    assert validated.decision_maker == DecisionMaker.UNKNOWN
    assert validated.company is None
    score = score_lead(validated, has_contact=True)
    assert score.label == ScoreLabel.COLD
    assert score.points == 5
    assert score.needs_human_review


def test_evidence_validation_is_case_and_whitespace_insensitive() -> None:
    extraction = Extraction(
        service_fit=ServiceFit.IN_SCOPE,
        evidence=[EvidenceItem(field=EvidenceField.SERVICE_FIT, quote="  WE NEED   A WEBSITE REDESIGN  ")],
    )
    validated = validate_extraction(extraction, "we need a website redesign")
    assert validated.service_fit == ServiceFit.IN_SCOPE


def test_disqualifiers_force_cold_with_high_confidence() -> None:
    extraction = Extraction(
        service_fit=ServiceFit.OUT_OF_SCOPE,
        spam=True,
        student=True,
        evidence=[
            EvidenceItem(field=EvidenceField.SERVICE_FIT, quote="buy followers"),
            EvidenceItem(field=EvidenceField.SPAM, quote="buy followers"),
            EvidenceItem(field=EvidenceField.STUDENT, quote="college project"),
        ],
    )
    message = "buy followers for my college project"
    score = score_lead(validate_extraction(extraction, message), has_contact=True)
    assert score.label == ScoreLabel.COLD
    assert score.disqualified
    assert set(score.disqualified_reasons) == {"spam", "student", "out_of_scope"}
    assert score.confidence == 0.95
    assert not score.needs_human_review


def test_vague_budget_and_later_timeline_score_warm() -> None:
    extraction = Extraction(
        service_fit=ServiceFit.IN_SCOPE,
        budget=BudgetLevel.VAGUE,
        timeline=Timeline.LATER,
        decision_maker=DecisionMaker.YES,
        company="Acme",
        evidence=[
            EvidenceItem(field=EvidenceField.SERVICE_FIT, quote="website redesign"),
            EvidenceItem(field=EvidenceField.BUDGET, quote="some budget"),
            EvidenceItem(field=EvidenceField.TIMELINE, quote="next year"),
            EvidenceItem(field=EvidenceField.DECISION_MAKER, quote="I am the owner"),
            EvidenceItem(field=EvidenceField.COMPANY_LOCATION, quote="Acme"),
        ],
    )
    message = "We need a website redesign with some budget next year. I am the owner at Acme."
    score = score_lead(validate_extraction(extraction, message), has_contact=True)
    assert score.label == ScoreLabel.WARM
    assert score.points == 25 + 10 + 5 + 15 + 5 + 5
    by_signal = {signal["signal"]: signal["points"] for signal in score.signals}
    assert by_signal["budget"] == 10
    assert by_signal["timeline"] == 5


def test_low_information_lead_needs_human_review() -> None:
    score = score_lead(Extraction(), has_contact=True)
    assert score.label == ScoreLabel.COLD
    assert score.points == 5
    assert score.confidence == 0.3
    assert score.needs_human_review


def test_influence_counts_as_decision_maker_points() -> None:
    extraction = Extraction(
        service_fit=ServiceFit.IN_SCOPE,
        budget=BudgetLevel.ADEQUATE,
        timeline=Timeline.WITHIN_1_MONTH,
        decision_maker=DecisionMaker.INFLUENCE,
        evidence=[
            EvidenceItem(field=EvidenceField.SERVICE_FIT, quote="website"),
            EvidenceItem(field=EvidenceField.BUDGET, quote="5000"),
            EvidenceItem(field=EvidenceField.TIMELINE, quote="this month"),
            EvidenceItem(field=EvidenceField.DECISION_MAKER, quote="I advise the owner"),
        ],
    )
    score = score_lead(
        validate_extraction(extraction, "website 5000 this month; I advise the owner"),
        has_contact=False,
    )
    assert score.points == 25 + 25 + 25 + 15
    assert score.label == ScoreLabel.HOT
