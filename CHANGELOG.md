# Changelog

## v0.3.0 - unreleased

Phase 1 item 2: keyring secrets.

Added:

- `notostack secret set NAME`, `secret delete NAME` and `secret list [--json]`. `set` reads the value without echo from a terminal, or from stdin. No command prints a secret value.
- `notostack.secretstore`: `open_store`, `set_secret`, `get_secret`, `delete_secret`, `list_secrets`. It uses the native OS keychain through `keyring` (Windows Credential Manager, macOS Keychain, Secret Service or KWallet on Linux). Where none is available, as on headless Linux, it uses an encrypted file at `<home>/secrets.cfg` through `keyrings.cryptfile` (AES-GCM, Argon2 key). The file's passphrase comes from `NOTOSTACK_SECRETS_PASSPHRASE` or a terminal prompt.
- Optional extra `notostack[secrets]` with exact pins for the whole dependency tree (19 packages). The core does not import `keyring` at import time, and works without the extra.
- Manifest: optional top-level `secrets` list (`name`, `backend`; never values). `manifest.read_manifest` and `manifest.update_manifest` (locked, atomic).

Security:

- notostack picks the backend itself and never uses `keyring`'s automatic choice, because installing `keyrings.cryptfile` also registers a plaintext backend.
- Backend errors are reported by exception type only, so a backend message cannot echo a value.

## v0.2.0 - unreleased

Phase 1 item 1: automatic ledger recording.

Added:

- `notostack run --task-type T [--size N] [--json] PROMPT` (`-` reads the prompt from stdin). It routes the task, sends it to the chosen model through the model's provider adapter, and records requests, tokens and rate-limit headers in the ledger. If the call fails, it raises the tier floor one step (`next_tier`) and routes again, for at most 3 attempts.
- Library function `notostack.runner.run_task`, which `run` wraps.
- Provider adapters (`notostack.adapters`): one OpenAI-compatible HTTP adapter for Ollama now and the LiteLLM gateway later. Provider URLs come from `providers.json` (shipped: `ollama` at `http://127.0.0.1:11434/v1`, replaceable whole from `<home>`). Only localhost URLs are accepted. Environment proxies are ignored and redirects are not followed.
- `router.route` takes an optional `min_tier` floor. It never lowers the matching rule's minimum tier.

Changed:

- `catalog._read_data` is now the public `catalog.read_data`.

Exit codes for `run`: `0` success, `1` all attempts failed (or nothing above the failed tier could take the task), a bad catalog, rules or providers file, or a lock timeout; `2` usage error, including an empty prompt; `3` no route on the first attempt.

## v0.1.0 - 2026-12-03

Released 2026-12-03, tagged v0.1.0 on 92dc02d.

Added:

- `notostack route --task-type T --size N [--json]`: deterministic router. It never routes below the matching rule's minimum tier, and it prefers the model with the most remaining budget within a tier.
- Rules and model catalog as data: shipped `rules.json` and `models.json`, replaceable whole from `<home>`.
- Quota ledger at `<home>/ledger.json`: windowed counters, rate-limit header parsing (`x-ratelimit-*`, `retry-after`), atomic writes, a cross-process lock, and recovery from a corrupt file.
- `notostack ledger show [--json]` and `notostack ledger record --model ID [--requests N] [--tokens N] [--header "Name: value"]`. `record` is the only writer.
- Existing in this release: `doctor`, `consent`, `version`, the manifest and marker-block machinery, and the `install.sh` and `install.ps1` bootstrap scripts. `install` and `uninstall` are stubs.

Project:

- `SECURITY.md` (private reporting through GitHub security advisories), `CONTRIBUTING.md`, `docs/ARCHITECTURE.md`.
- Package metadata: authors, project URLs, classifiers.

Exit codes:

| Code | Meaning |
|---|---|
| 0 | success |
| 1 | runtime error: bad catalog or rules file, lock timeout, unreadable file, no matching rule |
| 2 | usage error: unknown task type, bad or negative size, missing arguments, or an unknown model id in `ledger record` |
| 3 | no route: every tier from the minimum up is exhausted or has no fitting model |
