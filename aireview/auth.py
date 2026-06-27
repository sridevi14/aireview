"""GitHub OAuth Device Flow.

First run: prints a short code, opens the browser to GitHub's device page, the
user clicks Authorize, and we poll for the token. The token is cached in
~/.aireview/token.json so subsequent runs are silent. No client secret needed —
a device-flow Client ID is public.
"""
from __future__ import annotations

import json
import time
import webbrowser

import requests
from rich.console import Console

from . import config

console = Console()

_DEVICE_CODE_URL = "https://github.com/login/device/code"
_TOKEN_URL = "https://github.com/login/oauth/access_token"
_HEADERS = {"Accept": "application/json"}


def _load_cached_token() -> str | None:
    if config.TOKEN_PATH.exists():
        try:
            data = json.loads(config.TOKEN_PATH.read_text(encoding="utf-8"))
            return data.get("access_token")
        except (json.JSONDecodeError, OSError):
            return None
    return None


def _save_token(token: str) -> None:
    config.HOME_DIR.mkdir(parents=True, exist_ok=True)
    config.TOKEN_PATH.write_text(json.dumps({"access_token": token}), encoding="utf-8")
    try:
        config.TOKEN_PATH.chmod(0o600)  # best-effort on POSIX; no-op on Windows
    except OSError:
        pass


def logout() -> None:
    if config.TOKEN_PATH.exists():
        config.TOKEN_PATH.unlink()


def _verify_token(token: str) -> bool:
    try:
        r = requests.get("https://api.github.com/user",
                         headers={"Authorization": f"Bearer {token}",
                                  "Accept": "application/vnd.github+json"},
                         timeout=15)
        return r.status_code == 200
    except requests.RequestException:
        return False


def _device_flow(client_id: str) -> str:
    if client_id == config.DEFAULT_GITHUB_CLIENT_ID:
        raise SystemExit(
            "No GitHub OAuth Client ID configured.\n"
            "Register a free OAuth App (Settings > Developer settings > OAuth Apps,\n"
            "check 'Enable Device Flow'), then set GITHUB_CLIENT_ID env var or edit\n"
            "DEFAULT_GITHUB_CLIENT_ID in aireview/config.py. See README for steps.")

    r = requests.post(_DEVICE_CODE_URL, headers=_HEADERS,
                      data={"client_id": client_id, "scope": config.GITHUB_SCOPES},
                      timeout=30)
    r.raise_for_status()
    d = r.json()
    device_code = d["device_code"]
    user_code = d["user_code"]
    verification_uri = d["verification_uri"]
    interval = int(d.get("interval", 5))
    expires_in = int(d.get("expires_in", 900))

    console.print()
    console.print("[bold]Sign in to GitHub[/bold]")
    console.print(f"  1. Your one-time code:  [bold cyan]{user_code}[/bold cyan]")
    console.print(f"  2. Opening [link]{verification_uri}[/link] in your browser…")
    console.print("  3. Paste the code and click [bold]Authorize[/bold].\n")
    try:
        webbrowser.open(verification_uri)
    except Exception:
        pass

    deadline = time.time() + expires_in
    with console.status("Waiting for authorization…", spinner="dots"):
        while time.time() < deadline:
            time.sleep(interval)
            tr = requests.post(_TOKEN_URL, headers=_HEADERS, data={
                "client_id": client_id,
                "device_code": device_code,
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
            }, timeout=30)
            td = tr.json()
            if "access_token" in td:
                return td["access_token"]
            err = td.get("error")
            if err == "authorization_pending":
                continue
            if err == "slow_down":
                interval += int(td.get("interval", 5))
                continue
            if err in ("expired_token", "access_denied"):
                raise SystemExit(f"Authorization failed: {err}")
    raise SystemExit("Authorization timed out. Please try again.")


def get_token(cfg: config.Config, force: bool = False) -> str:
    """Return a valid GitHub token, running the device flow if needed."""
    if not force:
        cached = _load_cached_token()
        if cached and _verify_token(cached):
            return cached
    token = _device_flow(cfg.github_client_id)
    _save_token(token)
    console.print("[green]✓ Signed in to GitHub.[/green]\n")
    return token
