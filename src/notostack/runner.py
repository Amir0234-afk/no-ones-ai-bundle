"""Run one task: route it, call the model through its provider adapter, record usage in the ledger.

On a failed call the tier floor moves up one step (``next_tier``) and the task is routed again,
for at most ``max_attempts`` calls.
"""

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from notostack.adapters import Adapter, AdapterError, Completion
from notostack.catalog import Model, load_models, load_rules
from notostack.free_tier import FREE_TIER_FILENAME, current_project, is_allowed
from notostack.ledger import LEDGER_FILENAME, LedgerTooNew, Warn, load_ledger, record, warn_stderr
from notostack.router import FREE_TIER, SKIP_NOT_ALLOWED, NoRoute, next_tier, route

DEFAULT_MAX_ATTEMPTS = 3
# ponytail: 4 characters per token is a rough estimate; callers that know the size pass it.
CHARS_PER_TOKEN = 4


class TaskFailed(Exception):
    def __init__(self, reason: str, attempts: tuple["Attempt", ...]) -> None:
        super().__init__(reason)
        self.reason = reason
        self.attempts = attempts


@dataclass(frozen=True)
class Attempt:
    tier: str
    model_id: str
    error: str | None


@dataclass(frozen=True)
class RunResult:
    text: str
    tier: str
    model_id: str
    actual_model: str
    tokens: int
    cost_usd: float
    attempts: tuple[Attempt, ...]


def estimate_tokens(prompt: str) -> int:
    return math.ceil(len(prompt) / CHARS_PER_TOKEN)


def _record_usage(
    path: Path,
    catalog: Sequence[Model],
    model_id: str,
    completion: Completion | None,
    headers: Mapping[str, Any] | None,
    clock: Callable[[], float],
    warn: Warn,
) -> None:
    """Count one answered call. The call is already paid for, so a ledger that cannot be written only warns."""
    tokens = completion.tokens if completion else 0
    try:
        record(
            path, catalog, model_id, 1, tokens, clock, headers, warn,
            cost_usd=completion.cost_usd if completion else 0.0, actual_model=completion.model if completion else None,
        )
    except (OSError, LedgerTooNew) as exc:
        warn(f"{model_id}: usage was not recorded: 1 request, {tokens} tokens ({exc})")


def run_task(
    prompt: str,
    task_type: str,
    *,
    home: Path,
    adapters: Mapping[str, Adapter],
    clock: Callable[[], float],
    size_tokens: int | None = None,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    warn: Warn = warn_stderr,
    project: Path | None = None,
) -> RunResult:
    """Route and run one task. Raises NoRoute (nothing routable at first), TaskFailed, CatalogError.

    ``project`` decides whether free models may be used; by default it is the working directory."""
    if max_attempts < 1:
        raise ValueError("max_attempts must be at least 1")
    size = estimate_tokens(prompt) if size_tokens is None else size_tokens
    catalog = load_models(home)
    rules = load_rules(home, warn)
    by_id = {model.id: model for model in catalog}
    ledger_path = home / LEDGER_FILENAME
    has_free = any(model.tier == FREE_TIER for model in catalog)
    free_allowed = has_free and is_allowed(home, project or current_project(), warn)
    told = False
    attempts: list[Attempt] = []
    floor: str | None = None
    while len(attempts) < max_attempts:
        try:
            decision = route(
                task_type, size, catalog, rules, load_ledger(ledger_path, warn), clock(), floor, free_allowed
            )
        except NoRoute as exc:
            if not attempts:
                raise
            raise TaskFailed(f"no higher tier to escalate to: {exc.reason}", tuple(attempts)) from exc
        if not told and (FREE_TIER, SKIP_NOT_ALLOWED) in decision.skipped:
            warn(f"free tier not used: this project is not in {home / FREE_TIER_FILENAME}")
            told = True
        model = by_id[decision.model_id]
        adapter = adapters.get(model.provider)
        try:
            if adapter is None:
                raise AdapterError(f"no adapter for provider {model.provider!r}")
            completion = adapter(model.id, prompt)
        except AdapterError as exc:
            answered = exc.completion
            if exc.headers is not None or answered is not None:
                # The provider answered, so the request counts and its rate-limit headers apply. Usage that
                # came back with the failure (tokens, cost, the model that ran) is counted too.
                _record_usage(ledger_path, catalog, model.id, answered, exc.headers, clock, warn)
            attempts.append(Attempt(decision.tier, model.id, str(exc)))
            warn(f"{model.id} ({decision.tier}) failed: {exc}")
            floor = next_tier(decision.tier)
            if floor is None:
                break
            continue
        _record_usage(ledger_path, catalog, model.id, completion, completion.headers, clock, warn)
        attempts.append(Attempt(decision.tier, model.id, None))
        return RunResult(
            completion.text, decision.tier, model.id, completion.model, completion.tokens, completion.cost_usd,
            tuple(attempts),
        )
    raise TaskFailed(f"all {len(attempts)} attempts failed", tuple(attempts))
