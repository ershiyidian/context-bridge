"""Token counting with graceful fallback."""

from __future__ import annotations


def count_tokens(text: str, model: str = "gpt-5.5") -> int:
    try:
        import tiktoken  # type: ignore

        try:
            encoding = tiktoken.encoding_for_model(model)
        except Exception:
            encoding = tiktoken.get_encoding("o200k_base")
        return len(encoding.encode(text))
    except Exception:
        return max(1, len(text) // 4)

