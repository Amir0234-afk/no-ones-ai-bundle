"""The shared rules file: one template in the repo, rendered as a copy into each target.

The template (``data/shared_rules.md``, or ``<home>/shared_rules.md``) is filled from rules.json,
so the advice and the routing data cannot drift. Each target gets a marked block, tracked in the
manifest's ``blocks`` list and removed exactly on uninstall. Copies, not symlinks, until after V1.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from string import Template

from notostack.catalog import (
    OTHER_SUBAGENTS, TASK_TYPES, TIERS, Rule, load_models, load_rules, load_subagents, read_data,
)
from notostack.claude_hooks import claude_dir
from notostack.manifest import Manifest, OwnedBlock, update_manifest
from notostack.markers import HTML_STYLE, remove_block, upsert_block
from notostack.textfile import apply_to_file

TEMPLATE_FILENAME = "shared_rules.md"


class SharedRulesError(Exception):
    pass


@dataclass(frozen=True)
class Target:
    root: Callable[[], Path]  # the directory that must already exist
    filename: str
    block_id: str


# Only targets SOT lists. A new target (after V1: AGENTS.md for Codex) is one more entry.
TARGETS: dict[str, Target] = {
    "claude-code": Target(root=claude_dir, filename="CLAUDE.md", block_id="routing"),
}


def _sizes(rules: list[Rule]) -> str:
    parts = []
    for rule in rules:
        if rule.max_size_tokens is not None:
            parts.append(f"up to {rule.max_size_tokens} tokens {rule.min_tier}")
        else:
            parts.append(f"{'larger' if parts else 'any size'} {rule.min_tier}")
    return ", ".join(parts)


def _run_advice(home: Path) -> str:
    """Suggest `notostack run` only when the catalog has a model that is not Claude."""
    found = {model.tier for model in load_models(home)}
    cheap = [tier for tier in ("local", "free") if tier in found]
    if not cheap:
        return ""
    # A task whose minimum is local can climb to a free model, never the other way round.
    minimum = "local or free" if "free" in cheap else "local"
    return (f"For a task whose minimum tier is {minimum}, `notostack run --task-type TYPE PROMPT`\n"
            f"sends it to a {' or '.join(cheap)} model instead of Claude.")


def render(home: Path) -> str:
    """The shared rules text: the template filled from rules.json."""
    rules, subagents = load_rules(home, lambda _: None), load_subagents(home)
    named = [f"{name}: {task}" for name, task in subagents.items() if name != OTHER_SUBAGENTS]
    text, source = read_data(home, TEMPLATE_FILENAME)
    try:
        return Template(text).substitute(
            tiers=", ".join(TIERS),
            task_rules="\n".join(f"- {t}: {_sizes([r for r in rules if r.task_type == t])}" for t in TASK_TYPES),
            subagents=f"{'; '.join(named)}; any other: {subagents[OTHER_SUBAGENTS]}",
            run_advice=_run_advice(home),
        ).rstrip("\n")
    except (KeyError, ValueError) as exc:
        raise SharedRulesError(f"{source}: unknown or malformed placeholder: {exc}") from None


def _install_block(path: Path, block_id: str, body: str, previous: OwnedBlock | None) -> OwnedBlock:
    created = not path.exists() or (previous is not None and previous.created_file)
    apply_to_file(path, lambda text: upsert_block(text, block_id, body, HTML_STYLE))
    return OwnedBlock(path=str(path), block_id=block_id, created_file=created)


def _uninstall_block(block: OwnedBlock) -> None:
    path = Path(block.path)
    if not path.exists():
        return
    apply_to_file(path, lambda text: remove_block(text, block.block_id, HTML_STYLE))
    if block.created_file and not path.read_bytes():
        path.unlink()


def install(home: Path, roots: Mapping[str, Path] | None = None) -> None:
    """Write (or refresh) the rendered copy into every target. Idempotent."""
    body = render(home)
    paths = {}
    for name, target in TARGETS.items():
        root = (roots or {}).get(name) or target.root()
        if not root.is_dir():
            raise SharedRulesError(f"{root} not found: is the {name} target installed?")
        paths[name] = root / target.filename

    def change(manifest: Manifest) -> Manifest:
        for name, path in paths.items():  # validate every target before writing any
            current = path.read_bytes().decode("utf-8") if path.exists() else ""
            upsert_block(current, TARGETS[name].block_id, body, HTML_STYLE)
        blocks = list(manifest.blocks)
        for name, path in paths.items():
            key = (str(path), TARGETS[name].block_id)
            previous = next((b for b in blocks if (b.path, b.block_id) == key), None)
            blocks = [b for b in blocks if b is not previous]
            blocks.append(_install_block(path, TARGETS[name].block_id, body, previous))
        return replace(manifest, blocks=tuple(blocks))

    update_manifest(home, change)


def uninstall(home: Path) -> None:
    """Remove every recorded block. A file notostack created is deleted once it is empty."""

    def change(manifest: Manifest) -> Manifest:
        for block in manifest.blocks:
            _uninstall_block(block)
        return replace(manifest, blocks=())

    update_manifest(home, change)
