# No One's AI Bundle (`notostack`)

A cross-platform installer that reduces AI coding token use across Claude Code and other agents. It changes only what it declares in a manifest, and every change is reversible.

Status: v0.3.0. Phase 0, the router and quota ledger, `notostack run` (route, call the model, record usage) and keyring secrets. `version`, `doctor`, `consent`, `route`, `ledger`, `run` and `secret` work. `install` and `uninstall` are stubs.

## Install

From a clone of this repository:

```
sh install.sh              # Linux and macOS
powershell -ExecutionPolicy Bypass -File install.ps1   # Windows
```

Both scripts print the plan and ask `[y/N]` before changing anything. Options:

| Option (sh) | Option (PowerShell) | Effect |
|---|---|---|
| `--yes` | `-Yes` | skip the confirmation only |
| `--dry-run` | `-DryRun` | print every action, perform none, no network |
| `--uninstall` | `-Uninstall` | remove the notostack tool; uv is left in place |

If uv is missing, the scripts download Astral's installer for uv 0.11.23, check its SHA-256 against a hash pinned in the script, and only then run it. They do not edit shell profiles; they print the PATH line to add. Set `NOTOSTACK_SOURCE` to install from a directory other than the clone.

## Routing and quota ledger

```
notostack route --task-type debug --size 20000 [--json]
notostack ledger show [--json]
notostack ledger record --model ID [--requests N] [--tokens N] [--header "Name: value"]...
```

`route` picks the cheapest tier that can take the task. The first rule matching task type and size gives a minimum tier. The router walks tiers upward from there and takes the first tier with a model that fits the size (its `context_tokens`, if set) and has budget left. Within a tier it prefers the model with the most remaining budget (see Ranking below), and ties go to catalog order. It never routes below the rule's minimum tier. `route` and `ledger show` never write. `ledger record` and `run` write, both through the same locked `ledger.record` function.

Tiers, in order: `local`, `free`, `haiku`, `sonnet`, `opus`. Task types: `trivial`, `explain`, `edit`, `debug`, `review`, `refactor`, `design`.

Exit codes: `0` success, `1` runtime error (bad catalog or rules file, lock timeout, unreadable file, no matching rule), `2` usage error (argparse: unknown task type, bad or negative size, missing arguments; `ledger record` with a model id not in the catalog, which writes nothing), `3` no route (every tier from the minimum up is exhausted or has no fitting model).

Data files, both JSON lists:

- `models.json` entries: `{id, tier, provider, context_tokens?, limits?: {requests_per_window?, tokens_per_window?, window_seconds?}}`. The shipped file has only the `haiku`, `sonnet` and `opus` aliases. Put `local` and `free` models in `<home>/models.json`.
- `rules.json` entries: `{id, task_type, max_size_tokens?, min_tier}`. Order matters and the first match wins. A size equal to `max_size_tokens` matches.
- A file at `<home>/models.json` or `<home>/rules.json` replaces the shipped file whole, with no merging. An override of `models.json` therefore needs the Claude aliases too if you want them. `<home>` is `$NOTOSTACK_HOME` or `~/.notostack`.

Ranking within a tier: models with no budget left are excluded. Among the rest, a model with no limits and no header data ranks first. Next come models with a computable remaining fraction (remaining divided by the catalog limit, the lower of requests and tokens), ranked by that fraction. Then models with only header-reported tokens, ranked by raw tokens, and last models with only header-reported requests, ranked by raw requests.

The shipped thresholds are untuned defaults:

| Task | Rule |
|---|---|
| trivial | any size: local |
| explain | up to 8000 tokens: local, else free |
| edit | up to 4000: local, up to 32000: free, else haiku |
| debug | up to 8000: free, up to 64000: haiku, else sonnet |
| review | up to 32000: free, else haiku |
| refactor | up to 16000: haiku, else sonnet |
| design | up to 64000: sonnet, else opus |

The ledger is `<home>/ledger.json`. Per model it keeps request and token counters in a fixed window (the model's `window_seconds`), plus values reported by response headers. `x-ratelimit-remaining-requests`, `x-ratelimit-remaining-tokens`, `x-ratelimit-reset-requests`, `x-ratelimit-reset-tokens` and `retry-after` are read, case-insensitively. Reset values may be `1s`, `6m0s`, `250ms` or plain seconds, and `retry-after` may be seconds or an HTTP date. Malformed values are ignored. `anthropic-ratelimit-*` headers are not read.

## Running a task

```
notostack run --task-type trivial "rename this variable"
echo "explain this stack trace" | notostack run --task-type explain --json -
```

`run` routes the task like `route`, sends the prompt to the chosen model and prints the answer. It then records one request, the tokens the provider reported and any rate-limit headers with `ledger record`. If the call fails, it warns, raises the tier floor one step and routes again, for at most 3 attempts. `--size` defaults to an estimate of 4 characters per token.

A model's `provider` picks the adapter. Providers are listed in `providers.json` as `{"name": "base URL"}`. The shipped file has `{"ollama": "http://127.0.0.1:11434/v1"}`. A file at `<home>/providers.json` replaces it whole. Every provider speaks the OpenAI-compatible `/chat/completions` API. Base URLs must be on localhost (`localhost` or a loopback IP). notostack ignores `http_proxy` and does not follow redirects, so requests never leave the machine. Remote free APIs are reached only through a local gateway.

Example `<home>/models.json` for a local Ollama model (keep the Claude aliases if you want them):

```
[
  {"id": "qwen2.5-coder:7b", "tier": "local", "provider": "ollama", "context_tokens": 32000},
  {"id": "haiku", "tier": "haiku", "provider": "anthropic"}
]
```

Exit codes for `run`: `0` success, `1` every attempt failed or nothing above the failed tier could take the task (also bad data files, lock timeout), `2` usage error or empty prompt, `3` no route at the first attempt.

## Secrets

```
notostack secret set openrouter        # prompts without echo; or: printf %s "$KEY" | notostack secret set openrouter
notostack secret list [--json]         # names and backends, never values
notostack secret delete openrouter
```

Secrets need the optional extra: `uv tool install --force 'notostack[secrets] @ <path to clone>'`. Without it, `secret set` and `secret delete` exit 1 with that hint. Everything else works without it.

notostack stores each secret under service `notostack` in the native OS keychain: Windows Credential Manager, macOS Keychain, or Secret Service or KWallet on Linux. If none is available, for example on headless Linux or over SSH without a D-Bus session, it uses an encrypted file `<home>/secrets.cfg` (`keyrings.cryptfile`: AES-GCM with an Argon2-derived key, file mode 0600 on POSIX). The file's passphrase comes from `NOTOSTACK_SECRETS_PASSPHRASE`, or from a prompt in a terminal (asked twice for a new file). Without either, the command exits 1. notostack never uses a plaintext backend.

Names are 1 to 64 characters of `a-z`, `0-9`, `.` and `-`. `manifest.json` records each name and the backend holding it, never the value. `secret delete` refuses when the secret lives in a backend that is not available in this session. Deleting the last file-backed secret removes `secrets.cfg`.

## Development

```
uv run notostack version
uv run python -m unittest discover -s tests
```

## Known limits

- JSON files (for example `settings.json`) get one notostack-owned top-level key, `_notostack`. Key order and values of other keys are kept. The file is re-serialized with `json.dumps` using the detected indent (spaces or tabs) and the trailing-newline state of the original. Non-canonical formatting (inline arrays, custom spacing, extra blank lines) is normalized on first write. Files already in canonical `json.dumps` form round-trip byte-identically.
- Python 3.10 is the declared floor. The test suite passes on Linux, Windows and macOS CI with Python 3.10, 3.12 and 3.14.
- Installs are not offline. `uv tool install` fetches the build backend `uv_build==0.11.23` from PyPI. It is pinned by version, not by hash.
- Python for notostack is not pinned by the installer. If no Python 3.10 or newer is found, uv may download a managed one.
- The uv installer is pinned by SHA-256: `install.sh` `f2217f2fe451df47895a580143e2707b59c995186b47dfaa2e92b1aedf0dc764`, `install.ps1` `3f0d49a6eb9953866012065b6f119e2431d9e93d51455f7a55543002207d0183`.
- CI runs a real install, reinstall and uninstall round trip with `install.sh` on Linux and macOS and with `install.ps1` on Windows PowerShell 5.1 and pwsh. Other shells and OS versions are not tested.
- Phase 1 hooks must live inside Claude Code's own `hooks` key. The owned `_notostack` key does not cover them. Phase 1 needs a separate mechanism, which is not designed yet.
- Marked text blocks (CLAUDE.md and env files) are for text files only. Their content must not contain its own begin or end marker line.
- Consent: `notostack consent <tool>` shows the license and asks; only `yes` or `y` (any case, surrounding spaces ignored) accepts. `--accept-license` accepts without prompting. Without a TTY and without the flag, it declines and exits 1. Consent is recorded per tool and version, and a version change needs a new prompt.
- Consent accepted by `notostack consent` is not persisted yet. Manifest writes come with `notostack install`.
- Planned shape: `notostack install --accept-license TOOL`, repeatable. The consent library already takes a set of accepted tool names. `install` is not wired yet.
- The tool registry ships empty. The CI wheel job checks that `tools.json` is in the installed wheel. `models.json` and `rules.json` are in the wheel too, but CI does not assert them.
- `notostack doctor` reads the environment only, with no writes and no network. Its probes are `uv --version` and `node --version`, and only when a registered tool needs Node.
- The manifest path is `$NOTOSTACK_HOME/manifest.json`, or `~/.notostack/manifest.json` when `NOTOSTACK_HOME` is unset. Only `secret set` and `secret delete` write it so far (the `secrets` list). Tool entries come with `install`.
- `install.sh` and `install.ps1` install notostack without the `secrets` extra. Add it with the `uv tool install` line in Secrets.
- `keyrings.cryptfile` 1.3.9 is the latest release (2022-11-20). It works on Python 3.10 to 3.14 in our tests, but upstream releases are rare.
- `NOTOSTACK_SECRETS_PASSPHRASE` in the environment is visible to other processes of the same user. Prefer the prompt where a terminal exists.
- Secrets stored in a native keychain are tested with a fake backend only. The real encrypted-file backend has an optional test that runs when the extra is installed.

- Routing thresholds are untuned defaults, not measurements.
- The ledger is local to one machine and one `<home>`. `notostack run` records each call automatically. Usage made outside `notostack run` is not seen unless passed to `ledger record`. A provider that omits `usage.total_tokens` is recorded with 0 tokens.
- `run` has no adapter for the `anthropic` provider yet (Claude tier routing comes later), so a task that escalates to a Claude tier fails that attempt and moves on.
- `run` sends one user message and waits up to 300 seconds. There is no streaming and no conversation history.
- Header-reported remaining values are used until their reset time. Without a reset time they expire 60 seconds after they were recorded. `retry-after` blocks the model until it passes.
- Windows are fixed, not sliding. A per-window request or token limit without `window_seconds` is rejected. A model with no limits and no header data is treated as unlimited.
- If the clock goes backwards, the window resets instead of using a negative elapsed time.
- A corrupt ledger makes `route` and `ledger show` warn and use an empty ledger without touching the file. `ledger record` copies it to `ledger.json.bad-<timestamp>`, warns, and starts a fresh ledger.
- Writes are atomic (temp file plus `os.replace`, retried up to 5 times on `PermissionError`, which Windows raises when another process has the file open). Concurrent `ledger record` calls are serialized by an OS lock on `ledger.json.lock` (`flock` on Unix, `msvcrt.locking` on Windows) with a 10 second timeout. Readers take no lock. The lock file is left in place. The lock and concurrency tests pass on Windows, macOS and Linux CI. Deleting a held lock file on Windows is not tested.
- `ledger record` rejects a model id that is not in the catalog (exit 2) and writes nothing.
- Do not delete `ledger.json.lock` while a `ledger record` is running. On POSIX that breaks mutual exclusion: a second writer locks the new file and both run at once.

## Security

Report vulnerabilities privately. See [SECURITY.md](SECURITY.md).

## License

MIT. See [LICENSE](LICENSE).
