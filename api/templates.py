from __future__ import annotations

from api.schemas import (
    BudgetLevel,
    DecisionMaker,
    Extraction,
    LeadRecord,
    ServiceFit,
    Timeline,
)


def build_clarifying_questions(extraction: Extraction, lead: LeadRecord) -> list[str]:
    if extraction.service_fit == ServiceFit.OUT_OF_SCOPE:
        return []
    questions: list[str] = []
    if not lead.email:
        questions.append("What is the best email address to reach you?")
    if extraction.service_fit == ServiceFit.UNCLEAR:
        questions.append("What kind of help are you looking for?")
    if extraction.budget == BudgetLevel.UNKNOWN:
        questions.append("Do you have a budget range in mind?")
    if extraction.timeline == Timeline.UNKNOWN:
        questions.append("What is your ideal timeline?")
    if extraction.decision_maker == DecisionMaker.UNKNOWN:
        questions.append("Are you the person who will make the final decision?")
    return questions[:2]


def clarification_body(questions: list[str]) -> str:
    return "Thanks for reaching out. " + " ".join(questions)


def booking_body(booking_url: str | None = None) -> str:
    if booking_url:
        return (
            "Thanks for reaching out. You look like a good fit. "
            f"Please use this link to book a 30-minute call: {booking_url}"
        )
    return (
        "Thanks for reaching out. You look like a good fit. "
        "Please reply with a convenient time for a 30-minute call."
    )


def follow_up_body() -> str:
    return "Thanks for reaching out. Could you share a little more about your needs so we can suggest the right next step?"


def nurture_body() -> str:
    return "Thanks for your message. We have noted your details. Feel free to reach out when your plans are clearer."
