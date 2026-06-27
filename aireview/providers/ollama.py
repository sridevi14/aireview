"""Ollama provider (default). Talks to the local Ollama HTTP API.

Tool-calling support varies by model. We probe lazily: if the first tools
request errors or returns no tool_calls when we expected them, the agent loop
can fall back to ReAct JSON (driven by ``supports_native_tools``).
"""
from __future__ import annotations

import json
import uuid
from typing import Any

import requests

from .base import LLMProvider, ModelTurn, ToolCall, ToolSpec

# Models known to handle native tool-calling well in Ollama.
_TOOL_CAPABLE_HINTS = ("qwen2.5", "qwen3", "llama3.1", "llama3.2", "llama3.3",
                       "mistral", "mixtral", "firefunction", "command-r")


class OllamaProvider(LLMProvider):
    name = "ollama"

    def __init__(self, model: str, host: str = "http://localhost:11434"):
        super().__init__(model)
        self.host = host.rstrip("/")

    def supports_native_tools(self) -> bool:
        m = self.model.lower()
        return any(h in m for h in _TOOL_CAPABLE_HINTS)

    def _messages_to_ollama(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        for m in messages:
            role = m["role"]
            if role == "tool":
                out.append({"role": "tool", "content": m.get("content", "")})
            elif role == "assistant" and m.get("tool_calls"):
                out.append({
                    "role": "assistant",
                    "content": m.get("content", "") or "",
                    "tool_calls": m["tool_calls"],
                })
            else:
                out.append({"role": role, "content": m.get("content", "")})
        return out

    def chat(self, messages, tools=None, temperature=0.1, max_tokens=None) -> ModelTurn:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": self._messages_to_ollama(messages),
            "stream": False,
            "options": {"temperature": temperature},
        }
        if max_tokens:
            payload["options"]["num_predict"] = max_tokens
        if tools and self.supports_native_tools():
            payload["tools"] = [t.to_ollama() for t in tools]

        try:
            resp = requests.post(f"{self.host}/api/chat", json=payload, timeout=600)
            resp.raise_for_status()
        except requests.exceptions.ConnectionError as e:
            raise SystemExit(
                f"Could not reach Ollama at {self.host}. Is it running? "
                f"Start it with `ollama serve` and pull the model with "
                f"`ollama pull {self.model}`.\n  ({e})")
        data = resp.json()
        msg = data.get("message", {}) or {}

        tool_calls = []
        for tc in msg.get("tool_calls", []) or []:
            fn = tc.get("function", {})
            args = fn.get("arguments", {})
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {}
            tool_calls.append(ToolCall(
                id=tc.get("id") or f"call_{uuid.uuid4().hex[:8]}",
                name=fn.get("name", ""), arguments=args))

        return ModelTurn(text=msg.get("content") or None,
                         tool_calls=tool_calls, raw=msg)
