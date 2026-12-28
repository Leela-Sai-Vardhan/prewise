from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from api.schemas import EventType, Identity, IngestRequest, NormalizedLead, Source

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalize_email(value: str | None) -> str | None:
    if not value:
        return None
    email = value.strip().lower()
    return email if EMAIL_RE.fullmatch(email) else None


def normalize_phone(value: str | None) -> str | None:
    if not value:
        return None
    raw = value.strip()
    digits = re.sub(r"\D", "", raw)
    if raw.startswith("+"):
        normalized = "+" + digits
    elif raw.startswith("00"):
        normalized = "+" + digits[2:]
    else:
        return None
    if not 8 <= len(normalized) - 1 <= 15:
        return None
    return normalized


def normalize_ig_handle(value: str | None) -> str | None:
    if not value:
        return None
    handle = value.strip().lower().lstrip("@")
    return handle or None


def build_idempotency_key(source: Source, source_event_id: str | None, payload: dict[str, Any]) -> str:
    if source_event_id and source_event_id.strip():
        return f"{source.value}:{source_event_id.strip()}"
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return f"{source.value}:hash:{digest}"


def normalize_lead(payload: IngestRequest) -> NormalizedLead:
    message = payload.message.strip()
    if not message:
        raise ValueError("message must contain text")
    raw = payload.model_dump(mode="json", exclude_none=True)
    event_type = payload.event_type
    if event_type is None:
        if payload.source == Source.WEBSITE:
            event_type = EventType.WEBSITE_FORM
        elif payload.source == Source.EMAIL:
            event_type = EventType.EMAIL_REPLY
        else:
            event_type = EventType.INSTAGRAM_DM
    return NormalizedLead(
        source=payload.source,
        event_type=event_type,
        source_event_id=payload.source_event_id,
        idempotency_key=build_idempotency_key(payload.source, payload.source_event_id, raw),
        name=payload.name.strip() if payload.name and payload.name.strip() else None,
        email=normalize_email(payload.email),
        phone=normalize_phone(payload.phone),
        ig_handle=normalize_ig_handle(payload.ig_handle),
        message=message,
        raw=raw,
    )


def build_identities(normalized: NormalizedLead) -> list[Identity]:
    identities: list[Identity] = []
    if normalized.email:
        identities.append(Identity(type="email", value=normalized.email))
    if normalized.phone:
        identities.append(Identity(type="phone", value=normalized.phone))
    if normalized.ig_handle:
        identities.append(Identity(type="instagram", value=normalized.ig_handle))
    return identities
