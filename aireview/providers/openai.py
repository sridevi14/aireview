"""OpenAI provider (optional). Requires `pip install openai` and OPENAI_API_KEY."""
from __future__ import annotations

import json
from typing import Any

from .base import LLMProvider, ModelTurn, ToolCall


class OpenAIProvider(LLMProvider):
    name = "openai"

    def __init__(self, model: str):
        super().__init__(model)
        try:
            from openai import OpenAI
        except ImportError:
            raise SystemExit("OpenAI provider needs the SDK: pip install openai")
        from ..config import openai_api_key
        key = openai_api_key()
        if not key:
            raise SystemExit("Set OPENAI_API_KEY to use the OpenAI provider.")
        self._client = OpenAI(api_key=key)

    def supports_native_tools(self) -> bool:
        return True

    def _to_openai_messages(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        for m in messages:
            if m["role"] == "tool":
                out.append({"role": "tool", "content": m.get("content", ""),
                            "tool_call_id": m.get("tool_call_id")})
            elif m["role"] == "assistant" and m.get("tool_calls"):
                out.append({
                    "role": "assistant",
                    "content": m.get("content") or None,
                    "tool_calls": [{
                        "id": tc["id"], "type": "function",
                        "function": {"name": tc["function"]["name"],
                                     "arguments": tc["function"]["arguments"]},
                    } for tc in m["tool_calls"]],
                })
            else:
                out.append({"role": m["role"], "content": m.get("content", "")})
        return out

    def chat(self, messages, tools=None, temperature=0.1, max_tokens=None) -> ModelTurn:
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": self._to_openai_messages(messages),
            "temperature": temperature,
        }
        if max_tokens:
            kwargs["max_tokens"] = max_tokens
        if tools:
            kwargs["tools"] = [t.to_openai() for t in tools]
            kwargs["tool_choice"] = "auto"

        resp = self._client.chat.completions.create(**kwargs)
        choice = resp.choices[0].message

        tool_calls = []
        for tc in (choice.tool_calls or []):
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}
            tool_calls.append(ToolCall(id=tc.id, name=tc.function.name, arguments=args))

        return ModelTurn(text=choice.content, tool_calls=tool_calls, raw=choice)
