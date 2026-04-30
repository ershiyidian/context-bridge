"""Unicode-normalized matching views with lossless original projection."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class NormalizedView:
    """A normalized text view that can project spans back to original text.

    ``normalized`` is NFC-normalized for parsing and matching. The original text is
    never rewritten globally. Span projection uses character indexes, and
    ``byte_to_normalized`` converts UTF-8 byte offsets returned by native parsers
    into normalized character indexes.
    """

    original: str
    normalized: str
    n2o: tuple[int, ...]
    o2n: tuple[int, ...]
    n2o_end: tuple[int, ...]
    byte_to_normalized: tuple[int, ...]

    @classmethod
    def from_text(cls, text: str) -> "NormalizedView":
        normalized_parts: list[str] = []
        n2o: list[int] = []
        n2o_end: list[int] = []
        o2n: list[int] = [0] * (len(text) + 1)

        i = 0
        normalized_len = 0
        while i < len(text):
            start = i
            i += 1
            while i < len(text) and unicodedata.combining(text[i]):
                i += 1
            cluster = text[start:i]
            cluster_n = unicodedata.normalize("NFC", cluster)
            normalized_parts.append(cluster_n)
            for original_index in range(start, i):
                o2n[original_index] = normalized_len
            for _ in cluster_n:
                n2o.append(start)
                n2o_end.append(i)
            normalized_len += len(cluster_n)

        o2n[len(text)] = normalized_len
        normalized = "".join(normalized_parts)
        n2o.append(len(text))
        n2o_end.append(len(text))
        byte_to_normalized = build_byte_to_char(normalized)
        return cls(
            original=text,
            normalized=normalized,
            n2o=tuple(n2o),
            o2n=tuple(o2n),
            n2o_end=tuple(n2o_end),
            byte_to_normalized=tuple(byte_to_normalized),
        )

    def project_span(self, normalized_start: int, normalized_end: int) -> tuple[int, int]:
        """Project a normalized character span to original character indexes."""

        start = max(0, min(normalized_start, len(self.normalized)))
        end = max(start, min(normalized_end, len(self.normalized)))
        if start >= len(self.normalized):
            original_start = len(self.original)
        else:
            original_start = self.n2o[start]
        if end <= start:
            original_end = original_start
        elif end >= len(self.normalized):
            original_end = len(self.original)
        else:
            original_end = self.n2o_end[end - 1]
        return original_start, original_end

    def project_byte_span(self, byte_start: int, byte_end: int) -> tuple[int, int]:
        """Project parser UTF-8 byte offsets to original character indexes."""

        start = byte_to_char(self.byte_to_normalized, byte_start)
        end = byte_to_char(self.byte_to_normalized, byte_end)
        return self.project_span(start, end)


def build_byte_to_char(text: str) -> list[int]:
    mapping = [0]
    byte_index = 0
    for char_index, char in enumerate(text):
        width = len(char.encode("utf-8"))
        for offset in range(1, width + 1):
            mapping.append(char_index + (1 if offset == width else 0))
        byte_index += width
    if len(mapping) <= byte_index:
        mapping.append(len(text))
    return mapping


def byte_to_char(mapping: tuple[int, ...] | list[int], byte_index: int) -> int:
    if byte_index <= 0:
        return 0
    if byte_index >= len(mapping):
        return mapping[-1]
    return mapping[byte_index]


def normalize_for_match(text: str) -> str:
    return unicodedata.normalize("NFC", text)
