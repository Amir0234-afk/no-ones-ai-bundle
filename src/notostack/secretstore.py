"""Secrets: the native OS keychain through ``keyring``, or an encrypted file where there is none.

``keyring`` and ``keyrings.cryptfile`` are the optional extra ``notostack[secrets]``. They are imported
only when a store is opened, never when this module is imported. Secret values are never printed,
logged or put in exception messages. The manifest records each secret's name and backend, not its value.
"""

import getpass
import os
import re
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Protocol

from notostack.fileio import make_private_dir
from notostack.manifest import Manifest, SecretEntry, read_manifest, update_manifest

SERVICE = "notostack"
PASSPHRASE_ENV = "NOTOSTACK_SECRETS_PASSPHRASE"
SECRETS_FILENAME = "secrets.cfg"
FILE_BACKEND = "keyrings.cryptfile.cryptfile.CryptFileKeyring"
NATIVE_PREFIX = "keyring.backends."
# Never chosen: they store nothing (fail, null) or pick a backend themselves (chainer).
NOT_NATIVE = frozenset(
    {"keyring.backends.fail.Keyring", "keyring.backends.null.Keyring", "keyring.backends.chainer.ChainerBackend"}
)
# No underscore: keyrings.cryptfile 1.3.9 escapes it in stored keys (fixed upstream, unreleased).
NAME_PATTERN = re.compile(r"[a-z0-9][a-z0-9.-]{0,63}")
EXTRA_HINT = "install the optional extra, for example: uv tool install --force 'notostack[secrets] @ <source>'"


class SecretsError(Exception):
    pass


class Backend(Protocol):
    def get_password(self, service: str, username: str) -> str | None: ...

    def set_password(self, service: str, username: str, password: str) -> None: ...

    def delete_password(self, service: str, username: str) -> None: ...


# Called with True when the encrypted file does not exist yet, so the caller can ask twice.
Passphrase = Callable[[bool], str]


@dataclass(frozen=True)
class SecretStore:
    home: Path
    backend: Backend


def backend_id(backend: Any) -> str:
    return f"{type(backend).__module__}.{type(backend).__qualname__}"


def check_name(name: str) -> str:
    if not isinstance(name, str) or NAME_PATTERN.fullmatch(name) is None:
        raise SecretsError(f"invalid secret name {name!r}: use 1 to 64 of a-z, 0-9, '.', '-', starting with a-z or 0-9")
    return name


def default_passphrase(
    env: Mapping[str, str] | None = None,
    is_tty: Callable[[], bool] = lambda: sys.stdin.isatty(),
    ask: Callable[[str], str] = getpass.getpass,
) -> Passphrase:
    values = os.environ if env is None else env

    def passphrase(is_new: bool) -> str:
        if values.get(PASSPHRASE_ENV):
            return values[PASSPHRASE_ENV]
        if not is_tty():
            raise SecretsError(f"no OS keychain is available; set {PASSPHRASE_ENV} or run in a terminal")
        first = ask("Passphrase for the notostack secrets file: ")
        if not first:
            raise SecretsError("passphrase must not be empty")
        if is_new and ask("Repeat the passphrase: ") != first:
            raise SecretsError("passphrases do not match")
        return first

    return passphrase


def open_file_backend(home: Path, passphrase: Passphrase) -> Backend:
    """keyrings.cryptfile (AES-GCM, Argon2 key) at <home>/secrets.cfg."""
    try:
        from keyrings.cryptfile.cryptfile import CryptFileKeyring
    except ImportError as exc:
        raise SecretsError(f"the encrypted-file fallback needs keyrings.cryptfile; {EXTRA_HINT}") from exc
    path = home / SECRETS_FILENAME
    is_new = not path.exists()
    make_private_dir(home)
    backend = CryptFileKeyring()
    backend.file_path = str(path)
    try:
        backend.keyring_key = passphrase(is_new)
    except ValueError:
        # The AES-GCM tag check failed. The original exception says nothing more useful.
        raise SecretsError(f"cannot unlock {path}: wrong passphrase or damaged file") from None
    return backend


def select_backend(home: Path, passphrase: Passphrase) -> Backend:
    """The highest-priority native keyring backend, else the encrypted file. Never a plaintext backend."""
    try:
        from keyring.backend import get_all_keyring
    except ImportError as exc:
        raise SecretsError(f"secrets need the keyring package; {EXTRA_HINT}") from exc
    native = [
        backend
        for backend in get_all_keyring()
        if backend_id(backend).startswith(NATIVE_PREFIX) and backend_id(backend) not in NOT_NATIVE
        and backend.priority > 0
    ]
    if native:
        return max(native, key=lambda backend: backend.priority)
    return open_file_backend(home, passphrase)


def open_store(home: Path, passphrase: Passphrase) -> SecretStore:
    return SecretStore(home=home, backend=select_backend(home, passphrase))


def _backend_call(action: str, name: str, call: Callable[[], Any]) -> Any:
    try:
        return call()
    except Exception as exc:
        # Only the exception type: a backend message could echo what it was given.
        raise SecretsError(f"could not {action} secret {name!r}: {type(exc).__name__}") from None


def set_secret(store: SecretStore, name: str, value: str) -> None:
    check_name(name)
    if not value:
        raise SecretsError("secret value must not be empty")
    _backend_call("store", name, lambda: store.backend.set_password(SERVICE, name, value))
    entry = SecretEntry(name=name, backend=backend_id(store.backend))

    def add(manifest: Manifest) -> Manifest:
        kept = tuple(item for item in manifest.secrets if item.name != name)
        return replace(manifest, secrets=(*kept, entry))

    update_manifest(store.home, add)


def get_secret(store: SecretStore, name: str) -> str | None:
    check_name(name)
    return _backend_call("read", name, lambda: store.backend.get_password(SERVICE, name))


def list_secrets(home: Path) -> tuple[SecretEntry, ...]:
    return read_manifest(home).secrets


def delete_secret(store: SecretStore, name: str) -> bool:
    """Delete a secret notostack stored. False when the manifest has no such name."""
    check_name(name)
    entry = next((item for item in list_secrets(store.home) if item.name == name), None)
    if entry is None:
        return False
    if entry.backend != backend_id(store.backend):
        raise SecretsError(f"secret {name!r} is in {entry.backend}, which is not the backend available here")
    if _backend_call("read", name, lambda: store.backend.get_password(SERVICE, name)) is not None:
        _backend_call("delete", name, lambda: store.backend.delete_password(SERVICE, name))
    updated = update_manifest(
        store.home, lambda manifest: replace(manifest, secrets=tuple(i for i in manifest.secrets if i.name != name))
    )
    secrets_file = store.home / SECRETS_FILENAME
    if entry.backend == FILE_BACKEND and not any(i.backend == FILE_BACKEND for i in updated.secrets):
        # The last file-backed secret is gone, so the file holds only cryptfile's own check value.
        secrets_file.unlink(missing_ok=True)
    return True
