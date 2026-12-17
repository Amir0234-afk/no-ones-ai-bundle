from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timezone

from notostack.manifest import Consent, Manifest, ToolEntry
from notostack.registry import ToolSpec

ACCEPT_ANSWERS = frozenset({"yes", "y"})
PROMPT_TEXT = "Accept this license? [y/N] "
TIMESTAMP_SECONDS = "seconds"

Ask = Callable[[str], str]
Write = Callable[[str], None]
Clock = Callable[[], datetime]


def is_accepted_answer(answer: str) -> bool:
    return answer.strip().lower() in ACCEPT_ANSWERS


def has_consent(manifest: Manifest, tool: str, pinned_version: str) -> bool:
    return any(
        entry.tool == tool and entry.pinned_version == pinned_version and entry.consent.accepted
        for entry in manifest.tools
    )


def record_consent(manifest: Manifest, spec: ToolSpec, when: datetime) -> Manifest:
    timestamp = when.astimezone(timezone.utc).isoformat(timespec=TIMESTAMP_SECONDS)
    entry = ToolEntry(
        tool=spec.tool,
        pinned_version=spec.pinned_version,
        license=spec.license,
        consent=Consent(accepted=True, timestamp=timestamp),
        files_touched=(),
        marked_blocks=(),
        json_keys=(),
    )
    return replace(manifest, tools=(*manifest.tools, entry))


def license_lines(spec: ToolSpec) -> tuple[str, ...]:
    """The tool, its license and its license URL: what an accept question shows."""
    return (
        f"Tool:    {spec.tool} {spec.pinned_version}",
        f"License: {spec.license}",
        f"URL:     {spec.license_url}",
    )


def _show(spec: ToolSpec, write: Write) -> None:
    for line in license_lines(spec):
        write(line)


def _prompt(ask: Ask) -> bool:
    try:
        answer = ask(PROMPT_TEXT)
    except EOFError:
        return False
    return is_accepted_answer(answer)


def grant_consent(
    manifest: Manifest,
    spec: ToolSpec,
    *,
    accepted: frozenset[str],
    ask: Ask | None,
    write: Write,
    clock: Clock,
) -> tuple[Manifest, bool]:
    if has_consent(manifest, spec.tool, spec.pinned_version):
        return manifest, True
    flagged = spec.tool in accepted
    if flagged or ask is not None:
        _show(spec, write)  # an acceptance flag skips the question, never the text
    granted = flagged or (ask is not None and _prompt(ask))
    if not granted:
        return manifest, False
    return record_consent(manifest, spec, clock()), True
