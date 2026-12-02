# No One's AI bundle: Source of Truth

Snapshot: 2026-12-03. Built from ROADMAP, DECISIONS, ARCHITECTURE, CHANGELOG, CONTRIBUTING and the 2026-12-03 audit.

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
| Repo | `Amir0234-afk/no-ones-ai-bundle`. Private until the owner merges `release-prep`, moves the `v0.1.0` tag and switches visibility (section 8). |
| Branch | `main` |
| Runtime | Python 3.10+, managed with uv |
| Platforms | Native Windows, Linux, macOS |

Goal: one cross-platform installer that cuts AI coding token use across Claude Code, Claude chat (guidance only), Codex and other agents, and free or local model APIs. It routes each task to the cheapest model that can handle it, and it changes only what a manifest declares.

## 2. Principles

1. Each phase is one feature and one version.
2. Install and configure third-party tools. Never vendor or modify their code.
3. Deterministic routing in code. No LLM call decides routing.
4. Every change to the user's machine is in the manifest and reversible.
5. Pin every version. Upgrades are explicit.
6. Core logic: no new dependencies, no network.
7. Everything works on Windows, macOS and Linux.
8. Subscription OAuth is never proxied or routed through a gateway (Anthropic terms).

## 3. Status

| Phase | State |
|---|---|
| Phase 0: Foundation | Built. Green on CI across Linux, Windows, macOS. |
| Phase 1 step 1: router, ledger, `route` and `ledger` CLI | Built and green on CI: all 14 jobs (test on 3 OS x Python 3.10, 3.12, 3.14; wheel; install on ubuntu, macos, Windows PowerShell 5.1 and pwsh) on `main` at 31efc4a, run https://github.com/Amir0234-afk/no-ones-ai-bundle/actions/runs/46979852705. |
| Release prep | Branch `release-prep`: public docs, SECURITY.md, package metadata, .gitignore fixes. No code change. |
| Phase 1 remaining | LiteLLM gateway, keyring, hooks and CLAUDE.md fallback, shared rules file, RTK, code-review-graph, Claude tier routing, chat pack. |
| Phase 1 "Done when" | Not met. Nothing calls `ledger record` automatically. |
| Phase 2 | Does not exist. "Phase 1.x: Expansion" is post-V1. |

Test count: 250. Skips depend on the OS: 4 locally on Linux without shellcheck (3 PowerShell, 1 shellcheck), 3 on ubuntu CI (PowerShell), 4 on macOS CI (PowerShell, shellcheck), 10 on Windows CI (9 POSIX installer tests and the chmod-based exit-1 test). The lock and concurrency tests run on all three OSes.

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
| Secrets | Python `keyring`, encrypted-file fallback on headless Linux | Native keychain where it exists. Verify maintenance status at start of Phase 1. |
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
| `notostack ledger record --model ID [--requests N] [--tokens N] [--header "Name: value"]` | The only writer of the ledger. |
| `doctor`, `consent`, `version` | Phase 0. `install` and `uninstall` are stubs. |

### 5.2 Tier ladder

local, then free API, then Haiku, then Sonnet, then Opus. Tier order and `next_tier` exist in the router. Automatic escalation after a failed attempt is not wired.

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

### 5.5 Catalog and rules

- Shipped `models.json` and `rules.json` in `src/notostack/data/`. A file of the same name in `<home>` replaces the shipped one whole.
- Missing override: shipped defaults. A path that exists but is not a readable file (such as a directory) is an error, exit 1.
- User files are read as `utf-8-sig`.
- A per-window request or token limit without `window_seconds` is a catalog error.

### 5.6 Exit codes

| Code | Meaning |
|---|---|
| 0 | success |
| 1 | runtime error: bad catalog or rules file (including a path that exists but is not a readable file), lock timeout, unreadable file, no matching rule |
| 2 | usage error: argparse errors (unknown task type, bad or negative size, missing arguments), unknown model id in `ledger record` |
| 3 | no route: every tier from the minimum up is exhausted or has no fitting model |

The CLI rejects unknown task type and negative size at argument parsing (exit 2). Library callers get `RouteError`.

### 5.7 Modules (`src/notostack/`)

| Module | Role |
|---|---|
| `catalog.py` | Loads and validates models and rules. Tiers, task types, `Model`, `Rule`, `CatalogError`. |
| `fileio.py` | `file_lock`, `atomic_write_text`, `replace_with_retry`, `LockTimeout`. |
| `ledger.py` | Ledger types, `parse_headers`, `apply_record` (pure), `remaining`, `load_ledger` (read-only), `record`, `UnknownModel`. |
| `router.py` | `route`, `next_tier`, `Decision`, `NoRoute`, `RouteError`. Pure, no I/O. |
| `routing_cli.py` | `route` and `ledger` commands and their exit handling. |
| `cli.py` | Entry point. `Context` carries home and clock so tests can inject them. |
| Phase 0 | `doctor`, `consent`, `manifest`, `markers`, `jsonkey`, `registry`, `paths`, `textfile`. |

### 5.8 Files under `$NOTOSTACK_HOME`

`models.json` (optional), `rules.json` (optional), `ledger.json`, `ledger.json.lock`, `ledger.json.bad-<timestamp>`, `manifest.json`.

## 6. Phase 0 machinery (locked)

| Area | Decision |
|---|---|
| Config ownership | Marked blocks plus a manifest of every change. User content stays intact. |
| JSON config | One owned top-level key `_notostack` (confirmed in `jsonkey.py`). `ensure_ascii=False`, trailing newline and indent preserved. |
| Text files | CLAUDE.md and env files use marker blocks. |
| Manifest | `<home>/manifest.json`, `schema_version: 1`, one entry per tool and version (pinned version, licence, consent, files touched, marked blocks, JSON keys). |
| Consent | Explicit `yes` or `y` only, default no. A decline records nothing and exits 1. Non-TTY without the flag declines. No blanket `--yes`. Library takes an accepted-set. |
| Tool registry | `src/notostack/data/tools.json`, empty in Phase 0. Tools added in Phase 1 with verified pins and licence review. |
| Doctor | Read-only. uv missing or PATH misses are WARN. Python below 3.10 is FAIL. Node checked only if a registered tool needs it. |
| Installers | Plan printed and confirmed (y/N) first. `--yes` skips only that. Non-interactive without it declines and exits non-zero. `uv tool install --force`, then `doctor`. Uninstall never removes uv and exits 0 when absent. Installed state comes from `uv tool list` output, ignoring its exit code. |
| Known limit | `uv tool install` still fetches `uv_build==0.11.23` from PyPI (pinned by version, not hash). uv may download a managed Python. |

## 7. Roadmap

### Phase 1: Core token stack (v1.0)

Done: `notostack route`, the escalation ladder (tier order only), the quota ledger.

Not done, in suggested order:
1. A caller that runs `ledger record` automatically. This is the smallest piece, and it blocks "Done when". Do it first so the ledger collects real data before gateway work.
2. Keyring-backed secrets.
3. LiteLLM gateway: config generated from the manifest, profiles `laptop` (Ollama) and `pc` (llama-swap).
4. Hooks and the CLAUDE.md fallback.
5. Generated shared rules file.
6. RTK.
7. code-review-graph.
8. Claude tier routing.
9. Chat pack (README and Project instructions, advisory only).

Done when: a task routed to a local model returns a result, the ledger records it, and a Claude tier call logs the model that actually ran.

### Phase 1.x: after V1

Codex CLI integration, CLI-Anything skill, output-prose layer (Caveman, Ponytail), sub-agents with own context, symlinked shared rules, more gateways and local servers, more code-navigation and memory tools, ccusage integration.

## 8. Open items

| ID | Item | Action |
|---|---|---|
| O1 | The `v0.1.0` tag points at the rename commit, before the routing work. Nothing was published from it (no GitHub release, no PyPI or npm package as of 2026-12-03). | Owner: after merging `release-prep`, move `v0.1.0` to the merge commit. Version stays 0.1.0. |
| O5 | Deleting a held lock file on Windows is not tested. `os.replace` contention on Windows is covered only by the retry unit tests and the concurrency test passing on `windows-latest`. | Accepted. Documented in README Known limits. |
| O6 | Repo visibility is private | Owner: switch to public after O1. The scrub is done (section 10). |
| O9 | RTK BUSL-1.1 and context-mode ELv2 licence terms | Required before the Phase 1 item "RTK installed and configured", and before context-mode joins any phase. Not a blocker for going public. |
| O10 | `claude plugin` subcommands on the target Claude Code version | Required before the Phase 1 item "Hooks (`PreToolUse`)", and before CLI-Anything (Phase 1.x). Not a blocker for going public. |

Resolved on 2026-12-03:
- O2 and O11: CI green on all three OSes, including the macOS install job.
- O3 and O4: Windows `msvcrt` lock and Python 3.10 pass on CI.
- O7: `notostack` is not taken on PyPI or npm. `notistack` on npm exists with about 2.6 million downloads a week, so the confusion risk stays. Re-check before publishing.
- O8: accepted, not extracted (see DECISIONS.md).

## 9. Known conflicts in the source docs

None open. On 2026-12-03:
- The DECISIONS.md Locked table was renamed to `notostack`.
- The OPEN rows for Phase 0 close, macOS CI and the Python 3.10 floor were closed with CI evidence.
- AUDIT_REPORT.md was marked superseded.
- The CHANGELOG v0.1.0 entry notes the tag move.

## 10. Audit status (2026-12-03)

| ID | Finding | Status |
|---|---|---|
| F1 | `fileio` lock-poll path untested | Fixed (test added) |
| F2 | Windows `msvcrt` lock on empty file | Verified on `windows-latest` CI, Python 3.10, 3.12, 3.14. No code change needed. |
| F3 | Catalog directory silently fell back to defaults | Fixed (decision i) |
| F4 | Unknown model id grew the ledger | Fixed (decision a) |
| F5 | Lock file deletion breaks exclusion | Fixed in README (documented) |
| F6 | Ranking order undocumented | Fixed in README and decision b |
| F7 | Naive `retry-after` date untested | Fixed (test added) |
| F8 | Python 3.10 unverified | Verified on CI on all three OSes |

Corrupt-ledger recovery after the F4 change was run by hand on 2026-12-03: exit 0, warning, `.bad-<timestamp>` copy holds the original, fresh ledger holds the new entry.

Public scrub (O6), 2026-12-03:
- No local paths, usernames, hostnames, emails or secrets in tracked files.
- No secrets and none of the listed confidential names in any revision.
- ROADMAP.md, DECISIONS.md and AUDIT_REPORT.md were never tracked.
- History carries one author identity. That is an owner decision; see the release report.

## 11. Rules for agents

- Use `uv run` for everything. Bare `python3` cannot import the package.
- Test command: `uv run python -m unittest discover -s tests`.
- Coverage is ephemeral: `uv run --with coverage coverage run --source=src/notostack -m unittest discover -s tests`, then `uv run --with coverage coverage report -m`. Target 80% overall and per new file. Last measured: 97% overall, lowest `fileio.py` at 83% on Linux.
- Do not add dependencies. Pin exact versions.
- Do not touch `.github/`, ROADMAP.md or DECISIONS.md unless asked.
- Never put local paths, secrets or confidential project names in committed files.
- Do not invent roadmap items. A new phase needs the owner's decision recorded in DECISIONS.md.
