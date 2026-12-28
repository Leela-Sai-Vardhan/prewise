from __future__ import annotations

import imaplib
import os
import re
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr
from html import unescape
from typing import Protocol

from api.normalize import normalize_email
from api.schemas import EventType, IngestRequest, Source

QUOTE_HEADER_RE = re.compile(r"^On .+wrote:\s*$", re.IGNORECASE)
HTML_TAG_RE = re.compile(r"<[^>]+>")


class ReplyPoller(Protocol):
    def fetch_unseen(self) -> list[bytes]: ...


def _extract_text(message) -> str:
    plain: str | None = None
    html: str | None = None
    for part in message.walk():
        if part.get_content_disposition() == "attachment":
            continue
        content_type = part.get_content_type()
        if content_type not in {"text/plain", "text/html"}:
            continue
        try:
            content = part.get_content()
        except Exception:
            payload = part.get_payload(decode=True)
            charset = part.get_content_charset() or "utf-8"
            content = payload.decode(charset, errors="replace") if isinstance(payload, bytes) else str(payload or "")
        if content_type == "text/plain" and plain is None:
            plain = content
        elif content_type == "text/html" and html is None:
            html = content
    if plain is not None:
        return plain
    if html is not None:
        return unescape(HTML_TAG_RE.sub(" ", html))
    return ""


def _strip_quoted(body: str) -> str:
    kept: list[str] = []
    for line in body.splitlines():
        if QUOTE_HEADER_RE.match(line.strip()):
            break
        if line.lstrip().startswith(">"):
            continue
        kept.append(line)
    return "\n".join(kept).strip()


def parse_email_reply(raw: bytes | str) -> IngestRequest:
    raw_bytes = raw.encode("utf-8") if isinstance(raw, str) else raw
    message = BytesParser(policy=policy.default).parsebytes(raw_bytes)
    auto_submitted = (message.get("Auto-Submitted") or "").strip().lower()
    if auto_submitted and auto_submitted != "no":
        raise ValueError("auto-submitted message ignored")
    if message.get("X-Autoreply") or message.get("X-Autorespond"):
        raise ValueError("auto-reply message ignored")

    name, sender = parseaddr(message.get("From") or "")
    email = normalize_email(sender)
    if not email:
        raise ValueError("reply is missing a valid sender email")
    body = _strip_quoted(_extract_text(message))
    if not body:
        raise ValueError("reply body is empty")
    message_id = (message.get("Message-ID") or "").strip() or None
    subject = (message.get("Subject") or "").strip() or None
    return IngestRequest(
        source=Source.EMAIL,
        event_type=EventType.EMAIL_REPLY,
        source_event_id=message_id,
        name=name.strip() or None,
        email=email,
        message=body,
        raw={"message_id": message_id, "subject": subject},
    )


class ImapReplyPoller:
    def __init__(
        self,
        *,
        host: str,
        port: int,
        address: str,
        password: str,
        mailbox: str = "INBOX",
        timeout: float = 15.0,
    ) -> None:
        if not address.strip() or not password.strip():
            raise ValueError("IMAP address and password are required")
        self.host = host
        self.port = port
        self.address = address
        self.password = password
        self.mailbox = mailbox
        self.timeout = timeout

    @classmethod
    def from_env(cls) -> ImapReplyPoller | None:
        address = os.getenv("GMAIL_ADDRESS", "").strip()
        password = os.getenv("GMAIL_APP_PASSWORD", "").strip()
        if not address or not password:
            return None
        host = os.getenv("IMAP_HOST", "imap.gmail.com").strip() or "imap.gmail.com"
        try:
            port = int(os.getenv("IMAP_PORT", "993").strip() or "993")
        except ValueError:
            port = 993
        return cls(host=host, port=port, address=address, password=password)

    def fetch_unseen(self) -> list[bytes]:
        # ponytail: marks messages seen on fetch; move to mark-after-processing if IMAP retries matter
        client = imaplib.IMAP4_SSL(self.host, self.port, timeout=self.timeout)
        try:
            status, data = client.login(self.address, self.password)
            if status != "OK":
                raise RuntimeError(f"IMAP login failed: {data}")
            status, data = client.select(self.mailbox)
            if status != "OK":
                raise RuntimeError(f"IMAP select failed: {data}")
            status, data = client.search(None, "UNSEEN")
            if status != "OK":
                raise RuntimeError(f"IMAP search failed: {data}")
            ids = data[0].split() if data and data[0] else []
            messages: list[bytes] = []
            for msg_id in ids:
                status, parts = client.fetch(msg_id, "(BODY.PEEK[])")
                if status != "OK":
                    raise RuntimeError(f"IMAP fetch failed: {parts}")
                raw = next(
                    (
                        part[1]
                        for part in parts
                        if isinstance(part, tuple) and len(part) >= 2 and isinstance(part[1], (bytes, bytearray))
                    ),
                    None,
                )
                if raw is None:
                    continue
                messages.append(bytes(raw))
                client.store(msg_id, "+FLAGS", "\\Seen")
            return messages
        finally:
            client.logout()
