"""Conservative secret scanning for context bundles."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass


SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("openai-api-key", re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}\b")),
    ("github-token", re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{30,}\b")),
    ("aws-access-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("google-api-key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b")),
    ("private-key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b")),
    (
        "assignment-secret",
        re.compile(
            r"(?i)\b(?:api[_-]?key|secret|token|password|passwd|pwd|credential|access[_-]?key)"
            r"\b\s*[:=]\s*['\"][^'\"\s]{12,}['\"]"
        ),
    ),
)


@dataclass(frozen=True)
class SecretFinding:
    path: str
    line: int
    kind: str
    preview: str


def scan_text(path: str, text: str) -> tuple[SecretFinding, ...]:
    findings: list[SecretFinding] = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        for kind, pattern in SECRET_PATTERNS:
            match = pattern.search(line)
            if match:
                findings.append(
                    SecretFinding(
                        path=path,
                        line=line_number,
                        kind=kind,
                        preview=redact(match.group(0)),
                    )
                )
                break
        if high_entropy_assignment(line):
            if not findings or findings[-1].line != line_number:
                findings.append(
                    SecretFinding(
                        path=path,
                        line=line_number,
                        kind="high-entropy-assignment",
                        preview=redact(line.strip()),
                    )
                )
    return tuple(findings)


def high_entropy_assignment(line: str) -> bool:
    if not re.search(r"(?i)(secret|token|key|password|credential)", line):
        return False
    if not re.search(r"(?i)\b(?:secret|token|key|password|credential)\w*\s*[:=]", line):
        return False
    match = re.search(r"['\"]([A-Za-z0-9_\-+/=]{24,})['\"]", line)
    if not match:
        return False
    value = match.group(1)
    return shannon_entropy(value) >= 3.5


def shannon_entropy(value: str) -> float:
    if not value:
        return 0.0
    counts = {char: value.count(char) for char in set(value)}
    length = len(value)
    return -sum((count / length) * math.log2(count / length) for count in counts.values())


def redact(value: str) -> str:
    compact = value.strip()
    if len(compact) <= 12:
        return "***"
    return compact[:6] + "..." + compact[-4:]
