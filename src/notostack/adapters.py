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
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from notostack.catalog import read_data

PROVIDERS_FILENAME = "providers.json"
CHAT_PATH = "/chat/completions"
# ponytail: one fixed timeout; local generation on a slow machine is the ceiling. Make it per-provider if needed.
REQUEST_TIMEOUT_SECONDS = 300.0
ALLOWED_SCHEMES = frozenset({"http", "https"})
LOCALHOST_NAMES = frozenset({"localhost"})


class AdapterError(Exception):
    def __init__(self, message: str, headers: Mapping[str, str] | None = None) -> None:
        super().__init__(message)
        self.headers = headers


class ProviderConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Completion:
    text: str
    model: str
    tokens: int
    headers: Mapping[str, str] = field(default_factory=dict)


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


def parse_providers(text: str, source: str = PROVIDERS_FILENAME) -> dict[str, str]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ProviderConfigError(f"{source}: invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ProviderConfigError(f"{source}: top level must be an object of provider name to base URL")
    providers: dict[str, str] = {}
    for name, url in data.items():
        if not isinstance(url, str) or not is_loopback_url(url):
            raise ProviderConfigError(f"{source}: provider {name!r} must be an http(s) URL on localhost, got {url!r}")
        providers[name] = url.rstrip("/")
    return providers


def load_providers(home: Path) -> dict[str, str]:
    text, source = read_data(home, PROVIDERS_FILENAME)
    return parse_providers(text, source)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    # A redirect could leave localhost, so 3xx is returned as an HTTPError instead of followed.
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def _opener() -> urllib.request.OpenerDirector:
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
    model = data.get("model")
    return Completion(
        text=text,
        model=model if isinstance(model, str) and model else requested,
        tokens=tokens if isinstance(tokens, int) and not isinstance(tokens, bool) and tokens >= 0 else 0,
        headers=headers,
    )


def openai_compatible(base_url: str, timeout: float = REQUEST_TIMEOUT_SECONDS) -> Adapter:
    """Adapter for an OpenAI-compatible chat endpoint on localhost (Ollama, LiteLLM proxy)."""
    if not is_loopback_url(base_url):
        raise ProviderConfigError(f"refusing non-localhost provider URL {base_url!r}")
    url = base_url.rstrip("/") + CHAT_PATH
    opener = _opener()

    def complete(model_id: str, prompt: str) -> Completion:
        payload = {"model": model_id, "messages": [{"role": "user", "content": prompt}], "stream": False}
        request = urllib.request.Request(
            url, data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST"
        )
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
    return {name: openai_compatible(url) for name, url in load_providers(home).items()}
