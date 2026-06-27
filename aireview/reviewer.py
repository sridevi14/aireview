"""Per-file review driver: runs the review agent over each changed file."""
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


def _parse_findings(raw: str, default_file: str) -> list[Finding]:
    raw = raw.strip()
    if raw.startswith("```"):
        raw = raw.strip("`")
        if raw.lower().startswith("json"):
            raw = raw[4:]
    # Find the first JSON array in the text.
    start = raw.find("[")
    end = raw.rfind("]")
    if start < 0 or end < start:
        return []
    try:
        data = json.loads(raw[start:end + 1])
    except json.JSONDecodeError:
        return []
    if not isinstance(data, list):
        return []
    out = []
    for item in data:
        if isinstance(item, dict):
            out.append(Finding.from_dict(item, default_file))
    return out


def review_pr(provider: LLMProvider, checkout: RepoCheckout, cfg: Config,
              extra_rules: str = "",
              on_file: Callable[[str, int], None] | None = None,
              on_event: Callable[[str], None] | None = None) -> list[Finding]:
    diff_by_file = {f.path: f.patch for f in checkout.files}
    ctx = ToolContext(checkout.repo_dir, checkout.base_dir, checkout.head_dir, diff_by_file)
    specs, handlers = build_tools(ctx)
    system = prompts.review_system(cfg.scopes, extra_rules)

    findings: list[Finding] = []
    reviewable = [f for f in checkout.files if f.status != "D" and f.patch]
    for idx, cf in enumerate(reviewable, 1):
        if on_file:
            on_file(cf.path, idx)
        user = prompts.review_user(cf.path, cf.patch[:cfg.max_tokens_per_file * 4])
        raw = run_agent(provider, system, user, specs, handlers,
                        max_iterations=cfg.max_agent_iterations,
                        max_tokens=cfg.max_tokens_per_file,
                        on_event=on_event)
        findings.extend(_parse_findings(raw, cf.path))
    return findings
