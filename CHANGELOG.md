# Changelog

## v0.1.0 - 2026-12-03

Not yet tagged on this content. The existing `v0.1.0` tag points at the rename commit and moves to the release commit before release. Nothing was published from the old tag.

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
