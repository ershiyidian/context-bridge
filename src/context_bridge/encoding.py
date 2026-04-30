"""Text detection and decoding utilities."""

from __future__ import annotations

import codecs
from dataclasses import dataclass


@dataclass(frozen=True)
class DecodedText:
    text: str
    encoding: str
    had_errors: bool


def is_probably_binary(raw: bytes) -> bool:
    if not raw:
        return False
    if b"\x00" in raw:
        return True
    sample = raw[:4096]
    control = 0
    for byte in sample:
        if byte in (9, 10, 12, 13):
            continue
        if byte < 32:
            control += 1
    return control / max(1, len(sample)) > 0.20


def decode_bytes(raw: bytes) -> DecodedText:
    if raw.startswith(codecs.BOM_UTF8):
        try:
            return DecodedText(raw.decode("utf-8-sig"), "utf-8-sig", False)
        except UnicodeDecodeError:
            pass

    for encoding in ("utf-8", "gb18030"):
        try:
            return DecodedText(raw.decode(encoding), encoding, False)
        except UnicodeDecodeError:
            continue

    try:
        import chardet  # type: ignore

        guess = chardet.detect(raw)
        encoding = guess.get("encoding")
        confidence = float(guess.get("confidence") or 0)
        if encoding and confidence >= 0.50:
            return DecodedText(raw.decode(encoding, errors="replace"), encoding, True)
    except Exception:
        pass

    return DecodedText(raw.decode("utf-8", errors="replace"), "utf-8", True)


def detect_newline(text: str) -> str:
    crlf = text.count("\r\n")
    lf = text.count("\n") - crlf
    cr = text.count("\r") - crlf
    if crlf >= lf and crlf >= cr and crlf > 0:
        return "\r\n"
    if cr > lf and cr > 0:
        return "\r"
    return "\n"


def normalize_newlines(text: str, newline: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", newline)


def apply_replacement(original: str, start: int, end: int, replacement: str) -> str:
    """Replace one original slice without normalizing untouched file content."""

    return original[:start] + replacement + original[end:]
