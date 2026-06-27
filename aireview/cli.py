"""aireview command-line entry point."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

import questionary
import typer
from rich.console import Console

from . import auth, config, output
from .github_client import GitHubClient
from .providers import get_provider

app = typer.Typer(add_completion=False, help="Local AI code reviewer for GitHub PRs.")
console = Console()


# --- selection helpers -------------------------------------------------------

def _parse_repo(s: str) -> tuple[str, str]:
    if "/" not in s:
        raise typer.BadParameter("--repo must be 'owner/name'")
    owner, name = s.split("/", 1)
    return owner.strip(), name.strip()


def _pick_repo(gh: GitHubClient) -> tuple[str, str]:
    with console.status("Loading your repositories…"):
        repos = gh.list_repos()
    if not repos:
        raise SystemExit("No accessible repositories found.")
    choice = questionary.select(
        "Pick a repository:",
        choices=[questionary.Choice(title=r["full_name"], value=r["full_name"])
                 for r in repos]).ask()
    if not choice:
        raise SystemExit("Cancelled.")
    return _parse_repo(choice)


def _pick_pr(gh: GitHubClient, owner: str, repo: str) -> int:
    with console.status(f"Loading open PRs for {owner}/{repo}…"):
        prs = gh.list_open_prs(owner, repo)
    if not prs:
        raise SystemExit(f"No open pull requests in {owner}/{repo}.")
    choice = questionary.select(
        "Pick a pull request:",
        choices=[questionary.Choice(
            title=f"#{p['number']}  {p['title']}  ({p['user']['login']} → {p['base']['ref']})",
            value=p["number"]) for p in prs]).ask()
    if choice is None:
        raise SystemExit("Cancelled.")
    return int(choice)


# --- core flow ---------------------------------------------------------------

def _run_review(repo: Optional[str], pr: Optional[int], provider: Optional[str],
                model: Optional[str], verifier_provider: Optional[str],
                verifier_model: Optional[str], no_verify: bool,
                post: Optional[bool], scopes: Optional[str],
                min_confidence: Optional[float]) -> None:
    # Lazy imports keep `aireview login` fast and avoid importing git layer early.
    from . import git_repo, reviewer, verifier

    overrides = {
        "provider": provider, "model": model,
        "verifier_provider": verifier_provider, "verifier_model": verifier_model,
        "verify": (not no_verify) if no_verify else None,
        "scopes": [s.strip() for s in scopes.split(",")] if scopes else None,
        "min_confidence": min_confidence,
    }
    cfg = config.load_config(repo_root=Path.cwd(), cli_overrides=overrides)

    token = auth.get_token(cfg)
    gh = GitHubClient(token)
    console.print(f"Signed in as [bold]{gh.whoami()}[/bold].")

    if repo:
        owner, name = _parse_repo(repo)
    else:
        owner, name = _pick_repo(gh)
    number = pr if pr is not None else _pick_pr(gh, owner, name)

    pr_obj = gh.get_pr(owner, name, number)
    console.print(f"\nReviewing [bold]{owner}/{name}#{number}[/]: {pr_obj.title}")
    console.print(f"  base: [cyan]{pr_obj.base_ref}[/]  ←  head: [cyan]{pr_obj.head_ref}[/]\n")

    with console.status("Cloning & preparing worktrees…"):
        checkout = git_repo.prepare(pr_obj, owner, name, token)
    reviewable = [f for f in checkout.files if f.status != "D" and f.patch]
    if not reviewable:
        console.print("[yellow]No reviewable file changes in this PR.[/yellow]")
        return
    console.print(f"Changed files to review: [bold]{len(reviewable)}[/]\n")

    prov = get_provider(cfg.provider, cfg.model, ollama_host=cfg.ollama_host)
    console.print(f"Reviewer: [bold]{cfg.provider}/{cfg.model}[/]"
                  + (" (no native tools → ReAct mode)" if not prov.supports_native_tools() else ""))

    def on_file(path, idx):
        console.print(f"  [{idx}/{len(reviewable)}] reviewing [cyan]{path}[/]…")

    def on_event(msg):
        console.print(f"      [dim]· {msg}[/dim]")

    findings = reviewer.review_pr(prov, checkout, cfg,
                                  on_file=on_file, on_event=on_event)
    console.print(f"\nRaw findings: [bold]{len(findings)}[/]")

    if cfg.verify and findings:
        vprov = get_provider(cfg.verifier_provider or cfg.provider,
                             cfg.verifier_model or cfg.model,
                             ollama_host=cfg.ollama_host)
        console.print(f"Verifying with [bold]{cfg.verifier_provider or cfg.provider}/"
                      f"{cfg.verifier_model or cfg.model}[/] (adversarial)…")

        def on_finding(f, i, total):
            console.print(f"  [{i}/{total}] verifying [cyan]{f.file}:{f.line or '-'}[/] — {f.title}")

        findings = verifier.verify_findings(prov=vprov, checkout=checkout, cfg=cfg,
                                            findings=findings, on_finding=on_finding,
                                            on_event=on_event)
        console.print(f"Confirmed findings: [bold]{len(findings)}[/]\n")

    output.render_report(findings, f"Review of {owner}/{name}#{number}")

    if not findings:
        return

    # --- posting ---
    do_post = post
    if do_post is None:
        do_post = questionary.confirm("Post these findings to the PR?", default=False).ask()
    if not do_post:
        console.print("\n[dim]Not posting. Done.[/dim]")
        return

    selected = output.select_findings_to_post(findings)
    if not selected:
        console.print("[dim]Nothing selected. Done.[/dim]")
        return

    changed_lines = {f.path: set(f.changed_lines) for f in checkout.files}
    summary, inline = output.build_review(selected, changed_lines)
    with console.status("Posting review to GitHub…"):
        gh.post_review(owner, name, number, pr_obj.head_sha, summary, inline)
    console.print(f"[green]✓ Posted {len(selected)} finding(s) to "
                  f"{owner}/{name}#{number}.[/green]")


# --- commands ----------------------------------------------------------------

@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    repo: Optional[str] = typer.Option(None, "--repo", "-r", help="owner/name"),
    pr: Optional[int] = typer.Option(None, "--pr", "-p", help="PR number"),
    provider: Optional[str] = typer.Option(None, help="ollama|openai|anthropic"),
    model: Optional[str] = typer.Option(None, help="Reviewer model id"),
    verifier_provider: Optional[str] = typer.Option(None, help="Verifier provider"),
    verifier_model: Optional[str] = typer.Option(None, help="Verifier model id"),
    no_verify: bool = typer.Option(False, "--no-verify", help="Skip self-verification"),
    post: Optional[bool] = typer.Option(None, "--post/--no-post",
                                        help="Post (or not) without prompting"),
    scopes: Optional[str] = typer.Option(None, help="comma list: correctness,security,style,performance"),
    min_confidence: Optional[float] = typer.Option(None, help="Drop findings below this (0-1)"),
):
    """Review a GitHub PR (default command). Run with no args for interactive mode."""
    if ctx.invoked_subcommand is not None:
        return
    _run_review(repo, pr, provider, model, verifier_provider, verifier_model,
                no_verify, post, scopes, min_confidence)


@app.command()
def login():
    """Sign in to GitHub (device flow) and cache the token."""
    cfg = config.load_config()
    auth.get_token(cfg, force=True)


@app.command()
def logout():
    """Remove the cached GitHub token."""
    auth.logout()
    console.print("Logged out.")


if __name__ == "__main__":
    app()
