"""Install notostack's PreToolUse hook group and CLAUDE.md routing advice; remove them exactly.

Hooks must live inside Claude Code's own ``hooks`` key, so the ``_notostack`` owned-key scheme
cannot hold them. Instead the manifest records the exact group added and what had to be created
for it (the file, the ``hooks`` key or the event array). Uninstall removes groups equal to the
recorded one, wherever they moved, and deletes a container only when notostack created it and it
is empty. The CLAUDE.md advice is a marked block generated from rules.json.
"""

import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

from notostack.catalog import OTHER_SUBAGENTS, TASK_TYPES, TIERS, Rule, load_rules, load_subagents
from notostack.hook_handler import EVENT, HOME_FLAG, MODULE, matcher
from notostack.jsonkey import JsonKeyError, parse_object, serialize_like
from notostack.manifest import HOOK_CREATED, HookEntry, Manifest, OwnedBlock, update_manifest
from notostack.markers import HTML_STYLE, remove_block, upsert_block
from notostack.textfile import apply_to_file

CLAUDE_DIRNAME = ".claude"
SETTINGS_FILENAME = "settings.json"
CLAUDE_MD_FILENAME = "CLAUDE.md"
BLOCK_ID = "routing"
HOOK_TIMEOUT_SECONDS = 10
NEW_SETTINGS_TEXT = "{\n}\n"  # a created settings.json gets two-space indent and a final newline
REMOVABLE_EVENT = frozenset(HOOK_CREATED[:3])  # file, hooks_key, event
REMOVABLE_HOOKS_KEY = frozenset(HOOK_CREATED[:2])  # file, hooks_key


class HooksError(Exception):
    pass


def claude_dir() -> Path:
    return Path.home() / CLAUDE_DIRNAME


def hook_group(home: Path, python: str = sys.executable) -> dict[str, Any]:
    # Exec form (command plus args): no shell, so paths with spaces need no quoting on any OS.
    return {
        "matcher": matcher(),
        "hooks": [{
            "type": "command",
            "command": python,
            "args": ["-m", MODULE, HOME_FLAG, str(home)],
            "timeout": HOOK_TIMEOUT_SECONDS,
        }],
    }


def _event_groups(data: dict[str, Any], event: str) -> list[Any] | None:
    hooks = data.get("hooks")
    if hooks is None:
        return None
    if not isinstance(hooks, dict):
        raise HooksError("settings: \"hooks\" must be an object")
    groups = hooks.get(event)
    if groups is not None and not isinstance(groups, list):
        raise HooksError(f"settings: \"hooks.{event}\" must be a list")
    return groups


def add_group(data: dict[str, Any], event: str, group: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """New settings data with the group appended, and the outermost thing created to hold it."""
    groups = _event_groups(data, event)
    if "hooks" not in data:
        return {**data, "hooks": {event: [group]}}, "hooks_key"
    if groups is None:
        return {**data, "hooks": {**data["hooks"], event: [group]}}, "event"
    return {**data, "hooks": {**data["hooks"], event: [*groups, group]}}, "none"


def remove_group(data: dict[str, Any], entry: HookEntry) -> tuple[dict[str, Any], bool]:
    """New settings data without groups equal to the recorded one, and whether one was found."""
    groups = _event_groups(data, entry.event)
    if groups is None:
        return data, False
    kept = [group for group in groups if group != entry.group]
    hooks = {**data["hooks"], entry.event: kept}
    if not kept and entry.created in REMOVABLE_EVENT:
        hooks = {key: value for key, value in hooks.items() if key != entry.event}
    if not hooks and entry.created in REMOVABLE_HOOKS_KEY:
        return {key: value for key, value in data.items() if key != "hooks"}, len(kept) != len(groups)
    return {**data, "hooks": hooks}, len(kept) != len(groups)


def _read_settings(path: Path) -> tuple[str, dict[str, Any]]:
    text = path.read_bytes().decode("utf-8") if path.exists() else NEW_SETTINGS_TEXT
    try:
        return text, parse_object(text)
    except JsonKeyError as exc:
        raise HooksError(f"{path}: {exc}") from exc


def _write_if_changed(path: Path, original: str, updated: str, existed: bool) -> None:
    if updated != original or not existed:
        path.write_bytes(updated.encode("utf-8"))  # in place, like the other writers: mode is kept


def _install_hook(path: Path, group: dict[str, Any], previous: HookEntry | None) -> HookEntry:
    existed = path.exists()
    original, data = _read_settings(path)
    if previous is not None:
        data, _ = remove_group(data, previous)
    data, created = add_group(data, EVENT, group)
    if not existed or (previous is not None and previous.created == "file"):
        created = "file"
    _write_if_changed(path, original, serialize_like(data, original), existed)
    return HookEntry(path=str(path), event=EVENT, group=group, created=created)


def _uninstall_hook(entry: HookEntry) -> bool:
    path = Path(entry.path)
    if not path.exists():
        return False
    original, data = _read_settings(path)
    data, found = remove_group(data, entry)
    if entry.created == "file" and not data:
        path.unlink()
    else:
        _write_if_changed(path, original, serialize_like(data, original), existed=True)
    return found


def _sizes(rules: list[Rule]) -> str:
    parts = []
    for rule in rules:
        if rule.max_size_tokens is not None:
            parts.append(f"up to {rule.max_size_tokens} tokens {rule.min_tier}")
        else:
            parts.append(f"{'larger' if parts else 'any size'} {rule.min_tier}")
    return ", ".join(parts)


def render_advice(rules: tuple[Rule, ...], subagents: dict[str, str]) -> str:
    """CLAUDE.md advice, generated from rules.json so the two cannot drift."""
    lines = [
        "## Model routing (notostack)",
        "",
        "Generated by notostack from its rules.json. Advice only. A notostack hook sets the model of",
        "subagent (Agent) calls to the routed Claude tier and tells you when it does.",
        "",
        f"Tiers, cheapest first: {', '.join(TIERS)}. Use the lowest tier the task's rule allows.",
        "Minimum tier by task type and estimated size (about 4 characters per token):",
        "",
    ]
    lines += [f"- {t}: {_sizes([r for r in rules if r.task_type == t])}" for t in TASK_TYPES]
    named = [f"{name}: {task}" for name, task in subagents.items() if name != OTHER_SUBAGENTS]
    lines += [
        "",
        f"Subagent type to task type: {'; '.join(named)}; any other: {subagents[OTHER_SUBAGENTS]}.",
        "For a task whose minimum tier is local or free, `notostack run --task-type TYPE PROMPT`",
        "sends it to a local or free model instead of Claude.",
    ]
    return "\n".join(lines)


def _install_block(path: Path, body: str, previous: OwnedBlock | None) -> OwnedBlock:
    created = not path.exists() or (previous is not None and previous.created_file)
    apply_to_file(path, lambda text: upsert_block(text, BLOCK_ID, body, HTML_STYLE))
    return OwnedBlock(path=str(path), block_id=BLOCK_ID, created_file=created)


def _uninstall_block(block: OwnedBlock) -> None:
    path = Path(block.path)
    if not path.exists():
        return
    apply_to_file(path, lambda text: remove_block(text, block.block_id, HTML_STYLE))
    if block.created_file and not path.read_bytes():
        path.unlink()


def install(home: Path, claude: Path | None = None, python: str = sys.executable) -> None:
    """Add (or refresh) the hook group in <claude>/settings.json and the advice block in CLAUDE.md."""
    claude = claude_dir() if claude is None else claude
    if not claude.is_dir():
        raise HooksError(f"{claude} not found: is Claude Code installed?")
    settings, claude_md = claude / SETTINGS_FILENAME, claude / CLAUDE_MD_FILENAME
    advice = render_advice(load_rules(home, lambda _: None), load_subagents(home))
    group = hook_group(home, python)

    def change(manifest: Manifest) -> Manifest:
        old_hook = next((h for h in manifest.hooks if (h.path, h.event) == (str(settings), EVENT)), None)
        old_block = next((b for b in manifest.blocks if (b.path, b.block_id) == (str(claude_md), BLOCK_ID)), None)
        current = claude_md.read_bytes().decode("utf-8") if claude_md.exists() else ""
        upsert_block(current, BLOCK_ID, advice, HTML_STYLE)  # a malformed block fails here, before any write
        hook = _install_hook(settings, group, old_hook)
        block = _install_block(claude_md, advice, old_block)
        return replace(
            manifest,
            hooks=(*(h for h in manifest.hooks if h is not old_hook), hook),
            blocks=(*(b for b in manifest.blocks if b is not old_block), block),
        )

    update_manifest(home, change)


def uninstall(home: Path) -> list[str]:
    """Remove every recorded hook group and block. Returns warnings for groups no longer found."""
    warnings: list[str] = []

    def change(manifest: Manifest) -> Manifest:
        for entry in manifest.hooks:
            if not _uninstall_hook(entry):
                warnings.append(f"{entry.path}: notostack's {entry.event} hook group was not found (edited by hand?)")
        for block in manifest.blocks:
            _uninstall_block(block)
        return replace(manifest, hooks=(), blocks=())

    update_manifest(home, change)
    return warnings
