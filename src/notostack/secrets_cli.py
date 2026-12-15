import argparse
import json
import sys
from collections.abc import Callable
from pathlib import Path

from notostack.manifest import ManifestError
from notostack.secretstore import (
    NAME_PATTERN,
    SecretsError,
    SecretStore,
    delete_secret,
    list_secrets,
    set_secret,
)

FAILURE_EXIT_CODE = 1
USAGE_EXIT_CODE = 2


def _name(text: str) -> str:
    if NAME_PATTERN.fullmatch(text) is None:
        raise argparse.ArgumentTypeError("use 1 to 64 of a-z, 0-9, '.', '-', starting with a-z or 0-9")
    return text


def add_parsers(subcommands: "argparse._SubParsersAction[argparse.ArgumentParser]") -> None:
    parser = subcommands.add_parser("secret", help="store API keys in the OS keychain (needs notostack[secrets])")
    actions = parser.add_subparsers(dest="secret_command", required=True)
    setter = actions.add_parser("set", help="store a secret; the value is read without echo, or from stdin")
    setter.add_argument("name", type=_name)
    deleter = actions.add_parser("delete", help="delete a secret notostack stored")
    deleter.add_argument("name", type=_name)
    lister = actions.add_parser("list", help="list stored secret names and backends (never values)")
    lister.add_argument("--json", action="store_true", help="print machine-readable output")


def _read_value(name: str, is_tty: Callable[[], bool], read_secret: Callable[[str], str]) -> str:
    if is_tty():
        return read_secret(f"Value for {name} (input hidden): ")
    return sys.stdin.read().rstrip("\r\n")


def run(
    args: argparse.Namespace,
    home: Path,
    open_store: Callable[[Path], SecretStore],
    is_tty: Callable[[], bool],
    read_secret: Callable[[str], str],
) -> int:
    try:
        if args.secret_command == "list":
            entries = list_secrets(home)
            if args.json:
                print(json.dumps([{"name": e.name, "backend": e.backend} for e in entries]))
            for entry in [] if args.json else entries:
                print(f"{entry.name}\t{entry.backend}")
            return 0
        if args.secret_command == "set":
            value = _read_value(args.name, is_tty, read_secret)
            if not value:
                print("error: secret value is empty", file=sys.stderr)
                return USAGE_EXIT_CODE
            store = open_store(home)
            set_secret(store, args.name, value)
            print(f"stored {args.name}")
            return 0
        if not delete_secret(open_store(home), args.name):
            print(f"error: no secret named {args.name!r} in the manifest", file=sys.stderr)
            return FAILURE_EXIT_CODE
        print(f"deleted {args.name}")
        return 0
    except (SecretsError, ManifestError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return FAILURE_EXIT_CODE
