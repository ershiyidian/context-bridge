"""OpenAI-compatible chat completions helper."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class ChatOptions:
    base_url: str
    api_key: str
    model: str
    system: str = ""
    temperature: float = 0.2


def chat_text(prompt: str, options: ChatOptions) -> str:
    try:
        from openai import OpenAI
    except ImportError as exc:
        raise RuntimeError('OpenAI client is not installed. Install with: python -m pip install "context-bridge[model]"') from exc

    client = OpenAI(api_key=options.api_key, base_url=options.base_url)
    messages: list[dict[str, str]] = []
    if options.system:
        messages.append({"role": "system", "content": options.system})
    messages.append({"role": "user", "content": prompt})
    response = client.chat.completions.create(
        model=options.model,
        messages=messages,
        temperature=options.temperature,
    )
    return response.choices[0].message.content or ""


def options_from_env(
    *,
    base_url: str | None = None,
    api_key: str | None = None,
    model: str | None = None,
    system: str = "",
    temperature: float = 0.2,
) -> ChatOptions:
    resolved_base_url = base_url or os.environ.get("CONTEXT_BRIDGE_BASE_URL") or os.environ.get("OPENAI_BASE_URL")
    resolved_api_key = api_key or os.environ.get("CONTEXT_BRIDGE_API_KEY") or os.environ.get("OPENAI_API_KEY")
    resolved_model = model or os.environ.get("CONTEXT_BRIDGE_MODEL") or "gpt-5.5"
    if not resolved_base_url:
        raise ValueError("missing base_url; pass --base-url or set CONTEXT_BRIDGE_BASE_URL")
    if not resolved_api_key:
        raise ValueError("missing api key; pass --api-key or set CONTEXT_BRIDGE_API_KEY")
    return ChatOptions(
        base_url=resolved_base_url,
        api_key=resolved_api_key,
        model=resolved_model,
        system=system,
        temperature=temperature,
    )
