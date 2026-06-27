"""Provider-agnostic types and interface.

The agent loop talks to providers only through this interface, so swapping
Ollama <-> OpenAI <-> Anthropic is a config change. Tool-calling is normalised:
each turn either returns final ``text`` or a list of ``tool_calls``.
"""
from __future__ import annotations

import abc
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ToolSpec:
    """A tool exposed to the model (provider-neutral)."""
    name: str
    description: str
    parameters: dict[str, Any]  # JSON Schema for the arguments object

    def to_openai(self) -> dict[str, Any]:
        return {"type": "function", "function": {
            "name": self.name, "description": self.description,
            "parameters": self.parameters}}

    def to_anthropic(self) -> dict[str, Any]:
        return {"name": self.name, "description": self.description,
                "input_schema": self.parameters}

    def to_ollama(self) -> dict[str, Any]:
        return {"type": "function", "function": {
            "name": self.name, "description": self.description,
            "parameters": self.parameters}}


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class ModelTurn:
    """One assistant turn. Either text (final) or tool_calls (continue loop)."""
    text: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)
    raw: Any = None  # provider-native message, for history fidelity


class LLMProvider(abc.ABC):
    name: str = "base"

    def __init__(self, model: str):
        self.model = model

    @abc.abstractmethod
    def supports_native_tools(self) -> bool:
        """Whether to use native function-calling vs the ReAct JSON fallback."""

    @abc.abstractmethod
    def chat(self, messages: list[dict[str, Any]],
             tools: list[ToolSpec] | None = None,
             temperature: float = 0.1,
             max_tokens: int | None = None) -> ModelTurn:
        """Single model turn. ``messages`` use OpenAI-style roles.

        Tool results are passed back as messages with role ``tool`` and a
        ``tool_call_id``; providers adapt that to their own format.
        """

    def complete(self, system: str, user: str, temperature: float = 0.1,
                 max_tokens: int | None = None) -> str:
        """Convenience one-shot completion (no tools)."""
        turn = self.chat(
            [{"role": "system", "content": system},
             {"role": "user", "content": user}],
            tools=None, temperature=temperature, max_tokens=max_tokens)
        return turn.text or ""
