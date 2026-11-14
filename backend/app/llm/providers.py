"""LLM provider abstraction. The LLM only interprets structured results; it never computes statistics."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from app.core.config import Settings


class LLMProvider(ABC):
    name: str = "offline"
    model: str = ""

    @property
    def available(self) -> bool:
        return True

    @abstractmethod
    def complete(self, system: str, messages: list[dict[str, str]], max_tokens: int = 900, temperature: float = 0.2) -> str:
        ...


class OfflineProvider(LLMProvider):
    """No LLM configured: callers fall back to deterministic, rule-based narratives."""
    name = "offline"

    @property
    def available(self) -> bool:
        return False

    def complete(self, system: str, messages: list[dict[str, str]], max_tokens: int = 900, temperature: float = 0.2) -> str:
        raise RuntimeError("No LLM provider configured")


class AnthropicProvider(LLMProvider):
    name = "anthropic"

    def __init__(self, api_key: str, model: str):
        import anthropic  # imported lazily so the package stays optional
        self._client = anthropic.Anthropic(api_key=api_key)
        self.model = model

    def complete(self, system: str, messages: list[dict[str, str]], max_tokens: int = 900, temperature: float = 0.2) -> str:
        resp = self._client.messages.create(model=self.model, max_tokens=max_tokens, temperature=temperature, system=system, messages=messages)
        return "".join(getattr(b, "text", "") for b in resp.content).strip()


class OpenAIProvider(LLMProvider):
    name = "openai"

    def __init__(self, api_key: str, model: str):
        from openai import OpenAI
        self._client = OpenAI(api_key=api_key)
        self.model = model

    def complete(self, system: str, messages: list[dict[str, str]], max_tokens: int = 900, temperature: float = 0.2) -> str:
        resp = self._client.chat.completions.create(model=self.model, max_tokens=max_tokens, temperature=temperature,
                                                    messages=[{"role": "system", "content": system}, *messages])
        return (resp.choices[0].message.content or "").strip()


def get_provider(settings: Settings) -> LLMProvider:
    choice = settings.llm_provider.lower()
    try:
        if choice in {"anthropic", "auto"} and settings.anthropic_api_key:
            return AnthropicProvider(settings.anthropic_api_key, settings.anthropic_model)
        if choice in {"openai", "auto"} and settings.openai_api_key:
            return OpenAIProvider(settings.openai_api_key, settings.openai_model)
    except Exception as exc:  # missing SDK, bad key format, ...
        print(f"[llm] provider init failed, using offline mode: {exc}")
    return OfflineProvider()
