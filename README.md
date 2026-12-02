# No One's AI Bundle (`notostack`)

A cross-platform installer that reduces AI coding token use across Claude Code and other agents. It changes only what it declares in a manifest, and every change is reversible.

Status: Phase 0 (v0.1), in progress. `install`, `uninstall` and `doctor` are stubs. `version` works.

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

## Development

```
uv run notostack version
uv run python -m unittest discover -s tests
```

## Known limits

- JSON files (for example `settings.json`) get one notostack-owned top-level key, `_notostack`. Key order and values of other keys are kept. The file is re-serialized with `json.dumps` using the detected indent (spaces or tabs) and the trailing-newline state of the original. Non-canonical formatting (inline arrays, custom spacing, extra blank lines) is normalized on first write. Files already in canonical `json.dumps` form round-trip byte-identically.
- Python 3.10 is the declared floor and is verified on Linux and Windows CI, macOS pending.
- Installs are not offline. `uv tool install` fetches the build backend `uv_build==0.11.23` from PyPI. It is pinned by version, not by hash.
- Python for notostack is not pinned by the installer. If no Python 3.10 or newer is found, uv may download a managed one.
- The uv installer is pinned by SHA-256: `install.sh` `f2217f2fe451df47895a580143e2707b59c995186b47dfaa2e92b1aedf0dc764`, `install.ps1` `3f0d49a6eb9953866012065b6f119e2431d9e93d51455f7a55543002207d0183`.
- `install.sh` and `install.ps1` are not tested on macOS. `install.ps1` is tested only by its dry run on Windows CI.
- Phase 1 hooks must live inside Claude Code's own `hooks` key. The owned `_notostack` key does not cover them. Phase 1 needs a separate mechanism, which is not designed yet.
- Marked text blocks (CLAUDE.md and env files) are for text files only. Their content must not contain its own begin or end marker line.
- Consent: `notostack consent <tool>` shows the license and asks; only `yes` or `y` (any case, surrounding spaces ignored) accepts. `--accept-license` accepts without prompting. Without a TTY and without the flag, it declines and exits 1. Consent is recorded per tool and version, and a version change needs a new prompt.
- Consent accepted by `notostack consent` is not persisted yet. Manifest writes come with `notostack install`.
- Planned shape: `notostack install --accept-license TOOL`, repeatable. The consent library already takes a set of accepted tool names. `install` is not wired yet.
- The tool registry ships empty. Its package data is verified only with the editable install, not a built wheel, until CI.
- `notostack doctor` reads the environment only, with no writes and no network. Its probes are `uv --version` and `node --version`, and only when a registered tool needs Node.
- The manifest path is `$NOTOSTACK_HOME/manifest.json`, or `~/.notostack/manifest.json` when `NOTOSTACK_HOME` is unset. Nothing creates or reads it yet.

## License

MIT. See [LICENSE](LICENSE).
