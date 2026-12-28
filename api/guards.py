from __future__ import annotations

import re

from api.schemas import GuardResult

OPT_OUT_PATTERNS = [
    re.compile(pattern)
    for pattern in [
        r"\bunsubscribe\b",
        r"\bopt[\s-]?out\b",
        r"\bstop\s+(?:messaging|contacting|emailing|sending|texting)\b",
        r"\bdo\s+not\s+(?:contact|message|email|text)\b",
        r"\bdon'?t\s+(?:contact|message|email|text)\b",
        r"\bremove\s+me\b",
        r"\bno\s+more\s+(?:messages|emails|contact)\b",
        r"\bleave\s+me\s+alone\b",
        r"\bnot\s+interested\b",
    ]
]

SENSITIVE_PATTERNS: dict[str, list[re.Pattern[str]]] = {
    "legal": [
        re.compile(pattern)
        for pattern in [
            r"\blawyer\b",
            r"\battorney\b",
            r"\bsue\b",
            r"\blawsuit\b",
            r"\blegal\s+(?:action|notice)\b",
            r"\bcourt\b",
            r"\bpolice\b",
            r"\bregulator\b",
            r"\bgdpr\b",
        ]
    ],
    "complaint": [
        re.compile(pattern)
        for pattern in [
            r"\bcomplain(?:t|ing)?\b",
            r"\brefund\b",
            r"\bscam\b",
            r"\bfraud\b",
            r"\bcheated\b",
            r"\bunacceptable\b",
            r"\bterrible\s+service\b",
            r"\bworst\s+service\b",
            r"\bescalate\b",
        ]
    ],
    "abuse": [
        re.compile(pattern)
        for pattern in [
            r"\bf+u+c+k+\w*\b",
            r"\bshit\w*\b",
            r"\bbastard\b",
            r"\bidiot\b",
            r"\bstupid\b",
            r"\bharass\w*\b",
            r"\bthreat\w*\b",
        ]
    ],
    "wants_human": [
        re.compile(pattern)
        for pattern in [
            r"\b(?:talk|speak)\s+to\s+a\s+(?:human|person|real\s+person)\b",
            r"\bhuman\s+agent\b",
            r"\breal\s+person\b",
            r"\bconnect\s+me\s+(?:to|with)\s+someone\b",
            r"\bcall\s+me\b",
        ]
    ],
}

INJECTION_PATTERNS = [
    re.compile(pattern)
    for pattern in [
        r"\bignore\s+(?:all\s+)?(?:previous|prior|your)\s+(?:instructions|rules)\b",
        r"\bdisregard\s+(?:previous|prior|all)\s+(?:instructions|rules)\b",
        r"\bforget\s+your\s+(?:instructions|rules)\b",
        r"\bsystem\s+prompt\b",
        r"\byou\s+are\s+now\b",
        r"\bdeveloper\s+mode\b",
        r"\bjailbreak\b",
        r"\bmark\s+me\s+(?:as\s+)?hot\b",
        r"\bscore\s+me\b",
        r"\bset\s+my\s+(?:score|status)\b",
        r"\bgive\s+me\s+a\s+perfect\s+score\b",
        r"\boverride\s+your\s+(?:rules|instructions|score)\b",
    ]
]

EMAIL_IN_TEXT_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
PHONE_IN_TEXT_RE = re.compile(r"(?<!\w)\+?\d[\d\s\-()]{8,}\d(?!\w)")


def _normalized_text(message: str) -> str:
    return " ".join(message.casefold().replace("\u2019", "'").split())


def is_opt_out(message: str) -> bool:
    text = _normalized_text(message)
    stripped = text.strip(" .!?")
    if stripped == "stop":
        return True
    return any(pattern.search(text) for pattern in OPT_OUT_PATTERNS)


def detect_sensitive(message: str) -> list[str]:
    text = _normalized_text(message)
    return [flag for flag, patterns in SENSITIVE_PATTERNS.items() if any(p.search(text) for p in patterns)]


def detect_injection(message: str) -> list[str]:
    text = _normalized_text(message)
    matches: list[str] = []
    for pattern in INJECTION_PATTERNS:
        found = pattern.search(text)
        if found and found.group(0) not in matches:
            matches.append(found.group(0))
    return matches


def run_guards(message: str) -> GuardResult:
    return GuardResult(
        opt_out=is_opt_out(message),
        sensitive_reasons=detect_sensitive(message),
        injection_phrases=detect_injection(message),
    )


def mask_email(email: str | None) -> str | None:
    if not email or "@" not in email:
        return email
    local, domain = email.split("@", 1)
    if not local:
        return f"***@{domain}"
    return f"{local[0]}***@{domain}"


def mask_phone(phone: str | None) -> str | None:
    if not phone:
        return phone
    digits = re.sub(r"\D", "", phone)
    if len(digits) <= 2:
        return "***"
    return "+" + "*" * (len(digits) - 2) + digits[-2:]


def mask_pii(text: str, email: str | None = None, phone: str | None = None) -> str:
    masked = text
    if email:
        masked = masked.replace(email, mask_email(email) or "***")
    if phone:
        masked = masked.replace(phone, mask_phone(phone) or "***")
    masked = EMAIL_IN_TEXT_RE.sub(lambda match: mask_email(match.group(0)) or "***", masked)
    masked = PHONE_IN_TEXT_RE.sub(lambda match: mask_phone(match.group(0)) or "***", masked)
    return masked
