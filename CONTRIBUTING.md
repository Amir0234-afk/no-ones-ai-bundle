# Contributing

## Tests

```
uv run python -m unittest discover -s tests
```

The suite uses the standard library `unittest` only.

## Coverage

`coverage` is not a project dependency. Run it ephemerally:

```
uv run --with coverage coverage run --source=src/notostack -m unittest discover -s tests
uv run --with coverage coverage report -m
```

The target is 80% overall and per new file.

## CI

`.github/workflows/ci.yml` runs on push, pull request and manual dispatch:

- `test`: ubuntu-latest, windows-latest and macos-latest, each on Python 3.10, 3.12 and 3.14.
- `wheel`: builds the wheel on ubuntu-latest and checks the package data.
- `install`: a real install, reinstall and uninstall round trip on ubuntu, macos and Windows (PowerShell 5.1 and pwsh).

## Rules

- No new dependencies and no network in core logic.
- Everything must work on Windows, macOS and Linux.
- Pin versions exactly.
