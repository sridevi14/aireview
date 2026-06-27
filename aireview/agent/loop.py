"""The agent tool-calling loop.

Two execution paths, chosen by ``provider.supports_native_tools()``:
  * native  — provider returns structured tool_calls; we execute and feed back.
  * ReAct    — we describe tools in the prompt and parse JSON actions ourselves.

Both return the model's final free-text answer; the caller parses it (the
review/verify prompts ask for JSON).
"""
from __future__ import annotations

import json
from typing import Any, Callable

from ..providers.base import LLMProvider, ToolSpec

ToolHandlers = dict[str, Callable[[dict[str, Any]], str]]


def run_agent(provider: LLMProvider, system: str, user: str,
              tools: list[ToolSpec], handlers: ToolHandlers,
              max_iterations: int = 8, max_tokens: int | None = None,
              on_event: Callable[[str], None] | None = None) -> str:
    if provider.supports_native_tools():
        return _native_loop(provider, system, user, tools, handlers,
                            max_iterations, max_tokens, on_event)
    return _react_loop(provider, system, user, tools, handlers,
                       max_iterations, max_tokens, on_event)


def _emit(on_event, msg: str) -> None:
    if on_event:
        on_event(msg)


# --- native function-calling -------------------------------------------------

def _native_loop(provider, system, user, tools, handlers,
                 max_iterations, max_tokens, on_event) -> str:
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
    for _ in range(max_iterations):
        turn = provider.chat(messages, tools=tools, max_tokens=max_tokens)
        if not turn.tool_calls:
            return turn.text or ""
        messages.append({
            "role": "assistant",
            "content": turn.text or "",
            "tool_calls": [{
                "id": tc.id, "type": "function",
                "function": {"name": tc.name, "arguments": json.dumps(tc.arguments)},
            } for tc in turn.tool_calls],
        })
        for tc in turn.tool_calls:
            _emit(on_event, f"{tc.name}({_short(tc.arguments)})")
            result = _dispatch(handlers, tc.name, tc.arguments)
            messages.append({"role": "tool", "tool_call_id": tc.id, "content": result})
    # Force a final answer without tools.
    messages.append({"role": "user",
                     "content": "Stop using tools. Give your final answer now."})
    return provider.chat(messages, tools=None, max_tokens=max_tokens).text or ""


# --- ReAct JSON fallback -----------------------------------------------------

_REACT_INSTRUCTIONS = """You can use tools to inspect the codebase. Respond with \
EXACTLY ONE JSON object and nothing else, in one of these two shapes:

To call a tool:
{{"thought": "why", "action": {{"tool": "<tool_name>", "args": {{...}}}}}}

To finish:
{{"thought": "why", "final": <your final answer>}}

Available tools:
{tool_docs}

Rules: output only the JSON object, no markdown fences, no prose around it."""


def _react_loop(provider, system, user, tools, handlers,
                max_iterations, max_tokens, on_event) -> str:
    tool_docs = "\n".join(
        f"- {t.name}: {t.description} args={list(t.parameters.get('properties', {}))}"
        for t in tools)
    sys = system + "\n\n" + _REACT_INSTRUCTIONS.format(tool_docs=tool_docs)
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": sys},
        {"role": "user", "content": user},
    ]
    for _ in range(max_iterations):
        raw = provider.chat(messages, tools=None, max_tokens=max_tokens).text or ""
        obj = _extract_json(raw)
        if obj is None:
            messages.append({"role": "assistant", "content": raw})
            messages.append({"role": "user",
                             "content": "That was not valid JSON. Respond with one JSON object only."})
            continue
        if "final" in obj:
            final = obj["final"]
            return final if isinstance(final, str) else json.dumps(final)
        action = obj.get("action") or {}
        name = action.get("tool", "")
        args = action.get("args", {}) or {}
        _emit(on_event, f"{name}({_short(args)})")
        result = _dispatch(handlers, name, args)
        messages.append({"role": "assistant", "content": raw})
        messages.append({"role": "user", "content": f"Observation:\n{result}"})
    messages.append({"role": "user",
                     "content": 'Give your final answer now as {"final": ...}.'})
    raw = provider.chat(messages, tools=None, max_tokens=max_tokens).text or ""
    obj = _extract_json(raw)
    if obj and "final" in obj:
        f = obj["final"]
        return f if isinstance(f, str) else json.dumps(f)
    return raw


# --- helpers -----------------------------------------------------------------

def _dispatch(handlers: ToolHandlers, name: str, args: dict[str, Any]) -> str:
    fn = handlers.get(name)
    if fn is None:
        return f"(unknown tool: {name})"
    try:
        return str(fn(args))
    except Exception as e:  # tools must never crash the loop
        return f"(tool error: {e})"


def _short(args: dict[str, Any]) -> str:
    s = json.dumps(args)
    return s if len(s) <= 80 else s[:77] + "..."


def _extract_json(text: str) -> dict[str, Any] | None:
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
    # Try whole string, then the first {...} span.
    for candidate in (text, _first_brace_span(text)):
        if not candidate:
            continue
        try:
            obj = json.loads(candidate)
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            continue
    return None


def _first_brace_span(text: str) -> str | None:
    start = text.find("{")
    if start < 0:
        return None
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    return None
