"""Local git layer: clone (cached), fetch base+head, set up worktrees, diff.

We keep one cached clone per repo under ~/.aireview/repos and create two
worktrees so the BASE and HEAD trees are both on disk simultaneously. The agent
reads either tree; review focuses on `git diff base...head` (changes the PR
introduces relative to the merge base).
"""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse, urlunparse

from . import config
from .github_client import PullRequest

_BASE_REF = "refs/aireview/base"
_HEAD_REF = "refs/aireview/head"


@dataclass
class Hunk:
    new_start: int
    new_lines: list[int]   # new-side line numbers that are added/modified


@dataclass
class ChangedFile:
    path: str
    status: str            # A, M, D, R
    patch: str             # unified diff text for this file
    changed_lines: list[int] = field(default_factory=list)  # new-side lines


@dataclass
class RepoCheckout:
    repo_dir: Path
    base_dir: Path         # worktree at base
    head_dir: Path         # worktree at head
    base_sha: str
    head_sha: str
    files: list[ChangedFile]


def _run(args: list[str], cwd: Path | None = None) -> str:
    proc = subprocess.run(args, cwd=str(cwd) if cwd else None,
                          capture_output=True, text=True)
    if proc.returncode != 0:
        # Avoid leaking tokens embedded in URLs.
        safe = " ".join(a if "@" not in a else "<url>" for a in args)
        raise RuntimeError(f"git failed: {safe}\n{proc.stderr.strip()}")
    return proc.stdout


def _auth_url(url: str, token: str) -> str:
    """Embed the token into an https clone URL for non-interactive auth."""
    p = urlparse(url)
    if p.scheme != "https":
        return url
    netloc = f"x-access-token:{token}@{p.hostname}"
    if p.port:
        netloc += f":{p.port}"
    return urlunparse((p.scheme, netloc, p.path, "", "", ""))


def ensure_git_available() -> None:
    try:
        _run(["git", "--version"])
    except (FileNotFoundError, RuntimeError):
        raise SystemExit("git is required but was not found on PATH.")


def prepare(pr: PullRequest, owner: str, repo: str, token: str) -> RepoCheckout:
    ensure_git_available()
    config.REPOS_DIR.mkdir(parents=True, exist_ok=True)
    slug = f"{owner}__{repo}"
    repo_dir = config.REPOS_DIR / slug
    base_dir = config.REPOS_DIR / f"{slug}__base"
    head_dir = config.REPOS_DIR / f"{slug}__head"

    origin = _auth_url(pr.clone_url, token)
    if not (repo_dir / ".git").exists():
        _run(["git", "clone", "--filter=blob:none", "--no-checkout", origin, str(repo_dir)])
    else:
        _run(["git", "remote", "set-url", "origin", origin], cwd=repo_dir)

    # Fork-aware: head may live in another repo.
    head_remote = "origin"
    if pr.head_clone_url != pr.clone_url:
        head_remote = "prhead"
        if _remote_exists(repo_dir, head_remote):
            _run(["git", "remote", "set-url", head_remote, _auth_url(pr.head_clone_url, token)], cwd=repo_dir)
        else:
            _run(["git", "remote", "add", head_remote, _auth_url(pr.head_clone_url, token)], cwd=repo_dir)

    _run(["git", "fetch", "--force", "origin", f"{pr.base_ref}:{_BASE_REF}"], cwd=repo_dir)
    _run(["git", "fetch", "--force", head_remote, f"{pr.head_ref}:{_HEAD_REF}"], cwd=repo_dir)

    base_sha = _run(["git", "rev-parse", _BASE_REF], cwd=repo_dir).strip()
    head_sha = _run(["git", "rev-parse", _HEAD_REF], cwd=repo_dir).strip()

    _reset_worktree(repo_dir, base_dir, base_sha)
    _reset_worktree(repo_dir, head_dir, head_sha)

    files = _diff_files(repo_dir, base_sha, head_sha)
    return RepoCheckout(repo_dir, base_dir, head_dir, base_sha, head_sha, files)


def _remote_exists(repo_dir: Path, name: str) -> bool:
    return name in _run(["git", "remote"], cwd=repo_dir).split()


def _reset_worktree(repo_dir: Path, wt_dir: Path, sha: str) -> None:
    if wt_dir.exists():
        # Detach & move worktree to the requested sha.
        try:
            _run(["git", "worktree", "remove", "--force", str(wt_dir)], cwd=repo_dir)
        except RuntimeError:
            pass
    _run(["git", "worktree", "prune"], cwd=repo_dir)
    _run(["git", "worktree", "add", "--force", "--detach", str(wt_dir), sha], cwd=repo_dir)


def _diff_files(repo_dir: Path, base_sha: str, head_sha: str) -> list[ChangedFile]:
    raw = _run(["git", "diff", "--unified=3", "--no-color",
                f"{base_sha}...{head_sha}"], cwd=repo_dir)
    return _parse_unified_diff(raw)


_FILE_RE = re.compile(r"^diff --git a/(.+?) b/(.+)$")
_HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def _parse_unified_diff(text: str) -> list[ChangedFile]:
    files: list[ChangedFile] = []
    cur: ChangedFile | None = None
    new_lineno = 0
    lines = text.splitlines(keepends=True)
    buf: list[str] = []

    def flush():
        nonlocal cur, buf
        if cur is not None:
            cur.patch = "".join(buf)
            files.append(cur)
        buf = []

    for line in lines:
        m = _FILE_RE.match(line.rstrip("\n"))
        if m:
            flush()
            path = m.group(2)
            cur = ChangedFile(path=path, status="M", patch="", changed_lines=[])
            buf = [line]
            continue
        if cur is None:
            continue
        buf.append(line)
        stripped = line.rstrip("\n")
        if stripped.startswith("new file"):
            cur.status = "A"
        elif stripped.startswith("deleted file"):
            cur.status = "D"
        elif stripped.startswith("rename from") or stripped.startswith("rename to"):
            cur.status = "R"
        hm = _HUNK_RE.match(stripped)
        if hm:
            new_lineno = int(hm.group(1))
            continue
        if stripped.startswith("+++") or stripped.startswith("---"):
            continue
        if stripped.startswith("+"):
            cur.changed_lines.append(new_lineno)
            new_lineno += 1
        elif stripped.startswith("-"):
            pass  # removed line: new-side line number does not advance
        elif stripped.startswith("\\"):
            pass  # "\ No newline at end of file"
        else:
            new_lineno += 1
    flush()
    return files
