from __future__ import annotations

from api.normalize import (
    build_idempotency_key,
    build_identities,
    normalize_email,
    normalize_ig_handle,
    normalize_lead,
    normalize_phone,
)
from api.schemas import EventType, IngestRequest, Source


def test_normalize_email_lowercases_and_preserves_plus_tag() -> None:
    assert normalize_email("  Asha+Tag@Gmail.COM ") == "asha+tag@gmail.com"
    assert normalize_email("not-an-email") is None
    assert normalize_email(None) is None


def test_normalize_phone_to_e164() -> None:
    assert normalize_phone("+91 98765-43210") == "+919876543210"
    assert normalize_phone("0091 98765 43210") == "+919876543210"
    assert normalize_phone("9876543210") is None
    assert normalize_phone("123") is None


def test_normalize_instagram_handle() -> None:
    assert normalize_ig_handle("  @Asha_Brand ") == "asha_brand"
    assert normalize_ig_handle("@") is None


def test_idempotency_key_prefers_source_event_id_and_falls_back_to_payload_hash() -> None:
    assert build_idempotency_key(Source.WEBSITE, "evt-1", {"message": "a"}) == "website:evt-1"
    key_a = build_idempotency_key(Source.WEBSITE, None, {"b": 1, "a": 2})
    key_b = build_idempotency_key(Source.WEBSITE, None, {"a": 2, "b": 1})
    assert key_a == key_b
    assert key_a != build_idempotency_key(Source.WEBSITE, None, {"a": 2, "b": 2})


def test_normalize_lead_sets_defaults_and_identities() -> None:
    payload = IngestRequest(
        source=Source.WEBSITE,
        name="  Asha ",
        email="Asha+Tag@Gmail.com",
        phone="+91 98765 43210",
        message="  We need a website redesign.  ",
    )
    normalized = normalize_lead(payload)
    assert normalized.event_type == EventType.WEBSITE_FORM
    assert normalized.name == "Asha"
    assert normalized.message == "We need a website redesign."
    assert normalized.email == "asha+tag@gmail.com"
    identities = build_identities(normalized)
    assert [(identity.type, identity.value) for identity in identities] == [
        ("email", "asha+tag@gmail.com"),
        ("phone", "+919876543210"),
    ]


def test_normalize_lead_rejects_blank_message() -> None:
    payload = IngestRequest(source=Source.WEBSITE, message="   ")
    try:
        normalize_lead(payload)
    except ValueError:
        return
    raise AssertionError("blank message should be rejected")
