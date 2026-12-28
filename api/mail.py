from __future__ import annotations

import hashlib
import os
import smtplib
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Collection, Protocol

from api.normalize import normalize_email
from api.templates import render_email_html


@dataclass(frozen=True)
class SendResult:
    status: str = "sent"
    provider_id: str | None = None


class MailSender(Protocol):
    def send(self, *, to: str, subject: str, body: str, send_key: str) -> SendResult: ...


def parse_allowlist(value: str | None) -> frozenset[str]:
    allowed = set()
    for part in (value or "").split(","):
        raw = part.strip()
        if raw == "*":
            allowed.add("*")
            continue
        normalized = normalize_email(raw)
        if normalized:
            allowed.add(normalized)
    return frozenset(allowed)


def is_email_allowed(email: str | None, allowlist: Collection[str]) -> bool:
    normalized = normalize_email(email)
    if not normalized:
        return False
    cleaned = {item.strip() if item.strip() == "*" else normalize_email(item) for item in allowlist}
    if "*" in cleaned:
        return True
    return normalized in cleaned


class SmtpMailSender:
    def __init__(
        self,
        *,
        host: str,
        port: int,
        username: str,
        password: str,
        from_address: str | None = None,
        timeout: float = 15.0,
    ) -> None:
        if not username.strip() or not password.strip():
            raise ValueError("SMTP username and password are required")
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.from_address = from_address or username
        self.timeout = timeout

    @classmethod
    def from_env(cls) -> SmtpMailSender:
        username = os.getenv("GMAIL_ADDRESS", "").strip()
        password = os.getenv("GMAIL_APP_PASSWORD", "").strip()
        if not username or not password:
            raise ValueError("GMAIL_ADDRESS and GMAIL_APP_PASSWORD are required")
        host = os.getenv("SMTP_HOST", "smtp.gmail.com").strip() or "smtp.gmail.com"
        try:
            port = int(os.getenv("SMTP_PORT", "587").strip() or "587")
        except ValueError:
            port = 587
        return cls(host=host, port=port, username=username, password=password)

    def send(self, *, to: str, subject: str, body: str, send_key: str) -> SendResult:
        message_id = f"<{hashlib.sha256(send_key.encode('utf-8')).hexdigest()[:32]}@{self.from_address.split('@')[-1]}>"
        message = EmailMessage()
        message["From"] = self.from_address
        message["To"] = to
        message["Subject"] = subject
        message["Message-ID"] = message_id
        message.set_content(body)
        message.add_alternative(render_email_html(subject=subject, body=body), subtype="html")
        with smtplib.SMTP(self.host, self.port, timeout=self.timeout) as smtp:
            smtp.starttls()
            smtp.login(self.username, self.password)
            smtp.send_message(message)
        return SendResult(status="sent", provider_id=message_id)
