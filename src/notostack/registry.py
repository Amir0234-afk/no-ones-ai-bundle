import json
from dataclasses import dataclass
from importlib.resources import files
from typing import Any

from notostack.manifest import PINNED_VERSION_PATTERN

REGISTRY_FIELDS = frozenset({"tool", "pinned_version", "license", "license_url", "needs_node"})
BUNDLED_REGISTRY_PATH = ("data", "tools.json")
LICENSE_URL_PREFIX = "https://"


class RegistryError(ValueError):
    pass


@dataclass(frozen=True)
class ToolSpec:
    tool: str
    pinned_version: str
    license: str
    license_url: str
    needs_node: bool


def _parse_text(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise RegistryError(f"{where} must be a non-empty string")
    return value


def _parse_spec(value: Any) -> ToolSpec:
    if not isinstance(value, dict):
        raise RegistryError("registry entries must be objects")
    missing = REGISTRY_FIELDS - value.keys()
    unknown = value.keys() - REGISTRY_FIELDS
    if missing:
        raise RegistryError(f"registry entry is missing fields: {sorted(missing)}")
    if unknown:
        raise RegistryError(f"registry entry has unknown fields: {sorted(unknown)}")
    pinned_version = _parse_text(value["pinned_version"], "pinned_version")
    if PINNED_VERSION_PATTERN.fullmatch(pinned_version) is None:
        raise RegistryError(f"pinned_version must be an exact version, got {pinned_version!r}")
    license_url = _parse_text(value["license_url"], "license_url")
    if not license_url.startswith(LICENSE_URL_PREFIX):
        raise RegistryError("license_url must be an https:// URL")
    if not isinstance(value["needs_node"], bool):
        raise RegistryError("needs_node must be a boolean")
    return ToolSpec(
        tool=_parse_text(value["tool"], "tool"),
        pinned_version=pinned_version,
        license=_parse_text(value["license"], "license"),
        license_url=license_url,
        needs_node=value["needs_node"],
    )


def load_registry(text: str) -> tuple[ToolSpec, ...]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise RegistryError(f"registry is not valid JSON: {exc}") from exc
    if not isinstance(data, list):
        raise RegistryError("registry must be a list")
    specs = tuple(_parse_spec(item) for item in data)
    names = [spec.tool for spec in specs]
    if len(set(names)) != len(names):
        raise RegistryError("registry contains duplicate tool names")
    return specs


def load_bundled_registry() -> tuple[ToolSpec, ...]:
    resource = files("notostack").joinpath(*BUNDLED_REGISTRY_PATH)
    return load_registry(resource.read_text(encoding="utf-8"))


def find_tool(registry: tuple[ToolSpec, ...], name: str) -> ToolSpec | None:
    return next((spec for spec in registry if spec.tool == name), None)
