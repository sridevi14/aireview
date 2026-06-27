# aireview

A local-first **AI code reviewer** for GitHub pull requests. It logs you into
GitHub, clones the repo, checks out the **base** and **PR head** branches side by
side, and lets an **agent** explore the codebase with read-only tools before it
reviews the diff. Every finding then goes through an **adversarial
self-verification** pass to filter false positives. Runs on a **local Ollama
model** by default — your code never leaves your machine — and can optionally use
OpenAI or Anthropic.

```
GitHub (OAuth device login)
  → pick repo → pick PR
  → clone + git worktrees (base & head on disk)
  → git diff base...head
  → per-file Review Agent  (read_file, search_code, find_definition, git_blame, …)
  → adversarial Verify Agent  (tries to disprove each finding)
  → terminal report → optionally post inline + summary comments
```

## Features

- 🔐 **One-click GitHub login** via OAuth device flow (browser opens, click Authorize).
- 🌿 **Branch-aware**: real `git diff` of PR head vs base, using git worktrees.
- 🤖 **Agentic context**: the reviewer reads the surrounding code, not just the diff.
- ✅ **Self-verification**: a second adversarial pass drops low-confidence findings.
- 🔌 **Pluggable models**: Ollama (default), OpenAI, Anthropic — swap via config.
- 🎯 **Scoped**: correctness, security, style, performance — pick what you want.
- 💬 **Posts back**: inline comments + a summary review (you choose what to post).
- 🗂️ **Per-repo config** via `.aireview.yml`.

## Prerequisites

1. **Python 3.10+** — https://www.python.org/downloads/ (tick *Add to PATH*).
2. **git** on your PATH.
3. **Ollama** — https://ollama.com — then pull the default model:
   ```
   ollama pull qwen2.5-coder:7b-instruct-q4_K_M
   ```
   (Optional but recommended: install [ripgrep](https://github.com/BurntSushi/ripgrep)
   for faster code search; a pure-Python fallback is used otherwise.)

## Install

```bash
git clone <your-fork-url> aireview && cd aireview
pip install -e .
# optional cloud providers / better symbol search:
pip install -e ".[openai]"        # or .[anthropic]  or  .[all]
```

## One-time setup: a GitHub OAuth App (so login is easy for everyone)

The device-flow login needs a **Client ID** (this is *not* a secret — it ships in
the app). Register one once:

1. GitHub → **Settings → Developer settings → OAuth Apps → New OAuth App**.
2. Any name/homepage URL. **Authorization callback URL** can be `http://localhost`.
3. Create it, then on the app page tick **Enable Device Flow** and save.
4. Copy the **Client ID** and either:
   - set an env var: `setx GITHUB_CLIENT_ID "Iv1.xxxxxxxx"` (Windows) /
     `export GITHUB_CLIENT_ID=Iv1.xxxxxxxx` (macOS/Linux), **or**
   - edit `DEFAULT_GITHUB_CLIENT_ID` in `aireview/config.py`.

After that, end users just run `aireview` — no tokens to paste.

## Usage

```bash
aireview                       # interactive: login → pick repo → pick PR
aireview --repo owner/name --pr 42
aireview --provider anthropic --model claude-opus-4-8
aireview --no-verify           # skip the verification pass (faster, noisier)
aireview --post                # post without the confirm prompt
aireview login                 # (re)authenticate
aireview logout                # forget the cached token
```

The token is cached at `~/.aireview/token.json`; repos are cached under
`~/.aireview/repos/`.

## Configuration

Global config lives at `~/.aireview/config.yml`; per-repo overrides go in a
`.aireview.yml` at the repo root. See [`.aireview.example.yml`](.aireview.example.yml).
Precedence: **CLI flags > repo `.aireview.yml` > `~/.aireview/config.yml` > defaults**.

Cloud keys come from `OPENAI_API_KEY` / `ANTHROPIC_API_KEY`.

A nice hybrid: review locally with Ollama, verify with a stronger cloud model:
```yaml
provider: ollama
model: qwen2.5-coder:7b-instruct-q4_K_M
verifier_provider: anthropic
verifier_model: claude-opus-4-8
```

## How it works (internals)

| Module | Role |
|---|---|
| `auth.py` | GitHub OAuth device flow + token cache |
| `github_client.py` | list repos/PRs, fetch PR metadata, post reviews |
| `git_repo.py` | clone, worktrees, local diff parsing |
| `providers/` | `LLMProvider` interface + Ollama/OpenAI/Anthropic |
| `agent/tools.py` | read-only tools (read_file, search_code, find_definition, …) |
| `agent/loop.py` | tool-calling loop (native function-calling + ReAct fallback) |
| `reviewer.py` | per-file review agent |
| `verifier.py` | adversarial verification pass |
| `output.py` | terminal report + GitHub comment building |

## Roadmap (phase 2)

- GitHub Action wrapper (auto-review on every PR)
- SARIF output (GitHub code-scanning integration)
- Severity gating (`--fail-on critical`) for CI
- Secret redaction before any cloud call
- Incremental review (only newly changed lines on PR updates)
- tree-sitter-powered symbol resolution

## Security & privacy

With the default Ollama provider, code and diffs stay on your machine. If you
switch to a cloud provider, code is sent to that provider's API — use only where
permitted. Agent tools are **read-only** and sandboxed to the repo; they never
execute project code.

## License

MIT — see [LICENSE](LICENSE).
