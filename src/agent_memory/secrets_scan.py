"""Scan notes for accidentally stored secrets.

Agents sometimes remember an API key or password verbatim. This
scanner flags note text that looks like a credential so it can be
forgotten and rotated. Findings carry only the note id and the kind
of secret - never the secret itself - so scan output is safe to
paste into an issue or a log.

Patterns cover the common token shapes (AWS, GitHub, OpenAI-style,
Slack, JWTs, private keys) plus generic ``api_key = ...`` /
``password: ...`` assignments. It is a safety net, not a guarantee:
a secret in an unusual format can still slip through.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass

_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("aws-access-key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("github-token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36,}\b")),
    ("github-token", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("openai-style-key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{20,}\b")),
    ("slack-token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("private-key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    (
        "jwt",
        re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
    ),
    (
        "credential-assignment",
        re.compile(
            r"(?i)\b(?:[a-z0-9_-]*(?:api[_-]?key|access[_-]?token|auth[_-]?token|"
            r"secret|password|passwd|private[_-]?key)[a-z0-9_-]*)\b"
            r"\s*[:=]\s*[\"']?[^\s\"']{8,}"
        ),
    ),
    ("bearer-token", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{12,}")),
    (
        "url-credentials",
        re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s/@:]+:[^\s/@]+@[^\s/]+", re.I),
    ),
]

_PRIVATE_KEY_BLOCK = re.compile(
    r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----.*?"
    r"-----END (?:RSA |EC |OPENSSH )?PRIVATE KEY-----",
    re.S,
)
_ASSIGNMENT = re.compile(
    r"(?i)(\b[a-z0-9_-]*(?:api[_-]?key|access[_-]?token|auth[_-]?token|secret|"
    r"password|passwd|private[_-]?key)[a-z0-9_-]*\b\s*[:=]\s*)"
    r"([\"']?)([^\s\"']{8,})(\2)"
)
_BEARER = re.compile(r"(?i)(\bBearer\s+)[A-Za-z0-9._~+/=-]{12,}")
_URL_CREDENTIALS = re.compile(r"(\b[a-z][a-z0-9+.-]*://[^\s/@:]+:)([^\s/@]+)(@[^\s/]+)", re.I)
_HIGH_ENTROPY = re.compile(r"\b[A-Za-z0-9+/=_-]{32,}\b")

REDACTED = "[REDACTED]"


@dataclass(frozen=True)
class Finding:
    note_id: str
    kind: str


def scan_text(text: str) -> list[str]:
    """Return the kinds of secret found in `text` (each kind once)."""
    kinds: list[str] = []
    for kind, pattern in _PATTERNS:
        if kind not in kinds and pattern.search(text or ""):
            kinds.append(kind)
    return kinds


def scan_records(records) -> list[Finding]:
    """Scan note records (dicts with id/text); return findings."""
    findings: list[Finding] = []
    for record in records:
        if not isinstance(record, dict):
            continue
        for kind in scan_text(str(record.get("text", ""))):
            findings.append(Finding(note_id=str(record.get("id", "?")), kind=kind))
    return findings


def _entropy(token: str) -> float:
    counts = Counter(token)
    return -sum((n / len(token)) * math.log2(n / len(token)) for n in counts.values())


def _looks_high_entropy(token: str) -> bool:
    classes = sum(
        bool(re.search(pattern, token)) for pattern in (r"[a-z]", r"[A-Z]", r"[0-9]", r"[/+_=\-]")
    )
    return classes >= 3 and _entropy(token) >= 4.5


def redact_text(text: str) -> tuple[str, list[str]]:
    """Return `text` with credential-looking values replaced.

    The second value lists the kinds redacted, never the values.
    Assignment names and surrounding prose are kept, so the note stays
    useful: ``api_key = [REDACTED]``. A safety net, not a guarantee.
    """
    cleaned = text or ""
    kinds: list[str] = []

    def note(kind: str) -> None:
        if kind not in kinds:
            kinds.append(kind)

    def sub(pattern, replacement, kind, value):
        new, count = pattern.subn(replacement, value)
        if count:
            note(kind)
        return new

    cleaned = sub(_PRIVATE_KEY_BLOCK, REDACTED, "private-key", cleaned)
    cleaned = sub(
        _ASSIGNMENT,
        lambda m: f"{m.group(1)}{m.group(2)}{REDACTED}{m.group(4)}",
        "credential-assignment",
        cleaned,
    )
    cleaned = sub(_BEARER, lambda m: m.group(1) + REDACTED, "bearer-token", cleaned)
    cleaned = sub(
        _URL_CREDENTIALS,
        lambda m: m.group(1) + REDACTED + m.group(3),
        "url-credentials",
        cleaned,
    )
    for kind, pattern in _PATTERNS:
        if kind in {"credential-assignment", "bearer-token", "url-credentials"}:
            continue
        cleaned = sub(pattern, REDACTED, kind, cleaned)

    def entropy_sub(match):
        token = match.group(0)
        if _looks_high_entropy(token):
            note("high-entropy-token")
            return REDACTED
        return token

    cleaned = _HIGH_ENTROPY.sub(entropy_sub, cleaned)
    return cleaned, kinds
