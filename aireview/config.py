"""Configuration: paths, defaults, and layered config loading.

Config precedence (highest wins):
    CLI flags  >  repo-level .aireview.yml  >  ~/.aireview/config.yml  >  built-in defaults
Environment variables provide secrets (API keys, GitHub client id).
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any

import yaml

# --- Paths -------------------------------------------------------------------
HOME_DIR = Path(os.environ.get("AIREVIEW_HOME", Path.home() / ".aireview"))
REPOS_DIR = HOME_DIR / "repos"
TOKEN_PATH = HOME_DIR / "token.json"
USER_CONFIG_PATH = HOME_DIR / "config.yml"
REPO_CONFIG_NAME = ".aireview.yml"

# --- GitHub OAuth ------------------------------------------------------------
# A device-flow Client ID is NOT a secret and is safe to ship. Register a free
# GitHub OAuth App (with "Enable Device Flow" checked) and put its Client ID
# here, or override with the GITHUB_CLIENT_ID env var. See README.
DEFAULT_GITHUB_CLIENT_ID = "REPLACE_WITH_YOUR_OAUTH_APP_CLIENT_ID"
# 'repo' scope = read private repos + post review comments. Use 'public_repo'
# if you only need public repositories.
GITHUB_SCOPES = "repo read:user"

# --- Defaults ----------------------------------------------------------------
DEFAULT_SCOPES = ["correctness", "security", "style", "performance"]


def _ensure_dirs() -> None:
    HOME_DIR.mkdir(parents=True, exist_ok=True)
    REPOS_DIR.mkdir(parents=True, exist_ok=True)


@dataclass
class Config:
    # Provider / models
    provider: str = "ollama"               # ollama | openai | anthropic
    model: str = "qwen2.5-coder:7b-instruct-q4_K_M"
    # Verifier may use a different (often stronger) provider/model.
    verifier_provider: str | None = None   # None -> same as provider
    verifier_model: str | None = None      # None -> same as model

    ollama_host: str = "http://localhost:11434"

    # Review behaviour
    scopes: list[str] = field(default_factory=lambda: list(DEFAULT_SCOPES))
    max_agent_iterations: int = 8
    max_tokens_per_file: int = 8000
    min_confidence: float = 0.6            # drop verified findings below this
    verify: bool = True

    # Repo / files
    include_globs: list[str] = field(default_factory=list)   # empty = all
    exclude_globs: list[str] = field(default_factory=lambda: [
        "**/*.lock", "**/*.min.js", "**/*.map",
        "**/node_modules/**", "**/dist/**", "**/build/**",
        "**/vendor/**", "**/*.svg", "**/*.png", "**/*.jpg",
    ])
    max_files: int = 50

    # GitHub
    github_client_id: str = field(default_factory=lambda: os.environ.get(
        "GITHUB_CLIENT_ID", DEFAULT_GITHUB_CLIENT_ID))

    def merge(self, overrides: dict[str, Any]) -> "Config":
        data = asdict(self)
        for k, v in overrides.items():
            if v is not None and k in data:
                data[k] = v
        return Config(**data)


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as e:
        raise SystemExit(f"Invalid YAML in {path}: {e}")


def load_config(repo_root: Path | None = None,
                cli_overrides: dict[str, Any] | None = None) -> Config:
    """Build the effective config from all layers."""
    _ensure_dirs()
    cfg = Config()
    cfg = cfg.merge(_load_yaml(USER_CONFIG_PATH))
    if repo_root is not None:
        cfg = cfg.merge(_load_yaml(repo_root / REPO_CONFIG_NAME))
    if cli_overrides:
        cfg = cfg.merge(cli_overrides)
    return cfg


def openai_api_key() -> str | None:
    return os.environ.get("OPENAI_API_KEY")


def anthropic_api_key() -> str | None:
    return os.environ.get("ANTHROPIC_API_KEY")
