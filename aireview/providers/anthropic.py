"""Anthropic provider (optional). Requires `pip install anthropic` + ANTHROPIC_API_KEY.

Default model id: claude-opus-4-8 (latest). Override via config/--model.
Anthropic separates the system prompt and uses content blocks for tool use,
so we translate the OpenAI-style message list here.
"""
from __future__ import annotations

import json
import uuid
from typing import Any

from .base import LLMProvider, ModelTurn, ToolCall


class AnthropicProvider(LLMProvider):
    name = "anthropic"

    def __init__(self, model: str):
        super().__init__(model)
        try:
            import anthropic
        except ImportError:
            raise SystemExit("Anthropic provider needs the SDK: pip install anthropic")
        from ..config import anthropic_api_key
        key = anthropic_api_key()
        if not key:
            raise SystemExit("Set ANTHROPIC_API_KEY to use the Anthropic provider.")
        self._client = anthropic.Anthropic(api_key=key)

    def supports_native_tools(self) -> bool:
        return True

    def _split(self, messages: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
        system_parts: list[str] = []
        out: list[dict[str, Any]] = []
        for m in messages:
            role = m["role"]
            if role == "system":
                system_parts.append(m.get("content", ""))
            elif role == "tool":
                out.append({"role": "user", "content": [{
                    "type": "tool_result",
                    "tool_use_id": m.get("tool_call_id"),
                    "content": m.get("content", ""),
                }]})
            elif role == "assistant" and m.get("tool_calls"):
                blocks: list[dict[str, Any]] = []
                if m.get("content"):
                    blocks.append({"type": "text", "text": m["content"]})
                for tc in m["tool_calls"]:
                    args = tc["function"]["arguments"]
                    if isinstance(args, str):
                        try:
                            args = json.loads(args)
                        except json.JSONDecodeError:
                            args = {}
                    blocks.append({"type": "tool_use", "id": tc["id"],
                                   "name": tc["function"]["name"], "input": args})
                out.append({"role": "assistant", "content": blocks})
            else:
                out.append({"role": role, "content": m.get("content", "")})
        return "\n\n".join(system_parts), out

    def chat(self, messages, tools=None, temperature=0.1, max_tokens=None) -> ModelTurn:
        system, msgs = self._split(messages)
        kwargs: dict[str, Any] = {
            "model": self.model,
            "system": system,
            "messages": msgs,
            "temperature": temperature,
            "max_tokens": max_tokens or 4096,
        }
        if tools:
            kwargs["tools"] = [t.to_anthropic() for t in tools]

        resp = self._client.messages.create(**kwargs)

        text_parts, tool_calls = [], []
        for block in resp.content:
            if block.type == "text":
                text_parts.append(block.text)
            elif block.type == "tool_use":
                tool_calls.append(ToolCall(
                    id=block.id or f"call_{uuid.uuid4().hex[:8]}",
                    name=block.name, arguments=dict(block.input or {})))

        return ModelTurn(text="\n".join(text_parts) or None,
                         tool_calls=tool_calls, raw=resp)
