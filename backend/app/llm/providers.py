from __future__ import annotations

from ..config import get_settings
from .base import LLMProvider

PROVIDERS = ("anthropic", "openai", "ollama")


def get_provider(name: str | None = None) -> LLMProvider:
    s = get_settings()
    name = (name or s.default_llm_provider).lower()
    if name == "anthropic":
        from .anthropic_provider import AnthropicProvider

        return AnthropicProvider(s.anthropic_api_key, s.anthropic_model)
    if name == "openai":
        from .openai_provider import OpenAICompatibleProvider

        return OpenAICompatibleProvider("openai", s.openai_api_key, s.openai_model, s.openai_base_url or None)
    if name == "ollama":
        from .openai_provider import OpenAICompatibleProvider

        return OpenAICompatibleProvider("ollama", "ollama", s.ollama_model, s.ollama_base_url.rstrip("/") + "/v1")
    raise ValueError(f"unknown provider {name!r}; choose one of {PROVIDERS}")


def provider_status() -> dict[str, dict]:
    s = get_settings()
    return {
        "anthropic": {"configured": bool(s.anthropic_api_key), "default_model": s.anthropic_model},
        "openai": {"configured": bool(s.openai_api_key), "default_model": s.openai_model},
        "ollama": {"configured": bool(s.ollama_base_url), "default_model": s.ollama_model, "base_url": s.ollama_base_url},
    }
