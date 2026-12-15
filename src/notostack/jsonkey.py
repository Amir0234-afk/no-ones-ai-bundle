import json
from pathlib import Path
from typing import Any

from notostack.textfile import apply_to_file

NOTOSTACK_KEY = "_notostack"
DEFAULT_INDENT = "  "
EMPTY_OBJECT_TEXT = "{}"


class JsonKeyError(ValueError):
    pass


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise JsonKeyError(f"duplicate key {key!r}")
        result[key] = value
    return result


def parse_object(text: str) -> dict[str, Any]:
    try:
        data = json.loads(text, object_pairs_hook=_reject_duplicate_keys)
    except json.JSONDecodeError as exc:
        raise JsonKeyError(f"not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise JsonKeyError("top-level JSON value must be an object")
    return data


def _detect_indent(text: str) -> str | None:
    if "\n" not in text.strip():
        return None
    for line in text.splitlines():
        content = line.lstrip(" \t")
        if content and len(line) != len(content):
            return line[: len(line) - len(content)]
    return DEFAULT_INDENT


def serialize_like(data: dict[str, Any], original: str) -> str:
    newline = "\r\n" if "\r\n" in original else "\n"
    try:
        text = json.dumps(data, indent=_detect_indent(original), ensure_ascii=False)
    except TypeError as exc:
        raise JsonKeyError(f"value is not JSON serializable: {exc}") from exc
    text = text.replace("\n", newline)
    if original.endswith("\n"):
        text += newline
    return text


def set_json_key(text: str, key: str, value: Any) -> str:
    data = parse_object(text)
    return serialize_like({**data, key: value}, text)


def remove_json_key(text: str, key: str) -> str:
    data = parse_object(text)
    if key not in data:
        return text
    return serialize_like({k: v for k, v in data.items() if k != key}, text)


def set_json_key_in_file(path: Path, key: str, value: Any) -> bool:
    return apply_to_file(path, lambda text: set_json_key(text, key, value), EMPTY_OBJECT_TEXT)


def remove_json_key_in_file(path: Path, key: str) -> bool:
    return apply_to_file(path, lambda text: remove_json_key(text, key), EMPTY_OBJECT_TEXT)
