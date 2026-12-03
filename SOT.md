# No One's AI bundle: Source of Truth

Snapshot: 2026-12-03, v0.3.0 (Phase 1 item 2) on local branch `phase1`, not yet committed. v0.2.0 committed locally as b0b2490 (not pushed, not tagged). Built from ROADMAP, DECISIONS, ARCHITECTURE, CHANGELOG, CONTRIBUTING and the 2026-12-03 audit.

## 0. How to use this file

- This file is the first thing an agent reads. If it conflicts with another doc, this file wins until the doc is fixed. Section 9 lists known conflicts.
- Change a decision here and in DECISIONS.md in the same commit, with a date.
- No agent commits or pushes without an explicit instruction. No build step runs without the owner's go-ahead.
- This file contains no local paths, so it is safe to commit. ROADMAP.md and DECISIONS.md stay gitignored because they contain local paths.

## 1. Identity

| Item | Value |
|---|---|
| Project | No One's AI bundle |
| Package and CLI | `notostack` (renamed from `tstack` on 2026-12-03) |
| Home dir | `$NOTOSTACK_HOME`, default `~/.notostack` |
| Owner / brand | No One's Studio |
| License | MIT, holder "No One's Studio", 2026 |
| Repo | `Amir0234-afk/no-ones-ai-bundle`, public since 2026-12-03. Private vulnerability reporting is on. |
| Branch | `main` |
| Runtime | Python 3.10+, managed with uv |
| Platforms | Native Windows, Linux, macOS |

Goal: one cross-platform installer that cuts AI coding token use across Claude Code, Claude chat (guidance only), Codex and other agents, and free or local model APIs. It routes each task to the cheapest model that can handle it, and it changes only what a manifest declares.

## 2. Principles

1. Each Phase 1 item is one feature and one minor version (v0.2.0, v0.3.0, ...). v1.0.0 marks Phase 1 "Done when". Owner decision 2026-12-03.
2. Install and configure third-party tools. Never vendor or modify their code.
3. Deterministic routing in code. No LLM call decides routing.
4. Every change to the user's machine is in the manifest and reversible.
5. Pin every version. Upgrades are explicit.
6. Core logic: no new dependencies, no network. Provider adapters are the edge, not core: stdlib only, localhost URLs only, environment proxies ignored, redirects not followed (owner decision 2026-12-03).
7. Everything works on Windows, macOS and Linux.
8. Subscription OAuth is never proxied or routed through a gateway (Anthropic terms).

## 3. Status

| Phase | State |
|---|---|
| Phase 0: Foundation | Released as v0.1.0. Green on CI across Linux, Windows, macOS. |
| Phase 1 step 1: router, ledger, `route` and `ledger` CLI | Released as v0.1.0. |
| Phase 1 item 1: automatic ledger recording (`run`, `runner`, `adapters`) | v0.2.0, committed locally on `phase1` (b0b2490). Not pushed. Verified on Linux. Wheel checked 2026-12-03: `providers.json`, `models.json`, `rules.json`, `tools.json` present. Windows and macOS not run yet (CI runs only after a push). |
| Phase 1 item 2: keyring secrets (`secretstore`, `secret` CLI, `notostack[secrets]` extra) | v0.3.0, built on `phase1`, awaiting owner "commit". Verified on Linux with a fake backend and with the real `keyrings.cryptfile` (Python 3.14). Native keychains on Windows, macOS and Linux not exercised. |
| Release | 2026-12-03. Repo public. `v0.1.0` is an annotated tag on merge commit 92dc02d. CI on `main` at 92dc02d: 14 of 14 jobs green (test on 3 OS x Python 3.10, 3.12, 3.14; wheel; install on ubuntu, macos, Windows PowerShell 5.1 and pwsh), run https://github.com/Amir0234-afk/no-ones-ai-bundle/actions/runs/46999590875. The tag run is https://github.com/Amir0234-afk/no-ones-ai-bundle/actions/runs/46999776025 (green). Not published to PyPI. |
| Phase 1 remaining | LiteLLM gateway, hooks and CLAUDE.md fallback, shared rules file, RTK, code-review-graph, Claude tier routing, chat pack, wiring `install` and `uninstall`. |
| Phase 1 "Done when" | Not met. `notostack run` now records every call. Still missing: a Claude tier call that logs the model that actually ran (item 8), and a manual run on a local model. |
| Phase 2 | Does not exist. "Phase 1.x: Expansion" is post-V1. |

Test count: 300, run 2026-12-03 (`OK (skipped=5)` on Linux: the 4 OS skips plus the real `keyrings.cryptfile` test, which runs only with the `secrets` extra and passed when run with it). The v0.1.0 CI figures below are for 250 tests. Skips depend on the OS: 4 locally on Linux without shellcheck (3 PowerShell, 1 shellcheck), 3 on ubuntu CI (PowerShell), 4 on macOS CI (PowerShell, shellcheck), 10 on Windows CI (9 POSIX installer tests and the chmod-based exit-1 test). The lock and concurrency tests run on all three OSes.

## 4. Stack and pins

| Area | Choice | Reason |
|---|---|---|
| Core and CLI | Python 3.10+, stdlib `unittest` | One runtime for LiteLLM, code-review-graph and our tools. No test dependency. |
| Installers | `install.sh` (POSIX sh), `install.ps1` (PowerShell 5.1 and 7). Each bootstraps uv, then calls the core. | Native shells, no Node. |
| uv | `0.11.23`, versioned Astral installer, SHA-256 verified, shell profiles never edited. Existing uv is reused, never upgraded. | Pinned, one path on all OSes. Hashes in DECISIONS.md. |
| Build backend | `uv_build==0.11.23` | Pin-everything rule. |
| CI | `.github/workflows/ci.yml`: `test` (3 OS x Python 3.10, 3.12, 3.14), `wheel`, `install` (real round trip). Only third-party action is `actions/checkout`, pinned by SHA. | Proves the three-OS round trip and the 3.10 floor. |
| Gateway (V1) | LiteLLM proxy, own venv, pinned | Mature, OpenAI-compatible. Others after V1. |
| Local inference (V1) | Ollama (laptop, 11434), llama-swap (PC) | Both machines in use. |
| Compression (V1) | RTK for Bash output | One tool first. Licence (BUSL-1.1) needs review before its phase. |
| Code graph (V1) | code-review-graph (MIT) | One tool first. |
| Secrets | `keyring==25.7.0` (MIT), fallback `keyrings.cryptfile==1.3.9` (MIT) at `<home>/secrets.cfg`. Optional extra `notostack[secrets]`, 19 exact pins. Verified 2026-12-03 (DECISIONS v to x). Extras pins use releases at least 14 days old unless a published security fix requires newer (DECISIONS ae). | Native keychain where it exists. Never a plaintext backend. |
| Claude tier routing | `claude -p --model <tier> --output-format json`, after the graph layer | Per-call subagent model selection is unreliable. Log actual model and `total_cost_usd`. |
| Enforcement | Hooks (`PreToolUse`), CLAUDE.md marked block as fallback | Hooks are stronger. CLAUDE.md covers gaps. Hooks live inside Claude Code's own `hooks` key, so the owned-key scheme does not cover them; design is deferred. |
| Shared rules | Generated copies in V1, symlink after V1 | Simpler first. |
| Delegation | CLI first. Sub-agents with own context before V1.x. | Simplest working path first. |

## 5. Behavior spec: routing, ledger, CLI

### 5.1 Commands

| Command | Behavior |
|---|---|
| `notostack route --task-type T --size N [--json]` | Deterministic router. Never routes below the matching rule's minimum tier. Walks tiers upward from the minimum. Read-only. |
| `notostack ledger show [--json]` | Prints the ledger. Read-only. |
| `notostack ledger record --model ID [--requests N] [--tokens N] [--header "Name: value"]` | Manual ledger write. |
| `notostack secret set NAME`, `secret delete NAME`, `secret list [--json]` | Secrets in the OS keychain or the encrypted file. Values never printed. Needs `notostack[secrets]` for set and delete. Exit 1 on backend, passphrase or missing-extra errors, 2 on a bad name or empty value. |
| `notostack run --task-type T [--size N] [--json] PROMPT` | Routes, calls the model through its provider adapter, records the call in the ledger (through `ledger.record`, the only write path), escalates one tier on failure, at most 3 attempts. `-` reads the prompt from stdin. |
| `doctor`, `consent`, `version` | Phase 0. `install` and `uninstall` are stubs. |

### 5.2 Tier ladder

local, then free API, then Haiku, then Sonnet, then Opus. Tier order and `next_tier` exist in the router. `route` takes an optional `min_tier` floor. `run` escalates after a failed attempt by setting the floor to `next_tier` of the failed tier, at most 3 attempts in total.

### 5.3 Ranking within a tier

1. Exhausted models are excluded.
2. A model with no limits and no header data ranks first.
3. Then models with a computable remaining fraction, by fraction.
4. Then header-reported tokens (raw).
5. Then header-reported requests (raw).

Ties follow catalog order. Same input always gives the same output. Reason for fractions: they compare models with different limits. Rejected: ranking by raw remaining count.

### 5.4 Ledger

- File: `<home>/ledger.json`, `schema_version: 1`. Per model: `requests`, `tokens`, `window_start`, `remaining_requests`, `remaining_tokens`, `reset_requests_at`, `reset_tokens_at`, `observed_at`, `blocked_until`, `updated_at`.
- Windowed counters. The window length comes from the catalog.
- Headers parsed: `x-ratelimit-*` and `retry-after`. Header-reported remaining and reset values replace all earlier header-reported values for that model, with one `observed_at`. `retry-after` only sets `blocked_until`. `retry_after_at` is absolute only when `retry-after` is an HTTP date.
- `record` rejects an unknown model id (`UnknownModel`, exit 2) before touching disk. No ledger write and no lock file.
- Writes: `atomic_write_text` under a cross-process lock on `ledger.json.lock`. The lock file stays after use. Do not delete it while a record is running: on POSIX that breaks mutual exclusion.
- `os.replace` retry: `PermissionError` only, 1 attempt plus 5 retries, 20 ms sleep. Lock poll 20 ms, timeout 10 s, then `LockTimeout`.
- Corrupt ledger: `ledger record` copies it to `ledger.json.bad-<timestamp>` (with `-N` suffix on collision) and starts fresh. `route` and `ledger show` warn, use an empty in-memory ledger and never modify disk.

### 5.4a Runs and adapters

- An adapter is a callable `(model_id, prompt) -> Completion(text, model, tokens, headers)`. Failure raises `AdapterError`. Its `headers` are set when the provider answered and are `None` when nothing answered.
- `providers.json` maps provider name to an OpenAI-compatible base URL. Shipped: `{"ollama": "http://127.0.0.1:11434/v1"}`. `<home>/providers.json` replaces it whole. Non-loopback URLs are rejected (exit 1).
- The model's `provider` picks the adapter. A provider without an adapter is a failed attempt.
- A successful call records 1 request, the reported `usage.total_tokens` (0 if missing) and the response headers. A failed call that got a response records 1 request, 0 tokens and its headers, so `retry-after` blocks the model. A failed call without a response records nothing.
- Without `--size`, size is estimated at 4 characters per token.

### 5.5 Catalog and rules

- Shipped `models.json` and `rules.json` in `src/notostack/data/`. A file of the same name in `<home>` replaces the shipped one whole.
- Missing override: shipped defaults. A path that exists but is not a readable file (such as a directory) is an error, exit 1.
- User files are read as `utf-8-sig`.
- A per-window request or token limit without `window_seconds` is a catalog error.

### 5.6 Exit codes

| Code | Meaning |
|---|---|
| 0 | success |
| 1 | runtime error: bad catalog, rules or providers file (including a path that exists but is not a readable file), lock timeout, unreadable file, no matching rule; `run`: every attempt failed, or nothing above the failed tier routes |
| 2 | usage error: argparse errors (unknown task type, bad or negative size, missing arguments, bad secret name), unknown model id in `ledger record`, empty prompt in `run`, empty value in `secret set` |
| 3 | no route: every tier from the minimum up is exhausted or has no fitting model (`run`: at the first attempt) |

The CLI rejects unknown task type and negative size at argument parsing (exit 2). Library callers get `RouteError`.

### 5.7 Modules (`src/notostack/`)

| Module | Role |
|---|---|
| `catalog.py` | Loads and validates models and rules. Tiers, task types, `Model`, `Rule`, `CatalogError`. |
| `fileio.py` | `file_lock`, `atomic_write_text`, `replace_with_retry`, `LockTimeout`. |
| `ledger.py` | Ledger types, `parse_headers`, `apply_record` (pure), `remaining`, `load_ledger` (read-only), `record`, `UnknownModel`. |
| `router.py` | `route`, `next_tier`, `Decision`, `NoRoute`, `RouteError`. Pure, no I/O. |
| `adapters.py` | `Completion`, `AdapterError`, `openai_compatible`, `load_providers`, `build_adapters`, `is_loopback_url`. |
| `runner.py` | `run_task`, `RunResult`, `Attempt`, `TaskFailed`, `estimate_tokens`. |
| `secretstore.py` | `open_store`, `select_backend`, `open_file_backend`, `set_secret`, `get_secret`, `delete_secret`, `list_secrets`, `default_passphrase`, `SecretsError`. |
| `secrets_cli.py` | `secret` commands. |
| `routing_cli.py` | `route`, `ledger` and `run` commands and their exit handling. |
| `cli.py` | Entry point. `Context` carries home, clock, the adapter factory, the secret-store factory and the secret reader so tests can inject them. |
| Phase 0 | `doctor`, `consent`, `manifest`, `markers`, `jsonkey`, `registry`, `paths`, `textfile`. |

### 5.8 Files under `$NOTOSTACK_HOME`

`models.json` (optional), `rules.json` (optional), `providers.json` (optional), `ledger.json`, `ledger.json.lock`, `ledger.json.bad-<timestamp>`, `manifest.json`, `manifest.json.lock`, `secrets.cfg` (only without a native keychain).

## 6. Phase 0 machinery (locked)

| Area | Decision |
|---|---|
| Config ownership | Marked blocks plus a manifest of every change. User content stays intact. |
| JSON config | One owned top-level key `_notostack` (confirmed in `jsonkey.py`). `ensure_ascii=False`, trailing newline and indent preserved. |
| Text files | CLAUDE.md and env files use marker blocks. |
| Manifest | `<home>/manifest.json`, `schema_version: 1`, one entry per tool and version (pinned version, licence, consent, files touched, marked blocks, JSON keys). Optional top-level `secrets` list (`name`, `backend`), written only when non-empty (v0.3.0). |
| Consent | Explicit `yes` or `y` only, default no. A decline records nothing and exits 1. Non-TTY without the flag declines. No blanket `--yes`. Library takes an accepted-set. |
| Tool registry | `src/notostack/data/tools.json`, empty in Phase 0. Tools added in Phase 1 with verified pins and licence review. |
| Doctor | Read-only. uv missing or PATH misses are WARN. Python below 3.10 is FAIL. Node checked only if a registered tool needs it. |
| Installers | Plan printed and confirmed (y/N) first. `--yes` skips only that. Non-interactive without it declines and exits non-zero. `uv tool install --force`, then `doctor`. Uninstall never removes uv and exits 0 when absent. Installed state comes from `uv tool list` output, ignoring its exit code. |
| Known limit | `uv tool install` still fetches `uv_build==0.11.23` from PyPI (pinned by version, not hash). uv may download a managed Python. |

## 7. Roadmap

### Phase 1: Core token stack (v1.0)

Done: `notostack route`, the escalation ladder, the quota ledger, automatic ledger recording (`notostack run`, v0.2.0), keyring secrets (v0.3.0).

Not done, in order:
3. LiteLLM gateway: config generated from the manifest, profiles `laptop` (Ollama) and `pc` (llama-swap).
4. Hooks and the CLAUDE.md fallback.
5. Generated shared rules file.
6. RTK.
7. code-review-graph.
8. Claude tier routing.
9. Chat pack (README and Project instructions, advisory only).
10. Wire `install` and `uninstall` (added by the owner 2026-12-03).

Done when: a task routed to a local model returns a result, the ledger records it, and a Claude tier call logs the model that actually ran.

### Phase 1.x: after V1

Codex CLI integration, CLI-Anything skill, output-prose layer (Caveman, Ponytail), sub-agents with own context, symlinked shared rules, more gateways and local servers, more code-navigation and memory tools, ccusage integration.

## 8. Open items

Closed items (O1 to O4, O6, O7, O11) are recorded in DECISIONS.md and section 10.

| ID | Item | Owner | Trigger |
|---|---|---|---|
| PyPI | Not published. Optional. Check that https://pypi.org/pypi/notostack/json returns 404 first (it did on 2026-12-03). Build with `uv build`, publish with `uv publish`. | Owner | Owner decides to publish. |
| O7 note | npm `notistack` (about 2.6 million downloads a week) is a name-confusion risk for `notostack`. Recorded, not blocking. | Owner | Before publishing or announcing. |
| O5 | Accepted. Deleting a held lock file on Windows has no test. Documented in README Known limits. | Owner | Revisit if a Windows lock bug is reported. |
| O8 | Accepted, not extracted. `registry.py` and `manifest.py` raise different exception classes and use different messages. Reason in DECISIONS.md. | Owner | Revisit if a third validator appears. |
| O9 | RTK BUSL-1.1 and context-mode ELv2 licence review. | Owner | Before the Phase 1 item "RTK installed and configured", and before context-mode joins any phase. |
| O10 | `claude plugin` subcommands on the target Claude Code version. | Owner | Before the Phase 1 item "Hooks (`PreToolUse`)", and before CLI-Anything (Phase 1.x). |

## 9. Known conflicts in the source docs

None known. Rechecked 2026-12-03 after the v0.3.0 doc updates (SOT, ROADMAP, DECISIONS, README, ARCHITECTURE, CHANGELOG agree on `run`, secrets, versioning and item order). Earlier check against SOT.md: ROADMAP.md, DECISIONS.md, CHANGELOG.md and AUDIT_REPORT.md agree. The stale "not yet tagged" note in the CHANGELOG v0.1.0 entry was replaced with "Released 2026-12-03, tagged v0.1.0 on 92dc02d." in the same commit as this change.

## 10. Audit status (2026-12-03)

| ID | Finding | Status |
|---|---|---|
| F1 | `fileio` lock-poll path untested | Fixed (test added) |
| F2 | Windows `msvcrt` lock on empty file | Closed. Verified on `windows-latest`, Python 3.10, 3.12, 3.14, in run 46999590875 (all 14 jobs green). No code change needed. |
| F3 | Catalog directory silently fell back to defaults | Fixed (decision i) |
| F4 | Unknown model id grew the ledger | Fixed (decision a) |
| F5 | Lock file deletion breaks exclusion | Fixed in README (documented) |
| F6 | Ranking order undocumented | Fixed in README and decision b |
| F7 | Naive `retry-after` date untested | Fixed (test added) |
| F8 | Python 3.10 unverified | Closed. Verified on ubuntu, windows and macos in run 46999590875. |

Corrupt-ledger recovery after the F4 change was run by hand on 2026-12-03: exit 0, warning, `.bad-<timestamp>` copy holds the original, fresh ledger holds the new entry.

Public scrub (O6), 2026-12-03:
- No local paths, usernames, hostnames, emails or secrets in tracked files.
- No secrets and none of the listed confidential names in any revision.
- ROADMAP.md, DECISIONS.md and AUDIT_REPORT.md were never tracked.
- History was rewritten before going public. It now carries one commit identity, a GitHub noreply address, set per repo in the working clone. Old commit SHAs and old CI runs no longer exist.

## 11. Rules for agents

- Use `uv run` for everything. Bare `python3` cannot import the package.
- Test command: `uv run python -m unittest discover -s tests`.
- Coverage is ephemeral: `uv run --with coverage coverage run --source=src/notostack -m unittest discover -s tests`, then `uv run --with coverage coverage report -m`. Target 80% overall and per new file. Last measured 2026-12-03 on Linux at v0.3.0: 98% overall, `adapters.py`, `runner.py`, `secretstore.py`, `secrets_cli.py` 100%, lowest `fileio.py` at 84%.
- Do not add dependencies. Pin exact versions. Extras pins: releases at least 14 days old unless a published security fix requires newer (owner, 2026-12-03). Exception: `keyring` and `keyrings.cryptfile` as a pinned optional extra (item 2), never imported by the core at import time.
- Phase 1 sequencing (owner, 2026-12-03): work on local branch `phase1`. Finish one item (tests, docs, version bump), report, and wait for the owner's "commit" before starting the next.
- Do not touch `.github/`, ROADMAP.md or DECISIONS.md unless asked.
- Never put local paths, secrets or confidential project names in committed files.
- Do not invent roadmap items. A new phase needs the owner's decision recorded in DECISIONS.md.

Release procedure notes (learned 2026-12-03):
- Fresh clones have no local `release-prep` branch. Merge `origin/release-prep`.
- gh 2.46.0 has no `--accept-visibility-change-consequences` flag. Change visibility with `gh api -X PATCH repos/<owner>/<repo> -f visibility=public`.
- Private vulnerability reporting can only be enabled after the repo is public. `gh api -X PUT repos/<owner>/<repo>/private-vulnerability-reporting` returns 404 while the repo is private.
- After changing history, re-clone. Do not reuse the old clone.
- Check identity with `git config --local user.name` and `user.email` before any commit or tag. Never set them globally for this repo.

## 12. Next work

Phase 1 order, from section 7 (item 1 committed as v0.2.0; item 2 built as v0.3.0, awaiting commit):
3. LiteLLM gateway: config generated from the manifest, profiles `laptop` (Ollama) and `pc` (llama-swap).
4. Hooks and the CLAUDE.md fallback. Needs O10 first.
5. Generated shared rules file.
6. RTK. Needs O9 first.
7. code-review-graph.
8. Claude tier routing.
9. Chat pack (README and Project instructions, advisory only).
10. Wire `install` and `uninstall`.
