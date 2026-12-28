from __future__ import annotations

import smtplib
from datetime import datetime, timezone

from api.mail import SendResult, SmtpMailSender, is_email_allowed, parse_allowlist
from api.pipeline import LeadPipeline
from api.repository import InMemoryRepository
from api.schemas import (
    BudgetLevel,
    DecisionMaker,
    EvidenceField,
    EvidenceItem,
    Extraction,
    IngestRequest,
    ServiceFit,
    Source,
    Timeline,
)

FIXED_NOW = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
HOT_MESSAGE = (
    "We need a website redesign. Budget is 5000 dollars. We want to launch within 2 weeks. "
    "I am the founder. Acme in Bengaluru."
)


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


class StaticExtractor:
    model_name = "fake-model"
    prompt_version = "v1"

    def extract(self, message: str, context=None) -> Extraction:
        return _hot_extraction()


def _payload(email: str = "Lead+Tag@Gmail.com") -> IngestRequest:
    return IngestRequest(
        source=Source.WEBSITE,
        source_event_id="evt-mail-1",
        name="Asha",
        email=email,
        message=HOT_MESSAGE,
    )


def test_allowlist_preserves_plus_tags_and_rejects_invalid() -> None:
    allowlist = parse_allowlist("Lead+Tag@Gmail.com, other@example.com, not-an-email")
    assert allowlist == frozenset({"lead+tag@gmail.com", "other@example.com"})
    assert is_email_allowed("LEAD+TAG@gmail.com", allowlist) is True
    assert is_email_allowed("lead+other@gmail.com", allowlist) is False
    assert is_email_allowed(None, allowlist) is False


def test_allowlist_wildcard_allows_any_valid_email() -> None:
    allowlist = parse_allowlist("*")
    assert allowlist == frozenset({"*"})
    assert is_email_allowed("Tester+1@Example.com", allowlist) is True
    assert is_email_allowed("not-an-email", allowlist) is False
    assert is_email_allowed(None, allowlist) is False


def test_render_email_html_escapes_untrusted_text_and_renders_booking_cta() -> None:
    from api.schemas import Route
    from api.templates import booking_body, email_subject, render_email_html

    subject = email_subject(Route.BOOK)
    body = booking_body("https://cal.com/leela-sai/prewise-consultation", name="<script>alert(1)</script>Asha")
    assert body.startswith("Hi <script>alert(1)</script>Asha,")
    html_doc = render_email_html(subject=subject, body=body)
    assert "<script>alert(1)</script>" not in html_doc
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_doc
    assert "Book 30-Minute Call" in html_doc
    assert "https://cal.com/leela-sai/prewise-consultation" in html_doc


def test_pipeline_sends_real_email_only_for_allowlisted_recipient() -> None:
    class FakeSender:
        def __init__(self) -> None:
            self.calls: list[dict[str, str]] = []

        def send(self, *, to: str, subject: str, body: str, send_key: str) -> SendResult:
            self.calls.append({"to": to, "subject": subject, "body": body, "send_key": send_key})
            return SendResult(status="sent", provider_id="provider-1")

    repo = InMemoryRepository()
    sender = FakeSender()
    pipeline = LeadPipeline(
        repo=repo,
        extractor=StaticExtractor(),
        booking_url=None,
        clock=lambda: FIXED_NOW,
        mail_sender=sender,
        email_allowlist="lead+tag@gmail.com",
    )
    decision = pipeline.process(_payload())
    assert decision.lead_id is not None
    messages = repo.list_messages(decision.lead_id)
    outbound = [message for message in messages if message.direction == "out"]
    assert len(outbound) == 1
    assert outbound[0].channel == "email"
    assert outbound[0].status == "sent"
    assert outbound[0].provider_id == "provider-1"
    assert len(sender.calls) == 1
    assert sender.calls[0]["to"] == "lead+tag@gmail.com"
    assert sender.calls[0]["subject"] == "Book your 30-minute Prewise consultation"
    assert sender.calls[0]["send_key"] == outbound[0].send_key


def test_pipeline_logs_simulated_for_non_allowlisted_recipient() -> None:
    class FailingIfCalledSender:
        def send(self, **kwargs):
            raise AssertionError("non-allowlisted recipient must not be sent")

    repo = InMemoryRepository()
    pipeline = LeadPipeline(
        repo=repo,
        extractor=StaticExtractor(),
        booking_url=None,
        clock=lambda: FIXED_NOW,
        mail_sender=FailingIfCalledSender(),
        email_allowlist="someone-else@example.com",
    )
    decision = pipeline.process(_payload())
    assert decision.lead_id is not None
    outbound = [m for m in repo.list_messages(decision.lead_id) if m.direction == "out"]
    assert len(outbound) == 1
    assert outbound[0].status == "simulated"


def test_mail_failure_is_queued_and_masked_without_losing_lead() -> None:
    class FailingSender:
        def send(self, *, to: str, subject: str, body: str, send_key: str) -> SendResult:
            raise RuntimeError(f"smtp rejected {to}")

    repo = InMemoryRepository()
    pipeline = LeadPipeline(
        repo=repo,
        extractor=StaticExtractor(),
        booking_url=None,
        clock=lambda: FIXED_NOW,
        mail_sender=FailingSender(),
        email_allowlist="lead+tag@gmail.com",
    )
    decision = pipeline.process(_payload())
    assert decision.lead_id is not None
    lead = repo.get_lead(decision.lead_id)
    assert lead is not None
    outbound = [m for m in repo.list_messages(lead.id) if m.direction == "out"]
    assert outbound[0].status == "failed"
    assert "lead+tag@gmail.com" not in (outbound[0].error or "").lower()
    errors = repo.list_errors()
    assert len(errors) == 1
    assert errors[0].stage == "email_send"
    assert "lead+tag@gmail.com" not in errors[0].last_error.lower()
    activities = {activity.type for activity in repo.list_activities(lead.id)}
    assert "email_send_failed" in activities


def test_stale_opted_out_lead_blocks_send_before_delivery() -> None:
    class OptOutDuringExtraction:
        model_name = "fake-model"
        prompt_version = "v1"

        def __init__(self, repo: InMemoryRepository) -> None:
            self.repo = repo

        def extract(self, message: str, context=None) -> Extraction:
            leads = self.repo.list_leads()
            lead = leads[0]
            lead.opted_out = True
            self.repo.update_lead(lead)
            return _hot_extraction()

    class FailIfCalledSender:
        def send(self, **kwargs):
            raise AssertionError("opted-out lead must not be emailed")

    repo = InMemoryRepository()
    pipeline = LeadPipeline(
        repo=repo,
        extractor=OptOutDuringExtraction(repo),
        booking_url=None,
        clock=lambda: FIXED_NOW,
        mail_sender=FailIfCalledSender(),
        email_allowlist="lead+tag@gmail.com",
    )
    decision = pipeline.process(_payload())
    assert decision.route.value == "opt_out"
    assert decision.status is not None and decision.status.value == "Opted-out"
    lead = repo.get_lead(decision.lead_id or "")
    assert lead is not None
    assert lead.opted_out is True
    assert [m.direction for m in repo.list_messages(lead.id)] == ["in"]


def test_smtp_sender_uses_starttls_login_and_deterministic_message_id(monkeypatch) -> None:
    instances: list[FakeSMTP] = []

    class FakeSMTP:
        def __init__(self, host: str, port: int, timeout: float) -> None:
            self.host = host
            self.port = port
            self.timeout = timeout
            self.started_tls = False
            self.login_args: tuple[str, str] | None = None
            self.sent: list[object] = []
            instances.append(self)

        def __enter__(self) -> FakeSMTP:
            return self

        def __exit__(self, exc_type, exc, tb) -> None:
            return None

        def starttls(self) -> None:
            self.started_tls = True

        def login(self, username: str, password: str) -> None:
            self.login_args = (username, password)

        def send_message(self, message) -> None:
            self.sent.append(message)

    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    sender = SmtpMailSender(host="smtp.gmail.com", port=587, username="bot@gmail.com", password="app-password")
    first = sender.send(to="lead+tag@gmail.com", subject="Hi", body="Body", send_key="lead:action:1")
    second = sender.send(to="lead+tag@gmail.com", subject="Hi", body="Body", send_key="lead:action:1")
    assert first.status == "sent"
    assert first.provider_id == second.provider_id
    assert len(instances) == 2
    for smtp, result in zip(instances, (first, second)):
        assert smtp.started_tls is True
        assert smtp.login_args == ("bot@gmail.com", "app-password")
        message = smtp.sent[0]
        assert message["To"] == "lead+tag@gmail.com"
        assert message["Message-ID"] == result.provider_id
