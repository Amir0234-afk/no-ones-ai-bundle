# No One's AI Bundle (`tstack`)

A cross-platform installer that reduces AI coding token use across Claude Code and other agents. It changes only what it declares in a manifest, and every change is reversible.

Status: Phase 0 (v0.1), in progress. `install`, `uninstall` and `doctor` are stubs. `version` works.

## Development

```
uv run tstack version
uv run python -m unittest discover -s tests
```

## Known limits

- JSON files (for example `settings.json`) get one tstack-owned top-level key, `_tstack`. Key order and values of other keys are kept. The file is re-serialized with `json.dumps` using the detected indent (spaces or tabs) and the trailing-newline state of the original. Non-canonical formatting (inline arrays, custom spacing, extra blank lines) is normalized on first write. Files already in canonical `json.dumps` form round-trip byte-identically.
- Python 3.10 is the declared floor and is untested until CI.
- Phase 1 hooks must live inside Claude Code's own `hooks` key. The owned `_tstack` key does not cover them. Phase 1 needs a separate mechanism, which is not designed yet.
- Marked text blocks (CLAUDE.md and env files) are for text files only. Their content must not contain its own begin or end marker line.
- Consent: `tstack consent <tool>` shows the license and asks; only `yes` or `y` (any case, surrounding spaces ignored) accepts. `--accept-license` accepts without prompting. Without a TTY and without the flag, it declines and exits 1. Consent is recorded per tool and version, and a version change needs a new prompt.
- Consent accepted by `tstack consent` is not persisted yet. Manifest writes come with `tstack install`.
- Planned shape: `tstack install --accept-license TOOL`, repeatable. The consent library already takes a set of accepted tool names. `install` is not wired yet.
- The tool registry ships empty. Its package data is verified only with the editable install, not a built wheel, until CI.
- `tstack doctor` reads the environment only, with no writes and no network. Its probes are `uv --version` and `node --version`, and only when a registered tool needs Node.
- The manifest path is `$TSTACK_HOME/manifest.json`, or `~/.tstack/manifest.json` when `TSTACK_HOME` is unset. Nothing creates or reads it yet.

## License

MIT. See [LICENSE](LICENSE).
