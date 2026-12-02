import argparse
import json
import sys
from pathlib import Path

from notostack.catalog import TASK_TYPES, CatalogError, load_models, load_rules
from notostack.ledger import (
    EMPTY_LEDGER,
    LEDGER_FILENAME,
    UnknownModel,
    dumps_ledger,
    load_ledger,
    record,
    warn_stderr,
)
from notostack.router import NoRoute, RouteError, route

FAILURE_EXIT_CODE = 1
USAGE_EXIT_CODE = 2
NO_ROUTE_EXIT_CODE = 3
HEADER_SEPARATOR = ":"


def _non_negative_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid integer: {text!r}") from exc
    if value < 0:
        raise argparse.ArgumentTypeError("must be >= 0")
    return value


def add_parsers(subcommands: "argparse._SubParsersAction[argparse.ArgumentParser]") -> None:
    router = subcommands.add_parser("route", help="pick a tier and model for a task (read-only)")
    router.add_argument("--task-type", required=True, choices=TASK_TYPES)
    router.add_argument("--size", required=True, type=_non_negative_int, help="task size in tokens")
    router.add_argument("--json", action="store_true", help="print machine-readable output")
    ledger = subcommands.add_parser("ledger", help="inspect or update the quota ledger")
    actions = ledger.add_subparsers(dest="ledger_command", required=True)
    show = actions.add_parser("show", help="print the ledger (read-only)")
    show.add_argument("--json", action="store_true", help="print machine-readable output")
    writer = actions.add_parser("record", help="record usage for a model (the only ledger writer)")
    writer.add_argument("--model", required=True)
    writer.add_argument("--requests", type=_non_negative_int, default=0)
    writer.add_argument("--tokens", type=_non_negative_int, default=0)
    writer.add_argument("--header", action="append", default=[], metavar="'Name: value'")


def _route(args: argparse.Namespace, home: Path, now: float) -> int:
    catalog = load_models(home)
    rules = load_rules(home, warn_stderr)
    ledger = load_ledger(home / LEDGER_FILENAME)
    try:
        decision = route(args.task_type, args.size, catalog, rules, ledger, now)
    except NoRoute as exc:
        skipped = [list(pair) for pair in exc.skipped]
        if args.json:
            print(json.dumps({"error": "no_route", "reason": exc.reason, "skipped": skipped}))
        print(f"no route: {exc.reason}", file=sys.stderr)
        return NO_ROUTE_EXIT_CODE
    if args.json:
        payload = {
            "tier": decision.tier,
            "model": decision.model_id,
            "reason": decision.reason,
            "skipped": [list(pair) for pair in decision.skipped],
        }
        print(json.dumps(payload))
    else:
        print(f"tier: {decision.tier}\nmodel: {decision.model_id}\nreason: {decision.reason}")
    return 0


def _show(args: argparse.Namespace, home: Path) -> int:
    ledger = load_ledger(home / LEDGER_FILENAME)
    text = dumps_ledger(ledger)
    if args.json:
        print(text, end="")
        return 0
    if ledger is EMPTY_LEDGER or not ledger.models:
        print("ledger is empty")
        return 0
    for model_id, usage in ledger.models.items():
        print(
            f"{model_id}: requests={usage.requests} tokens={usage.tokens} "
            f"window_start={usage.window_start} blocked_until={usage.blocked_until}"
        )
    return 0


def _parse_header_args(raw: list[str]) -> dict[str, str]:
    headers: dict[str, str] = {}
    for item in raw:
        name, separator, value = item.partition(HEADER_SEPARATOR)
        if not separator or not name.strip():
            warn_stderr(f"ignoring malformed header {item!r}; expected 'Name: value'")
            continue
        headers[name.strip()] = value.strip()
    return headers


def _record(args: argparse.Namespace, home: Path, now: float) -> int:
    catalog = load_models(home)
    try:
        record(
            home / LEDGER_FILENAME,
            catalog,
            args.model,
            args.requests,
            args.tokens,
            now,
            headers=_parse_header_args(args.header),
        )
    except UnknownModel as exc:
        print(f"error: {exc}", file=sys.stderr)
        return USAGE_EXIT_CODE
    print(f"recorded {args.requests} requests and {args.tokens} tokens for {args.model}")
    return 0


def run(args: argparse.Namespace, home: Path, now: float) -> int:
    try:
        if args.command == "route":
            return _route(args, home, now)
        if args.ledger_command == "show":
            return _show(args, home)
        return _record(args, home, now)
    except (CatalogError, RouteError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return FAILURE_EXIT_CODE
