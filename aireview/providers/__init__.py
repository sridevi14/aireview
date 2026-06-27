"""LLM provider abstraction and registry."""
from __future__ import annotations

from .base import LLMProvider, ModelTurn, ToolCall, ToolSpec


def get_provider(name: str, model: str, **kwargs) -> LLMProvider:
    """Factory: return a provider instance by name."""
    name = (name or "ollama").lower()
    if name == "ollama":
        from .ollama import OllamaProvider
        return OllamaProvider(model=model, host=kwargs.get("ollama_host", "http://localhost:11434"))
    if name == "openai":
        from .openai import OpenAIProvider
        return OpenAIProvider(model=model)
    if name == "anthropic":
        from .anthropic import AnthropicProvider
        return AnthropicProvider(model=model)
    raise ValueError(f"Unknown provider '{name}'. Use one of: ollama, openai, anthropic.")


__all__ = ["LLMProvider", "ModelTurn", "ToolCall", "ToolSpec", "get_provider"]
