from __future__ import annotations

import html
import re

from api.schemas import (
    BudgetLevel,
    DecisionMaker,
    Extraction,
    LeadRecord,
    Route,
    ServiceFit,
    Timeline,
)

_URL_RE = re.compile(r"https?://[^\s<>]+")


def _greeting(name: str | None) -> str:
    clean = " ".join((name or "").split()).strip()
    if not clean:
        return "Hi there,"
    first = clean.split()[0]
    return f"Hi {first},"


def _wrap_letter(body: str, *, name: str | None = None) -> str:
    return f"{_greeting(name)}\n\n{body}\n\nBest,\nPrewise Team"


def email_subject(route: Route) -> str:
    if route == Route.BOOK:
        return "Book your 30-minute Prewise consultation"
    if route == Route.CLARIFY:
        return "Quick question about your Prewise enquiry"
    if route == Route.FOLLOW_UP:
        return "Next steps for your Prewise enquiry"
    return "Thanks for contacting Prewise"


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


def clarification_body(questions: list[str], *, name: str | None = None) -> str:
    core = "Thanks for reaching out. " + " ".join(questions)
    return _wrap_letter(core, name=name)


def booking_body(booking_url: str | None = None, *, name: str | None = None) -> str:
    if booking_url:
        core = (
            "Thanks for reaching out. You look like a good fit. "
            f"Please use this link to book a 30-minute call: {booking_url}"
        )
    else:
        core = (
            "Thanks for reaching out. You look like a good fit. "
            "Please reply with a convenient time for a 30-minute call."
        )
    return _wrap_letter(core, name=name)


def follow_up_body(*, name: str | None = None) -> str:
    core = "Thanks for reaching out. Could you share a little more about your needs so we can suggest the right next step?"
    return _wrap_letter(core, name=name)


def nurture_body(*, name: str | None = None) -> str:
    core = "Thanks for your message. We have noted your details. Feel free to reach out when your plans are clearer."
    return _wrap_letter(core, name=name)


def render_email_html(*, subject: str, body: str) -> str:
    urls = _URL_RE.findall(body)
    paragraphs = [block.strip() for block in body.split("\n\n") if block.strip()]
    html_paragraphs = []
    for para in paragraphs:
        escaped = html.escape(para).replace("\n", "<br>")
        escaped = _URL_RE.sub(
            lambda m: f'<a href="{m.group(0)}" style="color:#0f52ba;text-decoration:underline;">{m.group(0)}</a>',
            escaped,
        )
        html_paragraphs.append(f'<p style="margin:0 0 14px;line-height:1.55;color:#1f2937;">{escaped}</p>')

    cta_html = ""
    if urls:
        book_url = html.escape(urls[0], quote=True)
        cta_html = (
            '<div style="margin:18px 0 20px;">'
            f'<a href="{book_url}" style="display:inline-block;background:#0f52ba;color:#ffffff;'
            'text-decoration:none;font-weight:600;padding:10px 18px;border-radius:6px;">'
            "Book 30-Minute Call</a></div>"
        )

    return (
        "<!doctype html><html><body style=\"margin:0;padding:24px;background:#f4f6f8;"
        "font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;font-size:15px;\">"
        '<div style="max-width:560px;margin:0 auto;background:#ffffff;border:1px solid #e5e7eb;'
        'border-radius:10px;overflow:hidden;">'
        '<div style="background:#0f172a;color:#ffffff;padding:16px 22px;">'
        '<div style="font-size:12px;letter-spacing:0.06em;text-transform:uppercase;opacity:0.8;">Prewise</div>'
        f'<div style="font-size:16px;font-weight:600;margin-top:4px;">{html.escape(subject)}</div>'
        "</div>"
        f'<div style="padding:22px;">{"".join(html_paragraphs)}{cta_html}</div>'
        '<div style="padding:12px 22px;background:#f9fafb;border-top:1px solid #e5e7eb;'
        'font-size:12px;color:#6b7280;">Reply directly to this email if you have any questions.</div>'
        "</div></body></html>"
    )
