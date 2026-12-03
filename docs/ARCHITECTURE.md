# Architecture

## Modules (`src/notostack/`)

| Module | Role |
|---|---|
| `catalog.py` | Loads and validates `models.json` and `rules.json` (shipped or override). Defines tiers, task types, `Model`, `Rule`, `CatalogError`. |
| `fileio.py` | `file_lock` (OS lock on a sidecar file), `atomic_write_text`, `replace_with_retry`, `LockTimeout`. |
| `ledger.py` | Ledger types, `parse_headers`, `apply_record` (pure), `remaining`, `load_ledger` (read-only), `record` (lock, read, update, write), `UnknownModel`. |
| `router.py` | `route`, `next_tier`, `Decision`, `NoRoute`, `RouteError`. Pure: no I/O. |
| `routing_cli.py` | The `route` and `ledger` argparse commands and their exit-code handling. |
| `cli.py` | Entry point. Builds the parser, dispatches. `Context` carries the home directory and clock so tests can inject them. |

Other modules (`doctor`, `consent`, `manifest`, `markers`, `jsonkey`, `registry`, `paths`, `textfile`) belong to Phase 0.

## Data flow

`route`:

1. `cli.main` parses arguments (usage errors exit 2).
2. `routing_cli` loads the catalog and rules from `<home>` or the shipped data (`catalog`), and the ledger with `load_ledger`. A corrupt ledger gives a warning and an empty in-memory ledger. Nothing is written.
3. `router.route` finds the first matching rule, walks tiers upward from its minimum tier, and picks the model with the best remaining budget (`ledger.remaining`).
4. The result is printed. `NoRoute` exits 3, other errors exit 1.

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
| `ledger.json` | Quota ledger. Written only by `ledger record`. |
| `ledger.json.lock` | Lock file, left in place after use. |
| `ledger.json.bad-<timestamp>` | Copy of a corrupt ledger. |
| `manifest.json` | Phase 0 manifest. |

## Exit codes

| Code | Meaning |
|---|---|
| 0 | success |
| 1 | runtime error: bad catalog or rules file (including a path that exists but is not a readable file), lock timeout, unreadable file, no matching rule |
| 2 | usage error: argparse errors, unknown model id in `ledger record` |
| 3 | no route |
