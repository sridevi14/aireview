"""Read-only context tools the review/verify agents can call.

All paths are resolved inside the HEAD worktree (or BASE for the "before"
version) and sandboxed against traversal. No tool mutates the repo or executes
project code.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from ..providers.base import ToolSpec

MAX_BYTES = 60_000          # cap any single file read
MAX_SEARCH_RESULTS = 40


@dataclass
class ToolContext:
    repo_dir: Path
    base_dir: Path
    head_dir: Path
    diff_by_file: dict[str, str]   # path -> unified patch for the PR


def _safe_path(root: Path, rel: str) -> Path:
    p = (root / rel).resolve()
    root_r = root.resolve()
    if root_r != p and root_r not in p.parents:
        raise ValueError(f"Path escapes repository: {rel}")
    return p


def _read(root: Path, path: str, start: int | None, end: int | None) -> str:
    p = _safe_path(root, path)
    if not p.is_file():
        return f"(no such file: {path})"
    text = p.read_text(encoding="utf-8", errors="replace")[:MAX_BYTES]
    lines = text.splitlines()
    if start is None and end is None:
        body = lines
        offset = 1
    else:
        s = max(1, start or 1)
        e = min(len(lines), end or len(lines))
        body = lines[s - 1:e]
        offset = s
    return "\n".join(f"{offset + i}\t{ln}" for i, ln in enumerate(body)) or "(empty)"


def _ripgrep(root: Path, query: str, regex: bool) -> str:
    rg = shutil.which("rg")
    if rg:
        args = [rg, "--line-number", "--no-heading", "--color=never",
                "--max-count=5", "-m", str(MAX_SEARCH_RESULTS)]
        if not regex:
            args.append("--fixed-strings")
        args += [query, str(root)]
        proc = subprocess.run(args, capture_output=True, text=True)
        out = proc.stdout.strip()
        return _trim_results(root, out) if out else "(no matches)"
    return _py_search(root, query, regex)


def _py_search(root: Path, query: str, regex: bool) -> str:
    pat = re.compile(query if regex else re.escape(query))
    results: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in (".git", "node_modules", ".venv", "dist", "build")]
        for fn in filenames:
            fp = Path(dirpath) / fn
            try:
                for i, line in enumerate(fp.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                    if pat.search(line):
                        rel = fp.relative_to(root)
                        results.append(f"{rel}:{i}:{line.strip()[:200]}")
                        if len(results) >= MAX_SEARCH_RESULTS:
                            return "\n".join(results)
            except OSError:
                continue
    return "\n".join(results) if results else "(no matches)"


def _trim_results(root: Path, out: str) -> str:
    lines = out.splitlines()[:MAX_SEARCH_RESULTS]
    rebased = []
    for ln in lines:
        try:
            rebased.append(str(Path(ln).relative_to(root)))
        except ValueError:
            rebased.append(ln)
    return "\n".join(rebased)


def _list_dir(root: Path, path: str) -> str:
    p = _safe_path(root, path or ".")
    if not p.is_dir():
        return f"(not a directory: {path})"
    entries = []
    for child in sorted(p.iterdir()):
        if child.name == ".git":
            continue
        entries.append(child.name + ("/" if child.is_dir() else ""))
    return "\n".join(entries) or "(empty directory)"


def _find_definition(root: Path, symbol: str) -> str:
    # Heuristic, language-agnostic: common definition keywords + the symbol.
    pattern = (rf"(def|class|func|function|fn|interface|struct|type|const|"
               rf"let|var|public|private|protected|static)\s+{re.escape(symbol)}\b")
    return _ripgrep(root, pattern, regex=True)


def _git_blame(repo_dir: Path, head_dir: Path, path: str, line: int) -> str:
    p = _safe_path(head_dir, path)
    try:
        rel = p.relative_to(head_dir)
    except ValueError:
        return "(invalid path)"
    proc = subprocess.run(
        ["git", "blame", "-L", f"{line},{line}", "--", str(rel)],
        cwd=str(head_dir), capture_output=True, text=True)
    return proc.stdout.strip() or proc.stderr.strip() or "(no blame info)"


# --- Tool registry -----------------------------------------------------------

def build_tools(ctx: ToolContext) -> tuple[list[ToolSpec], dict[str, Callable[[dict[str, Any]], str]]]:
    specs = [
        ToolSpec("read_file", "Read a file from the PR (head) version. Optionally a line range.", {
            "type": "object", "properties": {
                "path": {"type": "string"},
                "start_line": {"type": "integer"},
                "end_line": {"type": "integer"}},
            "required": ["path"]}),
        ToolSpec("read_base_file", "Read the BEFORE (base branch) version of a file, to compare with the change.", {
            "type": "object", "properties": {
                "path": {"type": "string"},
                "start_line": {"type": "integer"},
                "end_line": {"type": "integer"}},
            "required": ["path"]}),
        ToolSpec("search_code", "Search the codebase for a string or regex. Returns path:line:match.", {
            "type": "object", "properties": {
                "query": {"type": "string"},
                "regex": {"type": "boolean", "description": "treat query as regex (default false)"}},
            "required": ["query"]}),
        ToolSpec("list_dir", "List entries in a directory of the repo.", {
            "type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}),
        ToolSpec("find_definition", "Find where a symbol (function/class/var) is defined.", {
            "type": "object", "properties": {"symbol": {"type": "string"}}, "required": ["symbol"]}),
        ToolSpec("git_blame", "Show git blame for a specific line of a file.", {
            "type": "object", "properties": {
                "path": {"type": "string"}, "line": {"type": "integer"}},
            "required": ["path", "line"]}),
        ToolSpec("get_diff", "Get the PR diff. Pass a path for one file, or omit for all changed files.", {
            "type": "object", "properties": {"path": {"type": "string"}}}),
    ]

    def read_file(a): return _read(ctx.head_dir, a["path"], a.get("start_line"), a.get("end_line"))
    def read_base_file(a): return _read(ctx.base_dir, a["path"], a.get("start_line"), a.get("end_line"))
    def search_code(a): return _ripgrep(ctx.head_dir, a["query"], bool(a.get("regex", False)))
    def list_dir(a): return _list_dir(ctx.head_dir, a.get("path", "."))
    def find_definition(a): return _find_definition(ctx.head_dir, a["symbol"])
    def git_blame(a): return _git_blame(ctx.repo_dir, ctx.head_dir, a["path"], int(a.get("line", 1)))

    def get_diff(a):
        path = a.get("path")
        if path:
            return ctx.diff_by_file.get(path, f"(no diff for {path})")
        joined = "\n".join(f"--- {p} ---\n{d}" for p, d in ctx.diff_by_file.items())
        return joined[:MAX_BYTES]

    handlers: dict[str, Callable[[dict[str, Any]], str]] = {
        "read_file": read_file,
        "read_base_file": read_base_file,
        "search_code": search_code,
        "list_dir": list_dir,
        "find_definition": find_definition,
        "git_blame": git_blame,
        "get_diff": get_diff,
    }
    return specs, handlers
