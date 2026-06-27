"""Adversarial self-verification pass.

Each finding is re-checked by an agent that tries to DISPROVE it against the
real code. Findings the verifier judges not-real, or below the confidence
threshold, are dropped. The verifier may use a different (often stronger)
model than the reviewer.
"""
from __future__ import annotations

import json
from typing import Callable

from . import prompts
from .agent.loop import run_agent
from .agent.tools import ToolContext, build_tools
from .config import Config
from .git_repo import RepoCheckout
from .models import Finding
from .providers.base import LLMProvider


def _parse_verdict(raw: str) -> dict:
    raw = raw.strip()
    if raw.startswith("```"):
        raw = raw.strip("`")
        if raw.lower().startswith("json"):
            raw = raw[4:]
    start = raw.find("{")
    end = raw.rfind("}")
    if start < 0 or end < start:
        return {}
    try:
        d = json.loads(raw[start:end + 1])
        return d if isinstance(d, dict) else {}
    except json.JSONDecodeError:
        return {}


def verify_findings(provider: LLMProvider, checkout: RepoCheckout, cfg: Config,
                    findings: list[Finding],
                    on_finding: Callable[[Finding, int, int], None] | None = None,
                    on_event: Callable[[str], None] | None = None) -> list[Finding]:
    diff_by_file = {f.path: f.patch for f in checkout.files}
    ctx = ToolContext(checkout.repo_dir, checkout.base_dir, checkout.head_dir, diff_by_file)
    specs, handlers = build_tools(ctx)
    system = prompts.verify_system()

    kept: list[Finding] = []
    total = len(findings)
    for idx, f in enumerate(findings, 1):
        if on_finding:
            on_finding(f, idx, total)
        raw = run_agent(provider, system, prompts.verify_user(f), specs, handlers,
                        max_iterations=max(4, cfg.max_agent_iterations // 2),
                        max_tokens=cfg.max_tokens_per_file,
                        on_event=on_event)
        verdict = _parse_verdict(raw)
        is_real = bool(verdict.get("is_real", False))
        try:
            conf = float(verdict.get("confidence", 0.0))
        except (TypeError, ValueError):
            conf = 0.0
        f.verified = is_real
        f.confidence = conf
        f.verifier_note = str(verdict.get("reasoning", ""))[:500]
        new_sev = str(verdict.get("corrected_severity", "")).lower()
        if new_sev in ("critical", "high", "medium", "low", "info"):
            f.severity = new_sev
        if is_real and conf >= cfg.min_confidence:
            kept.append(f)
    kept.sort(key=lambda x: (x.severity_rank(), -(x.confidence or 0)))
    return kept
