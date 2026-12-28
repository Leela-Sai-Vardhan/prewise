from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone

import pytest

from api import replies as replies_module
from api.calcom import process_calcom_event, verify_calcom_signature
from api.pipeline import LeadPipeline
from api.replies import ImapReplyPoller, parse_email_reply
from api.repository import InMemoryRepository
from api.review import InvalidReviewState, LeadNotFound, ReviewService
from api.schemas import (
    BudgetLevel,
    DecisionMaker,
    EvidenceField,
    EvidenceItem,
    Extraction,
    HumanOutcome,
    IngestRequest,
    LeadStatus,
    ServiceFit,
    Source,
    Timeline,
)
from api.tasks import CLARIFICATION_WAIT, TaskRunner

FIXED_NOW = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
HOT_MESSAGE = (
    "We need a website redesign. Budget is 5000 dollars. We want to launch within 2 weeks. "
    "I am the founder. Acme in Bengaluru."
)
HOT_EXTRACTION = Extraction(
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
        return HOT_EXTRACTION


class ReplyClock:
    def __init__(self) -> None:
        self.value = FIXED_NOW

    def __call__(self) -> datetime:
        return self.value


def _pipeline(repo: InMemoryRepository | None = None, extractor=None, clock=FIXED_NOW) -> LeadPipeline:
    return LeadPipeline(
        repo=repo or InMemoryRepository(),
        extractor=extractor or StaticExtractor(),
        booking_url=None,
        clock=clock if callable(clock) else (lambda: clock),
        mail_sender=None,
        email_allowlist=None,
    )


def _raw_reply(body: str = "Thanks. Our budget is 5000 dollars. We need a website redesign.", message_id: str = "<reply-1@mail>") -> bytes:
    return (
        "From: Asha <Lead+Tag@Gmail.com>\r\n"
        "To: bot@gmail.com\r\n"
        "Subject: Re: Your Prewise enquiry\r\n"
        f"Message-ID: {message_id}\r\n"
        'Content-Type: text/plain; charset="utf-8"\r\n'
        "\r\n"
        f"{body}\r\n"
        "\r\n"
        "On Mon, Dec 28, 2026 at 12:00 PM Prewise <bot@gmail.com> wrote:\r\n"
        "> How much budget do you have in mind?\r\n"
    ).encode("utf-8")


def test_parse_email_reply_extracts_body_and_ignores_quoted_text() -> None:
    payload = parse_email_reply(_raw_reply())
    assert payload.source == Source.EMAIL
    assert payload.event_type.value == "email_reply"
    assert payload.source_event_id == "<reply-1@mail>"
    assert payload.email == "lead+tag@gmail.com"
    assert payload.name == "Asha"
    assert payload.message == "Thanks. Our budget is 5000 dollars. We need a website redesign."


def test_parse_email_reply_rejects_auto_submitted_and_missing_sender() -> None:
    auto = b"From: lead+tag@gmail.com\r\nAuto-Submitted: auto-replied\r\n\r\nOut of office"
    with pytest.raises(ValueError, match="auto-submitted"):
        parse_email_reply(auto)
    missing_sender = b"From: \r\n\r\nHello"
    with pytest.raises(ValueError, match="sender"):
        parse_email_reply(missing_sender)


def test_imap_poller_from_env_defaults_to_none_and_fetch_marks_seen(monkeypatch) -> None:
    monkeypatch.delenv("GMAIL_ADDRESS", raising=False)
    monkeypatch.delenv("GMAIL_APP_PASSWORD", raising=False)
    assert ImapReplyPoller.from_env() is None

    fetched_ids: list[bytes] = []
    stored: list[tuple[bytes, str, str]] = []
    raw = _raw_reply()

    class FakeIMAP:
        def __init__(self, host: str, port: int, timeout: float) -> None:
            self.host = host
            self.port = port

        def login(self, address: str, password: str):
            return "OK", [b""]

        def select(self, mailbox: str):
            return "OK", [b"1"]

        def search(self, charset, criterion: str):
            return "OK", [b"1 2"]

        def fetch(self, msg_id: bytes, spec: str):
            fetched_ids.append(msg_id)
            return "OK", [(b"1 (BODY[] {10}", raw), b")"]

        def store(self, msg_id: bytes, op: str, flags: str):
            stored.append((msg_id, op, flags))
            return "OK", [b""]

        def logout(self) -> None:
            return None

    monkeypatch.setattr(replies_module.imaplib, "IMAP4_SSL", FakeIMAP)
    poller = ImapReplyPoller(host="imap.gmail.com", port=993, address="bot@gmail.com", password="pw")
    messages = poller.fetch_unseen()
    assert messages == [raw, raw]
    assert fetched_ids == [b"1", b"2"]
    assert stored == [(b"1", "+FLAGS", "\\Seen"), (b"2", "+FLAGS", "\\Seen")]


def test_tick_processes_reply_once_and_deduplicates_message_id() -> None:
    clock = ReplyClock()
    repo = InMemoryRepository()

    class SwitchExtractor:
        model_name = "fake-model"
        prompt_version = "v1"

        def extract(self, message: str, context=None) -> Extraction:
            if "5000" in message:
                return Extraction.model_validate(HOT_EXTRACTION.model_dump())
            return Extraction(
                service_fit=ServiceFit.IN_SCOPE,
                need_summary="website redesign",
                timeline=Timeline.WITHIN_1_MONTH,
                decision_maker=DecisionMaker.YES,
                company="Acme",
                location="Bengaluru",
                evidence=[
                    EvidenceItem(field=EvidenceField.SERVICE_FIT, quote="website redesign"),
                    EvidenceItem(field=EvidenceField.TIMELINE, quote="within 2 weeks"),
                    EvidenceItem(field=EvidenceField.DECISION_MAKER, quote="I am the founder"),
                    EvidenceItem(field=EvidenceField.COMPANY_LOCATION, quote="Acme in Bengaluru"),
                ],
            )

    pipeline = _pipeline(repo=repo, extractor=SwitchExtractor(), clock=clock)
    initial = pipeline.process(
        IngestRequest(
            source=Source.WEBSITE,
            source_event_id="evt-reply-1",
            name="Asha",
            email="lead+tag@gmail.com",
            message="We need a website redesign. We want to launch within 2 weeks. I am the founder. Acme in Bengaluru.",
        )
    )
    assert initial.route.value == "clarify"
    assert initial.lead_id is not None

    class FakePoller:
        def fetch_unseen(self) -> list[bytes]:
            return [
                _raw_reply(
                    "Thanks. Our budget is 5000 dollars. We need a website redesign. "
                    "We want to launch within 2 weeks. I am the founder. Acme in Bengaluru."
                )
            ]

    runner = TaskRunner(repo=repo, pipeline=pipeline, reply_poller=FakePoller(), clock=clock)
    first = runner.tick()
    assert first.replies_parsed == 1
    assert first.replies_processed == 1
    assert first.duplicate_replies == 0
    lead = repo.get_lead(initial.lead_id)
    assert lead is not None
    assert lead.status == LeadStatus.FOLLOW_UP_SENT
    assert lead.questions_asked == 1
    outbound = [message for message in repo.list_messages(lead.id) if message.direction == "out"]
    assert len(outbound) == 2

    second = runner.tick()
    assert second.replies_parsed == 1
    assert second.replies_processed == 0
    assert second.duplicate_replies == 1
    assert len([message for message in repo.list_messages(lead.id) if message.direction == "out"]) == 2


def test_tick_reports_poll_and_parse_errors() -> None:
    class BrokenPoller:
        def fetch_unseen(self) -> list[bytes]:
            raise RuntimeError("imap down for lead+tag@gmail.com")

    repo = InMemoryRepository()
    runner = TaskRunner(repo=repo, pipeline=_pipeline(repo=repo), reply_poller=BrokenPoller(), clock=lambda: FIXED_NOW)
    result = runner.tick()
    assert result.reply_errors == 1
    assert repo.list_errors()[0].stage == "imap_poll"
    assert "lead+tag@gmail.com" not in repo.list_errors()[0].last_error.lower()

    class BadMessagePoller:
        def fetch_unseen(self) -> list[bytes]:
            return [b"From: \r\n\r\n"]

    runner = TaskRunner(repo=repo, pipeline=_pipeline(repo=repo), reply_poller=BadMessagePoller(), clock=lambda: FIXED_NOW)
    result = runner.tick()
    assert result.reply_errors == 1
    assert repo.list_errors()[-1].stage == "reply_parse"


def test_clarification_timeout_waits_24h_then_hands_over_conservatively() -> None:
    clock = ReplyClock()
    repo = InMemoryRepository()

    class MissingBudgetExtractor:
        model_name = "fake-model"
        prompt_version = "v1"

        def extract(self, message: str, context=None) -> Extraction:
            return Extraction(
                service_fit=ServiceFit.IN_SCOPE,
                need_summary="website redesign",
                timeline=Timeline.WITHIN_1_MONTH,
                decision_maker=DecisionMaker.YES,
                company="Acme",
                location="Bengaluru",
                evidence=[
                    EvidenceItem(field=EvidenceField.SERVICE_FIT, quote="website redesign"),
                    EvidenceItem(field=EvidenceField.TIMELINE, quote="within 2 weeks"),
                    EvidenceItem(field=EvidenceField.DECISION_MAKER, quote="I am the founder"),
                    EvidenceItem(field=EvidenceField.COMPANY_LOCATION, quote="Acme in Bengaluru"),
                ],
            )

    pipeline = _pipeline(repo=repo, extractor=MissingBudgetExtractor(), clock=clock)
    decision = pipeline.process(
        IngestRequest(
            source=Source.WEBSITE,
            source_event_id="evt-timeout-hot",
            email="lead+tag@gmail.com",
            message="We need a website redesign. We want to launch within 2 weeks. I am the founder. Acme in Bengaluru.",
        )
    )
    assert decision.route.value == "clarify"
    lead_id = decision.lead_id or ""
    runner = TaskRunner(repo=repo, pipeline=pipeline, reply_poller=None, clock=clock)

    clock.value = FIXED_NOW + CLARIFICATION_WAIT - timedelta(seconds=1)
    early = runner.tick()
    assert early.clarification_timeouts == 0

    clock.value = FIXED_NOW + CLARIFICATION_WAIT
    timed_out = runner.tick()
    assert timed_out.clarification_timeouts == 1
    assert timed_out.handovers == 1
    assert timed_out.closed == 0
    lead = repo.get_lead(lead_id)
    assert lead is not None
    assert lead.status == LeadStatus.HANDED_OVER
    assert lead.score is not None and lead.score.value == "Hot"
    assert any(activity.type == "clarification_timeout" for activity in repo.list_activities(lead_id))
    assert any(entry.action == "handover_clarification_timeout" for entry in repo.list_audit(lead_id))

    again = runner.tick()
    assert again.clarification_timeouts == 0


def test_clarification_timeout_closes_cold_lead() -> None:
    clock = ReplyClock()
    repo = InMemoryRepository()

    class ColdUnknownBudgetExtractor:
        model_name = "fake-model"
        prompt_version = "v1"

        def extract(self, message: str, context=None) -> Extraction:
            return Extraction(
                service_fit=ServiceFit.IN_SCOPE,
                need_summary="website redesign",
                timeline=Timeline.LATER,
                decision_maker=DecisionMaker.NO,
                evidence=[
                    EvidenceItem(field=EvidenceField.SERVICE_FIT, quote="website redesign"),
                    EvidenceItem(field=EvidenceField.TIMELINE, quote="next year"),
                    EvidenceItem(field=EvidenceField.DECISION_MAKER, quote="I am not the decision maker"),
                ],
            )

    pipeline = _pipeline(repo=repo, extractor=ColdUnknownBudgetExtractor(), clock=clock)
    decision = pipeline.process(
        IngestRequest(
            source=Source.WEBSITE,
            source_event_id="evt-timeout-cold",
            email="cold@example.com",
            message="We need a website redesign maybe next year. I am not the decision maker.",
        )
    )
    assert decision.route.value == "clarify"
    lead_id = decision.lead_id or ""
    runner = TaskRunner(repo=repo, pipeline=pipeline, reply_poller=None, clock=clock)
    clock.value = FIXED_NOW + CLARIFICATION_WAIT
    result = runner.tick()
    assert result.clarification_timeouts == 1
    assert result.closed == 1
    assert result.handovers == 0
    lead = repo.get_lead(lead_id)
    assert lead is not None
    assert lead.status == LeadStatus.CLOSED
    assert any(entry.action == "close_clarification_timeout" for entry in repo.list_audit(lead_id))


def _seed_booked_lead(email: str = "lead+tag@gmail.com") -> tuple[InMemoryRepository, LeadPipeline, str]:
    repo = InMemoryRepository()
    pipeline = _pipeline(repo=repo)
    decision = pipeline.process(
        IngestRequest(
            source=Source.WEBSITE,
            source_event_id=f"evt-{email}",
            name="Asha",
            email=email,
            message=HOT_MESSAGE,
        )
    )
    assert decision.lead_id is not None
    return repo, pipeline, decision.lead_id


def _calcom_payload(trigger: str, uid: str, email: str) -> dict:
    return {
        "triggerEvent": trigger,
        "createdAt": FIXED_NOW.isoformat(),
        "payload": {
            "uid": uid,
            "type": "30min",
            "startTime": FIXED_NOW.isoformat(),
            "attendees": [{"email": email, "name": "Asha"}],
        },
    }


def test_calcom_signature_verification() -> None:
    raw = b'{"triggerEvent":"BOOKING_CREATED"}'
    secret = "cal-secret"
    signature = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    assert verify_calcom_signature(raw, signature, secret) is True
    assert verify_calcom_signature(raw, f"sha256={signature}", secret) is True
    assert verify_calcom_signature(raw, "bad", secret) is False
    assert verify_calcom_signature(raw, None, secret) is False
    assert verify_calcom_signature(raw, signature, "") is False


def test_calcom_booking_matches_lead_and_is_idempotent() -> None:
    repo, _pipeline_obj, lead_id = _seed_booked_lead()
    payload = _calcom_payload("BOOKING_CREATED", "booking-1", "Lead+Tag@Gmail.com")
    result = process_calcom_event(repo, payload, now=FIXED_NOW)
    assert result.status == "processed"
    assert result.action == "booking_handover"
    assert result.lead_id == lead_id
    lead = repo.get_lead(lead_id)
    assert lead is not None
    assert lead.status == LeadStatus.HANDED_OVER
    assert any(activity.type == "calcom_booked" for activity in repo.list_activities(lead_id))

    duplicate = process_calcom_event(repo, payload, now=FIXED_NOW)
    assert duplicate.status == "ignored_duplicate"
    assert len([a for a in repo.list_activities(lead_id) if a.type == "calcom_booked"]) == 1


def test_calcom_booking_unmatched_queues_masked_error() -> None:
    repo = InMemoryRepository()
    result = process_calcom_event(repo, _calcom_payload("BOOKING_CREATED", "booking-x", "stranger@example.com"), now=FIXED_NOW)
    assert result.status == "unmatched"
    assert result.action == "unmatched_booking"
    errors = repo.list_errors()
    assert len(errors) == 1
    assert errors[0].stage == "calcom"
    assert errors[0].payload["attendee_emails_masked"] == ["s***@example.com"]
    assert "stranger@example.com" not in json.dumps(errors[0].payload)


def test_calcom_booking_on_opted_out_lead_is_recorded_without_reopening() -> None:
    repo = InMemoryRepository()
    pipeline = _pipeline(repo=repo)
    decision = pipeline.process(
        IngestRequest(
            source=Source.WEBSITE,
            source_event_id="evt-optout",
            email="lead+tag@gmail.com",
            message="Please stop contacting me.",
        )
    )
    lead_id = decision.lead_id or ""
    result = process_calcom_event(repo, _calcom_payload("BOOKING_CREATED", "booking-o", "lead+tag@gmail.com"), now=FIXED_NOW)
    assert result.status == "ignored_opted_out"
    assert result.lead_id == lead_id
    lead = repo.get_lead(lead_id)
    assert lead is not None
    assert lead.status == LeadStatus.OPTED_OUT
    assert any(activity.type == "calcom_booking_on_opted_out" for activity in repo.list_activities(lead_id))


def test_calcom_cancel_records_activity_without_status_change() -> None:
    repo, _pipeline_obj, lead_id = _seed_booked_lead()
    booked = process_calcom_event(repo, _calcom_payload("BOOKING_CREATED", "booking-c", "lead+tag@gmail.com"), now=FIXED_NOW)
    assert booked.status == "processed"
    cancelled = process_calcom_event(repo, _calcom_payload("BOOKING_CANCELLED", "booking-c", "lead+tag@gmail.com"), now=FIXED_NOW)
    assert cancelled.status == "processed"
    assert cancelled.action == "booking_cancelled"
    assert cancelled.lead_id == lead_id
    lead = repo.get_lead(lead_id)
    assert lead is not None
    assert lead.status == LeadStatus.HANDED_OVER
    assert any(activity.type == "calcom_cancelled" for activity in repo.list_activities(lead_id))


def test_review_claim_and_resolve_lifecycle() -> None:
    repo = InMemoryRepository()
    pipeline = _pipeline(repo=repo)
    decision = pipeline.process(
        IngestRequest(
            source=Source.WEBSITE,
            source_event_id="evt-sensitive",
            email="lead+tag@gmail.com",
            message="I want a refund. " + HOT_MESSAGE,
        )
    )
    lead_id = decision.lead_id or ""
    service = ReviewService(repo=repo, clock=lambda: FIXED_NOW)
    review_queue = service.list_review()
    assert [lead.id for lead in review_queue] == [lead_id]

    claimed = service.claim(lead_id, "alice")
    assert claimed.owner == "alice"
    with pytest.raises(InvalidReviewState, match="already claimed"):
        service.claim(lead_id, "bob")
    with pytest.raises(InvalidReviewState, match="another reviewer"):
        service.resolve(lead_id, "bob", HumanOutcome.ACCEPTED)

    resolved = service.resolve(lead_id, "alice", HumanOutcome.ACCEPTED)
    assert resolved.status == LeadStatus.CLOSED
    assert service.list_review() == []
    with pytest.raises(InvalidReviewState, match="not in human review"):
        service.resolve(lead_id, "alice", HumanOutcome.REJECTED)
    with pytest.raises(LeadNotFound):
        service.claim("missing", "alice")
