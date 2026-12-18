"""Decision log of the PreToolUse hook: one JSON line per Agent/Task decision in ``<home>/hook_log.jsonl``.

Records hold routing metadata only (ids, tool and task names, token estimate, tiers). Never the prompt.
"""

import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

LOG_FILENAME = "hook_log.jsonl"
ROTATED_FILENAME = LOG_FILENAME + ".1"
MAX_LOG_BYTES = 5 * 1024 * 1024
LOG_FILE_MODE = 0o600
# ponytail: ceiling is one rotated file, so history is capped near 10 MB. Longer history needs a real log store.


def _too_big(path: Path) -> bool:
    try:
        return path.stat().st_size > MAX_LOG_BYTES
    except FileNotFoundError:
        return False


def append_record(home: Path, record: Mapping[str, Any]) -> None:
    """Append one line. Rotates to ``.1`` first when the current file is over the ceiling."""
    path = home / LOG_FILENAME
    if _too_big(path):
        os.replace(path, home / ROTATED_FILENAME)
    line = json.dumps(dict(record), ensure_ascii=False) + "\n"
    # Never creates the home: open fails when it is missing. A new file is 0600; a broader one is tightened.
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, LOG_FILE_MODE)
    with os.fdopen(fd, "a", encoding="utf-8") as handle:
        if os.name != "nt" and os.fstat(fd).st_mode & ~LOG_FILE_MODE & 0o777:
            os.fchmod(fd, LOG_FILE_MODE)
        handle.write(line)


def _parse_lines(path: Path) -> tuple[list[dict[str, Any]], int]:
    records: list[dict[str, Any]] = []
    skipped = 0
    try:
        handle = path.open(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return records, skipped
    with handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                value = json.loads(line)
            except json.JSONDecodeError:
                skipped += 1
                continue
            if isinstance(value, dict):
                records.append(value)
            else:
                skipped += 1
    return records, skipped


def read_records(home: Path) -> tuple[tuple[dict[str, Any], ...], int]:
    """Records from the rotated file, then the current one, and how many lines were skipped. Read-only."""
    old, old_skipped = _parse_lines(home / ROTATED_FILENAME)
    current, current_skipped = _parse_lines(home / LOG_FILENAME)
    return tuple(old + current), old_skipped + current_skipped
