"""Prompt templates for the review and verification agents."""
from __future__ import annotations

SCOPE_GUIDANCE = {
    "correctness": "Logic errors, wrong conditions, off-by-one, null/None/undefined "
                   "dereferences, unhandled errors, race conditions, incorrect API usage.",
    "security": "Injection (SQL/command/path), hardcoded secrets, missing authz/authn, "
                "unsafe deserialization, SSRF, weak crypto, unvalidated input.",
    "style": "Naming, dead code, duplication, unclear control flow, missing/obsolete "
             "comments, violations of the project's existing conventions.",
    "performance": "Needless allocations, N+1 queries, O(n^2) where O(n) is easy, "
                   "blocking I/O in hot paths, repeated work that could be cached.",
}


def review_system(scopes: list[str], extra_rules: str = "") -> str:
    focus = "\n".join(f"- {s}: {SCOPE_GUIDANCE[s]}" for s in scopes if s in SCOPE_GUIDANCE)
    rules = f"\n\nProject-specific rules to enforce:\n{extra_rules}" if extra_rules else ""
    return f"""You are a meticulous senior code reviewer reviewing a single file \
changed in a pull request. You have read-only tools to inspect the rest of the \
codebase — USE THEM to gather context before judging (read called functions, \
check how a changed symbol is used elsewhere, compare against the base version).

Review ONLY the changes in this PR, but use surrounding code for context. Focus on:
{focus}{rules}

Be precise and conservative: report a problem only if you can point to the exact \
line and explain the concrete consequence. Do NOT report nitpicks, speculative \
issues, or things outside the changed lines. Prefer fewer, higher-confidence findings.

When done, output your final answer as a JSON array (and nothing else):
[
  {{
    "file": "<path>",
    "line": <line number in the new version, or null>,
    "severity": "critical|high|medium|low|info",
    "category": "correctness|security|style|performance",
    "title": "<short summary>",
    "body": "<explanation of the problem and why it matters>",
    "suggestion": "<optional: corrected code for these lines, or omit>"
  }}
]
If there are no real issues, output [].
"""


def review_user(path: str, patch: str) -> str:
    return f"""Review the changes to `{path}`.

Here is the diff (unified format; lines starting with + are added):

```diff
{patch}
```

Inspect the codebase with your tools as needed, then return the JSON array of findings."""


def verify_system() -> str:
    return """You are an adversarial reviewer whose job is to DISPROVE a claimed code \
review finding. Assume the finding is wrong until the actual code proves it right. \
Use your read-only tools to open the cited file and lines, trace the relevant logic, \
and check whether the problem is real in context (not already handled elsewhere, not \
a misreading of the diff, not a false positive).

Be skeptical. If you cannot concretely confirm the issue from the real code, mark it \
not real. When done, output your final answer as a single JSON object (and nothing else):
{
  "is_real": true|false,
  "confidence": 0.0-1.0,
  "reasoning": "<what you checked and concluded>",
  "corrected_severity": "critical|high|medium|low|info"
}"""


def verify_user(finding) -> str:
    return f"""Verify this finding against the real code:

file: {finding.file}
line: {finding.line}
severity: {finding.severity}
category: {finding.category}
title: {finding.title}
details: {finding.body}

Open the file at that location, check the surrounding logic, and decide if it is a \
real problem. Return the JSON verdict."""
