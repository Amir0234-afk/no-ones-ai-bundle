import json
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from notostack.markers import is_valid_block_id

SCHEMA_VERSION = 1
PINNED_VERSION_PATTERN = re.compile(r"[0-9][0-9A-Za-z.+!-]*")
MANIFEST_INDENT = 2
MANIFEST_FIELDS = frozenset({"schema_version", "tools"})
TOOL_FIELDS = frozenset(
    {"tool", "pinned_version", "license", "consent", "files_touched", "marked_blocks", "json_keys"}
)


class ManifestError(ValueError):
    pass


@dataclass(frozen=True)
class Consent:
    accepted: bool
    timestamp: str | None


@dataclass(frozen=True)
class MarkedBlock:
    path: str
    block_id: str


@dataclass(frozen=True)
class JsonKey:
    path: str
    key: str


@dataclass(frozen=True)
class ToolEntry:
    tool: str
    pinned_version: str
    license: str
    consent: Consent
    files_touched: tuple[str, ...]
    marked_blocks: tuple[MarkedBlock, ...]
    json_keys: tuple[JsonKey, ...]


@dataclass(frozen=True)
class Manifest:
    schema_version: int
    tools: tuple[ToolEntry, ...]


def empty_manifest() -> Manifest:
    return Manifest(schema_version=SCHEMA_VERSION, tools=())


def _mapping(value: Any, where: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ManifestError(f"{where} must be an object")
    return value


def _check_fields(data: dict[str, Any], expected: frozenset[str], where: str) -> None:
    missing = expected - data.keys()
    unknown = data.keys() - expected
    if missing:
        raise ManifestError(f"{where} is missing fields: {sorted(missing)}")
    if unknown:
        raise ManifestError(f"{where} has unknown fields: {sorted(unknown)}")


def _text(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ManifestError(f"{where} must be a non-empty string")
    return value


def _unique_texts(value: Any, where: str) -> tuple[str, ...]:
    if not isinstance(value, list):
        raise ManifestError(f"{where} must be a list")
    items = tuple(_text(item, f"{where}[]") for item in value)
    if len(set(items)) != len(items):
        raise ManifestError(f"{where} contains duplicates")
    return items


def _list_of(value: Any, where: str, parse: Any) -> tuple[Any, ...]:
    if not isinstance(value, list):
        raise ManifestError(f"{where} must be a list")
    return tuple(parse(item) for item in value)


def _parse_consent(value: Any) -> Consent:
    data = _mapping(value, "consent")
    _check_fields(data, frozenset({"accepted", "timestamp"}), "consent")
    accepted, timestamp = data["accepted"], data["timestamp"]
    if not isinstance(accepted, bool):
        raise ManifestError("consent.accepted must be a boolean")
    if not accepted:
        if timestamp is not None:
            raise ManifestError("consent.timestamp must be null when not accepted")
        return Consent(accepted=False, timestamp=None)
    if not isinstance(timestamp, str):
        raise ManifestError("consent.timestamp must be a string when accepted")
    try:
        parsed = datetime.fromisoformat(timestamp)
    except ValueError as exc:
        raise ManifestError("consent.timestamp must be ISO 8601") from exc
    if parsed.tzinfo is None:
        raise ManifestError("consent.timestamp must include a UTC offset")
    return Consent(accepted=True, timestamp=timestamp)


def _parse_marked_block(value: Any) -> MarkedBlock:
    data = _mapping(value, "marked_blocks[]")
    _check_fields(data, frozenset({"path", "block_id"}), "marked_blocks[]")
    block_id = _text(data["block_id"], "marked_blocks[].block_id")
    if not is_valid_block_id(block_id):
        raise ManifestError(f"invalid block_id {block_id!r}")
    return MarkedBlock(path=_text(data["path"], "marked_blocks[].path"), block_id=block_id)


def _parse_json_key(value: Any) -> JsonKey:
    data = _mapping(value, "json_keys[]")
    _check_fields(data, frozenset({"path", "key"}), "json_keys[]")
    return JsonKey(path=_text(data["path"], "json_keys[].path"), key=_text(data["key"], "json_keys[].key"))


def _parse_tool(value: Any) -> ToolEntry:
    data = _mapping(value, "tools[]")
    _check_fields(data, TOOL_FIELDS, "tools[]")
    pinned_version = _text(data["pinned_version"], "tools[].pinned_version")
    if PINNED_VERSION_PATTERN.fullmatch(pinned_version) is None:
        raise ManifestError(f"pinned_version must be an exact version, got {pinned_version!r}")
    files = _unique_texts(data["files_touched"], "tools[].files_touched")
    marked_blocks = _list_of(data["marked_blocks"], "tools[].marked_blocks", _parse_marked_block)
    json_keys = _list_of(data["json_keys"], "tools[].json_keys", _parse_json_key)
    if len({(block.path, block.block_id) for block in marked_blocks}) != len(marked_blocks):
        raise ManifestError("marked_blocks contains duplicates")
    if len({(entry.path, entry.key) for entry in json_keys}) != len(json_keys):
        raise ManifestError("json_keys contains duplicates")
    referenced = {block.path for block in marked_blocks} | {entry.path for entry in json_keys}
    if not referenced <= set(files):
        raise ManifestError(f"paths used but not in files_touched: {sorted(referenced - set(files))}")
    return ToolEntry(
        tool=_text(data["tool"], "tools[].tool"),
        pinned_version=pinned_version,
        license=_text(data["license"], "tools[].license"),
        consent=_parse_consent(data["consent"]),
        files_touched=files,
        marked_blocks=marked_blocks,
        json_keys=json_keys,
    )


def manifest_from_dict(data: Any) -> Manifest:
    top = _mapping(data, "manifest")
    _check_fields(top, MANIFEST_FIELDS, "manifest")
    schema_version = top["schema_version"]
    if type(schema_version) is not int or schema_version != SCHEMA_VERSION:
        raise ManifestError(f"schema_version must be {SCHEMA_VERSION}, got {schema_version!r}")
    tools = _list_of(top["tools"], "tools", _parse_tool)
    if len({(entry.tool, entry.pinned_version) for entry in tools}) != len(tools):
        raise ManifestError("tools contains duplicate tool and version entries")
    return Manifest(schema_version=schema_version, tools=tools)


def manifest_to_dict(manifest: Manifest) -> dict[str, Any]:
    return {
        "schema_version": manifest.schema_version,
        "tools": [_tool_to_dict(entry) for entry in manifest.tools],
    }


def _tool_to_dict(entry: ToolEntry) -> dict[str, Any]:
    return {
        "tool": entry.tool,
        "pinned_version": entry.pinned_version,
        "license": entry.license,
        "consent": {"accepted": entry.consent.accepted, "timestamp": entry.consent.timestamp},
        "files_touched": list(entry.files_touched),
        "marked_blocks": [{"path": b.path, "block_id": b.block_id} for b in entry.marked_blocks],
        "json_keys": [{"path": k.path, "key": k.key} for k in entry.json_keys],
    }


def load_manifest(text: str) -> Manifest:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ManifestError(f"manifest is not valid JSON: {exc}") from exc
    return manifest_from_dict(data)


def dump_manifest(manifest: Manifest) -> str:
    data = manifest_to_dict(manifest)
    manifest_from_dict(data)
    return json.dumps(data, indent=MANIFEST_INDENT, ensure_ascii=False) + "\n"
