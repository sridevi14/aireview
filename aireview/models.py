"""Shared data structures for findings."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

SEVERITIES = ["critical", "high", "medium", "low", "info"]
CATEGORIES = ["correctness", "security", "style", "performance"]


@dataclass
class Finding:
    file: str
    line: int | None
    severity: str
    category: str
    title: str
    body: str
    suggestion: str | None = None      # replacement code for a GitHub suggestion block

    # Filled in by the verifier:
    verified: bool | None = None
    confidence: float | None = None
    verifier_note: str = ""

    @staticmethod
    def from_dict(d: dict[str, Any], default_file: str) -> "Finding":
        sev = str(d.get("severity", "medium")).lower()
        cat = str(d.get("category", "correctness")).lower()
        line = d.get("line")
        try:
            line = int(line) if line is not None else None
        except (TypeError, ValueError):
            line = None
        return Finding(
            file=d.get("file") or default_file,
            line=line,
            severity=sev if sev in SEVERITIES else "medium",
            category=cat if cat in CATEGORIES else "correctness",
            title=str(d.get("title", "")).strip() or "(untitled finding)",
            body=str(d.get("body", "")).strip(),
            suggestion=(str(d["suggestion"]) if d.get("suggestion") else None),
        )

    def severity_rank(self) -> int:
        return SEVERITIES.index(self.severity) if self.severity in SEVERITIES else 2
