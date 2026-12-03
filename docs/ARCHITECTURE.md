# Architecture

## Modules (`src/notostack/`)

| Module | Role |
|---|---|
| `catalog.py` | Loads and validates `models.json` and `rules.json` (shipped or override). Defines tiers, task types, `Model`, `Rule`, `CatalogError`. |
| `fileio.py` | `file_lock` (OS lock on a sidecar file), `atomic_write_text`, `replace_with_retry`, `LockTimeout`. |
| `ledger.py` | Ledger types, `parse_headers`, `apply_record` (pure), `remaining`, `load_ledger` (read-only), `record` (lock, read, update, write), `UnknownModel`. |
| `router.py` | `route`, `next_tier`, `Decision`, `NoRoute`, `RouteError`. Pure: no I/O. |
| `adapters.py` | Provider adapters. An adapter is a callable `(model_id, prompt) -> Completion`. It raises `AdapterError`, which carries the response headers when the provider answered and `None` when nothing answered. `openai_compatible(base_url)` serves Ollama and, later, the LiteLLM gateway. `load_providers` reads `providers.json` and accepts localhost URLs only. |
| `runner.py` | `run_task`: route, call the adapter, record in the ledger, escalate with `next_tier` on failure, at most `DEFAULT_MAX_ATTEMPTS` (3) calls. `TaskFailed`, `RunResult`, `Attempt`. |
| `routing_cli.py` | The `route`, `ledger` and `run` argparse commands and their exit-code handling. |
| `cli.py` | Entry point. Builds the parser, dispatches. `Context` carries the home directory and clock so tests can inject them. |

Other modules (`doctor`, `consent`, `manifest`, `markers`, `jsonkey`, `registry`, `paths`, `textfile`) belong to Phase 0.

## Data flow

`route`:

1. `cli.main` parses arguments (usage errors exit 2).
2. `routing_cli` loads the catalog and rules from `<home>` or the shipped data (`catalog`), and the ledger with `load_ledger`. A corrupt ledger gives a warning and an empty in-memory ledger. Nothing is written.
3. `router.route` finds the first matching rule, walks tiers upward from its minimum tier, and picks the model with the best remaining budget (`ledger.remaining`).
4. The result is printed. `NoRoute` exits 3, other errors exit 1.

`run`:

1. `cli.main` parses arguments. The prompt comes from the argument or stdin (`-`).
2. `runner.run_task` loads the catalog and rules, then for each attempt: loads the ledger, calls `router.route` with the current tier floor, and looks up the adapter for the model's provider (`Context.adapters`, by default `adapters.build_adapters`).
3. On success it calls `ledger.record` with 1 request, the reported tokens and the response headers, and returns.
4. On `AdapterError` it records 1 request and the headers only if the provider answered, then sets the floor to `next_tier(tier)` and routes again. It stops after 3 attempts, after a failure at the top tier, or when nothing above the floor routes (`TaskFailed`, exit 1). `NoRoute` on the first attempt exits 3.

`ledger record`:

1. Arguments are parsed and the catalog is loaded.
2. `ledger.record` rejects an unknown model id (`UnknownModel`, exit 2) before touching disk.
3. It takes the lock on `ledger.json.lock`, reads the ledger (a corrupt one is copied to `.bad-<timestamp>` and a fresh one starts), applies the update with `apply_record`, and writes with `atomic_write_text`.
4. The lock is released and the confirmation is printed.

## Files under `$NOTOSTACK_HOME` (default `~/.notostack`)

| File | Purpose |
|---|---|
| `models.json` | Optional. Replaces the shipped catalog whole. |
| `rules.json` | Optional. Replaces the shipped rules whole. |
| `ledger.json` | Quota ledger. Written by `ledger record` and `run`, both through `ledger.record`. |
| `ledger.json.lock` | Lock file, left in place after use. |
| `ledger.json.bad-<timestamp>` | Copy of a corrupt ledger. |
| `providers.json` | Optional. Replaces the shipped provider list whole. Localhost URLs only. |
| `manifest.json` | Phase 0 manifest. |

## Exit codes

| Code | Meaning |
|---|---|
| 0 | success |
| 1 | runtime error: bad catalog, rules or providers file (including a path that exists but is not a readable file), lock timeout, unreadable file, no matching rule; for `run`, every attempt failed |
| 2 | usage error: argparse errors, unknown model id in `ledger record`, empty prompt in `run` |
| 3 | no route (for `run`: at the first attempt) |
