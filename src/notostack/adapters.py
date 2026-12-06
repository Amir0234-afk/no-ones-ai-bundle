"""Provider adapters: send one prompt to one model and report what came back.

An adapter is any callable ``(model_id, prompt) -> Completion``. It raises ``AdapterError``
on failure. ``AdapterError.headers`` is the response headers when the provider answered
(the request counts against its quota) and ``None`` when nothing answered.
"""

import ipaddress
import json
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any
from urllib.parse import urlsplit

from notostack.catalog import read_data

PROVIDERS_FILENAME = "providers.json"
CHAT_PATH = "/chat/completions"
# ponytail: one fixed timeout; local generation on a slow machine is the ceiling. Make it per-provider if needed.
REQUEST_TIMEOUT_SECONDS = 300.0
ALLOWED_SCHEMES = frozenset({"http", "https"})
LOCALHOST_NAMES = frozenset({"localhost"})
PROVIDER_FIELDS = frozenset({"base_url", "api_key_file"})
# LiteLLM answers with the alias in "model" and names the upstream model in this header.
ACTUAL_MODEL_HEADER = "x-litellm-model-name"


class AdapterError(Exception):
    """A failed attempt. `headers` is set when the provider answered. `completion` is set when usable
    usage data came back with the failure (tokens, cost, model), so the runner counts the call."""

    def __init__(
        self, message: str, headers: Mapping[str, str] | None = None, completion: "Completion | None" = None
    ) -> None:
        super().__init__(message)
        self.headers = headers
        self.completion = completion


class ProviderConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Completion:
    text: str
    model: str
    tokens: int
    headers: Mapping[str, str] = field(default_factory=dict)
    cost_usd: float = 0.0  # a list-price estimate when the provider reports one (the Claude tier), else 0


Adapter = Callable[[str, str], Completion]


def is_loopback_url(url: str) -> bool:
    parts = urlsplit(url)
    if parts.scheme not in ALLOWED_SCHEMES or not parts.hostname:
        return False
    if parts.hostname.lower() in LOCALHOST_NAMES:
        return True
    try:
        return ipaddress.ip_address(parts.hostname).is_loopback
    except ValueError:
        return False


@dataclass(frozen=True)
class Provider:
    base_url: str
    api_key_file: str | None = None  # relative to <home>; read at every call


def _is_inside_home(key_file: Any) -> bool:
    # Both path flavours on every OS, so "C:\\x" and "..\\x" are refused on Linux too.
    if not isinstance(key_file, str) or not key_file:
        return False
    for flavour in (PurePosixPath, PureWindowsPath):
        path = flavour(key_file)
        if path.anchor or ".." in path.parts:
            return False
    return True


def _parse_provider(name: str, value: Any, source: str) -> Provider:
    if isinstance(value, str):
        value = {"base_url": value}
    if not isinstance(value, dict) or not value.keys() <= PROVIDER_FIELDS or "base_url" not in value:
        raise ProviderConfigError(f"{source}: provider {name!r} must be a URL or {{base_url, api_key_file?}}")
    url, key_file = value["base_url"], value.get("api_key_file")
    if not isinstance(url, str) or not is_loopback_url(url):
        raise ProviderConfigError(f"{source}: provider {name!r} must be an http(s) URL on localhost, got {url!r}")
    if key_file is not None and not _is_inside_home(key_file):
        raise ProviderConfigError(f"{source}: provider {name!r} api_key_file must be a path relative to the home")
    return Provider(base_url=url.rstrip("/"), api_key_file=key_file)


def parse_providers(text: str, source: str = PROVIDERS_FILENAME) -> dict[str, Provider]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ProviderConfigError(f"{source}: invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ProviderConfigError(f"{source}: top level must be an object of provider name to base URL")
    return {name: _parse_provider(name, value, source) for name, value in data.items()}


def load_providers(home: Path) -> dict[str, Provider]:
    text, source = read_data(home, PROVIDERS_FILENAME)
    return parse_providers(text, source)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    # A redirect could leave localhost, so 3xx is returned as an HTTPError instead of followed.
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def local_opener() -> urllib.request.OpenerDirector:
    # Empty ProxyHandler: environment proxies are never used, so requests stay on localhost.
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


def _parse_completion(body: bytes, requested: str, headers: Mapping[str, str]) -> Completion:
    try:
        data = json.loads(body)
        text = data["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise AdapterError(f"malformed response: {exc}", headers) from exc
    if not isinstance(text, str):
        raise AdapterError("malformed response: content is not text", headers)
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    tokens = usage.get("total_tokens")
    lowered = {key.lower(): value for key, value in headers.items()}
    model = lowered.get(ACTUAL_MODEL_HEADER) or data.get("model")
    return Completion(
        text=text,
        model=model if isinstance(model, str) and model else requested,
        tokens=tokens if isinstance(tokens, int) and not isinstance(tokens, bool) and tokens >= 0 else 0,
        headers=headers,
    )


def _read_key(path: Path) -> str:
    try:
        key = path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise AdapterError(f"no API key at {path} (is the gateway running?): {type(exc).__name__}") from None
    if not key:
        raise AdapterError(f"API key file {path} is empty")
    return key


def openai_compatible(
    base_url: str, timeout: float = REQUEST_TIMEOUT_SECONDS, api_key_file: Path | None = None
) -> Adapter:
    """Adapter for an OpenAI-compatible chat endpoint on localhost (Ollama, LiteLLM proxy)."""
    if not is_loopback_url(base_url):
        raise ProviderConfigError(f"refusing non-localhost provider URL {base_url!r}")
    url = base_url.rstrip("/") + CHAT_PATH
    opener = local_opener()

    def complete(model_id: str, prompt: str) -> Completion:
        payload = {"model": model_id, "messages": [{"role": "user", "content": prompt}], "stream": False}
        headers = {"Content-Type": "application/json"}
        if api_key_file is not None:
            headers["Authorization"] = f"Bearer {_read_key(api_key_file)}"
        request = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
        try:
            with opener.open(request, timeout=timeout) as response:
                headers = dict(response.headers.items())
                body = response.read()
        except urllib.error.HTTPError as exc:
            with exc:
                raise AdapterError(f"HTTP {exc.code} from {url}", dict(exc.headers.items())) from exc
        except (urllib.error.URLError, OSError) as exc:
            raise AdapterError(f"cannot reach {url}: {exc}") from exc
        return _parse_completion(body, model_id, headers)

    return complete


def build_adapters(home: Path) -> dict[str, Adapter]:
    from notostack.claude_adapter import claude_cli  # imported here: it needs this module's types

    built = {
        name: openai_compatible(p.base_url, api_key_file=home / p.api_key_file if p.api_key_file else None)
        for name, p in load_providers(home).items()
    }
    return {**built, "anthropic": claude_cli(home)}
