"""Claude Code PreToolUse hook: deterministic routing for subagent (Agent) calls.

Claude Code runs ``python -m notostack.hook_handler --home <home>`` with the event JSON on stdin.
The hook may lower a subagent's model to the tier the router picks, never raise it, and says so
through ``additionalContext``. It fails open: any error of its own exits 0 with no output, so a
notostack bug never blocks Claude Code. It never exits 2 (Claude Code's "block" code) and never
returns a permission decision, so permission prompts are unchanged.
"""

import json
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from notostack.catalog import CLAUDE_TIERS, OTHER_SUBAGENTS, TIERS, load_models, load_rules, load_subagents
from notostack.ledger import LEDGER_FILENAME, load_ledger
from notostack.paths import notostack_home
from notostack.router import route
from notostack.runner import estimate_tokens

EVENT = "PreToolUse"
MODULE = "notostack.hook_handler"
HOME_FLAG = "--home"
DEFAULT_SUBAGENT = "general-purpose"  # what Claude Code runs when subagent_type is missing

Output = dict[str, Any]


def _quiet(_: str) -> None:
    pass


def route_subagent(tool_input: dict[str, Any], home: Path, now: float) -> Output | None:
    """Set a missing model, or lower one above the routed Claude tier. Otherwise no change."""
    asked = tool_input.get("model") or None
    if asked is not None and asked not in CLAUDE_TIERS:
        return None  # an alias outside the ladder: lowering it could be raising it
    subagent = tool_input.get("subagent_type") or DEFAULT_SUBAGENT
    table = load_subagents(home)
    task_type = table.get(subagent, table[OTHER_SUBAGENTS])
    prompt = tool_input.get("prompt")
    size = estimate_tokens(prompt if isinstance(prompt, str) else "")
    claude_models = [model for model in load_models(home) if model.tier in CLAUDE_TIERS]
    ledger = load_ledger(home / LEDGER_FILENAME, _quiet)
    decision = route(
        task_type, size, claude_models, load_rules(home, _quiet), ledger, now, min_tier=CLAUDE_TIERS[0]
    )
    if asked is not None and TIERS.index(asked) <= TIERS.index(decision.tier):
        return None
    context = (
        f"notostack routing set this subagent's model to {decision.tier} (requested: {asked or 'none'}). "
        f"Task type {task_type} from subagent type {subagent}, about {size} tokens, {decision.reason}."
    )
    return {
        "hookSpecificOutput": {
            "hookEventName": EVENT,
            "updatedInput": {**tool_input, "model": decision.tier},
            "additionalContext": context,
        }
    }


# Tool name to handler. The installed matcher is built from these keys, so routing another
# tool (RTK on Bash, item 6) is one more entry here; install then replaces the recorded group.
HANDLERS: dict[str, Callable[[dict[str, Any], Path, float], Output | None]] = {
    "Agent": route_subagent,
    "Task": route_subagent,  # the Agent tool's earlier name
}


def matcher() -> str:
    return "|".join(HANDLERS)


def respond(payload: Any, home: Path, now: float) -> Output | None:
    if not isinstance(payload, dict) or payload.get("hook_event_name") != EVENT:
        return None
    handler = HANDLERS.get(payload.get("tool_name"))
    tool_input = payload.get("tool_input")
    if handler is None or not isinstance(tool_input, dict):
        return None
    return handler(tool_input, home, now)


def run_hook(read: Callable[[], str], write: Callable[[str], Any], home: Path, now: float) -> int:
    try:
        output = respond(json.loads(read()), home, now)
        if output is not None:
            write(json.dumps(output))
    except Exception:  # noqa: BLE001 - fail open by design; output would surface in Claude Code
        pass
    return 0


def _home(args: list[str]) -> Path:
    if HOME_FLAG in args and args.index(HOME_FLAG) + 1 < len(args):
        return Path(args[args.index(HOME_FLAG) + 1])
    return notostack_home()


def main(argv: list[str] | None = None) -> int:
    try:
        home = _home(sys.argv[1:] if argv is None else argv)
    except Exception:  # noqa: BLE001 - fail open
        return 0
    return run_hook(lambda: sys.stdin.buffer.read().decode("utf-8"), sys.stdout.write, home, time.time())


if __name__ == "__main__":
    raise SystemExit(main())
