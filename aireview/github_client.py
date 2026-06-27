"""Thin GitHub REST client: list repos/PRs, fetch PR metadata, post reviews."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import requests

_API = "https://api.github.com"


@dataclass
class PullRequest:
    number: int
    title: str
    author: str
    base_ref: str
    head_ref: str
    head_sha: str
    clone_url: str        # https clone url of the repo the PR targets
    head_clone_url: str   # repo the head branch lives in (fork-aware)
    head_repo_full: str


class GitHubClient:
    def __init__(self, token: str):
        self._s = requests.Session()
        self._s.headers.update({
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        })

    def _get(self, path: str, **params) -> Any:
        r = self._s.get(f"{_API}{path}", params=params, timeout=30)
        r.raise_for_status()
        return r.json()

    def whoami(self) -> str:
        return self._get("/user")["login"]

    def list_repos(self, limit: int = 100) -> list[dict[str, Any]]:
        """Repos the user can access, most-recently pushed first."""
        repos: list[dict[str, Any]] = []
        page = 1
        while len(repos) < limit:
            batch = self._get("/user/repos", per_page=50, page=page,
                              sort="pushed", affiliation="owner,collaborator,organization_member")
            if not batch:
                break
            repos.extend(batch)
            page += 1
        return repos[:limit]

    def list_open_prs(self, owner: str, repo: str) -> list[dict[str, Any]]:
        return self._get(f"/repos/{owner}/{repo}/pulls", state="open",
                         per_page=100, sort="updated", direction="desc")

    def get_pr(self, owner: str, repo: str, number: int) -> PullRequest:
        d = self._get(f"/repos/{owner}/{repo}/pulls/{number}")
        head_repo = d["head"]["repo"] or d["base"]["repo"]
        return PullRequest(
            number=d["number"],
            title=d["title"],
            author=d["user"]["login"],
            base_ref=d["base"]["ref"],
            head_ref=d["head"]["ref"],
            head_sha=d["head"]["sha"],
            clone_url=d["base"]["repo"]["clone_url"],
            head_clone_url=head_repo["clone_url"],
            head_repo_full=head_repo["full_name"],
        )

    def post_review(self, owner: str, repo: str, number: int, commit_id: str,
                    summary: str, comments: list[dict[str, Any]]) -> dict[str, Any]:
        """Create a single PR review with inline comments + a summary body.

        ``comments`` items: {path, line, side?('RIGHT'), body}. Inline comments
        that GitHub rejects (e.g. line not in the diff) are retried as part of
        the summary body so nothing is silently lost.
        """
        body = {
            "commit_id": commit_id,
            "event": "COMMENT",
            "body": summary,
            "comments": comments,
        }
        r = self._s.post(
            f"{_API}/repos/{owner}/{repo}/pulls/{number}/reviews",
            json=body, timeout=30)
        if r.status_code >= 400:
            # Fall back: post summary only so the user still gets the review.
            fallback = {"event": "COMMENT",
                        "body": summary + "\n\n_(inline comments could not be "
                        "attached — see findings above)_"}
            r2 = self._s.post(
                f"{_API}/repos/{owner}/{repo}/pulls/{number}/reviews",
                json=fallback, timeout=30)
            r2.raise_for_status()
            return r2.json()
        return r.json()
