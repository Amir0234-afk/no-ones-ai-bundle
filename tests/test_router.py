import json
import random
import unittest
from importlib.resources import files

from helpers_routing import limits, model
from notostack.catalog import TASK_TYPES, TIERS, CatalogError, parse_rules
from notostack.ledger import EMPTY_LEDGER, apply_record, remaining
from notostack.router import NoRoute, RouteError, next_tier, route, served_tier

DEFAULT_RULES = parse_rules(
    files("notostack").joinpath("data", "rules.json").read_text(encoding="utf-8"), lambda _: None
)

FULL = (
    model("loc", "local"),
    model("free1", "free"),
    model("haiku", "haiku"),
    model("sonnet", "sonnet"),
    model("opus", "opus"),
)
DEFAULT_TABLE = {
    "trivial": [(None, "local")],
    "explain": [(8000, "local"), (None, "free")],
    "edit": [(4000, "local"), (32000, "free"), (None, "haiku")],
    "debug": [(8000, "free"), (64000, "haiku"), (None, "sonnet")],
    "review": [(32000, "free"), (None, "haiku")],
    "refactor": [(16000, "haiku"), (None, "sonnet")],
    "design": [(64000, "sonnet"), (None, "opus")],
}


def pick(task, size, catalog=FULL, ledger=EMPTY_LEDGER, now=0.0):
    return route(task, size, catalog, DEFAULT_RULES, ledger, now)


class RuleBoundaryTests(unittest.TestCase):
    def test_default_table_at_and_just_over_every_bound(self):
        for task, bands in DEFAULT_TABLE.items():
            for bound, tier in bands:
                if bound is None:
                    sizes = [bands[-2][0] + 1, 10**9] if len(bands) > 1 else [0, 10**9]
                else:
                    sizes = [bound]
                for size in sizes:
                    with self.subTest(task=task, size=size):
                        self.assertEqual(pick(task, size).tier, tier)

    def test_size_zero(self):
        self.assertEqual(pick("trivial", 0).tier, "local")
        self.assertEqual(pick("edit", 0).tier, "local")

    def test_first_match_wins(self):
        rules = parse_rules(
            json.dumps([
                {"id": "a", "task_type": "edit", "min_tier": "opus"},
                {"id": "b", "task_type": "edit", "min_tier": "local"},
            ]),
            lambda _: None,
        )
        self.assertEqual(route("edit", 1, FULL, rules, EMPTY_LEDGER, 0.0).tier, "opus")

    def test_no_matching_rule_is_catalog_error(self):
        rules = parse_rules(
            json.dumps([{"id": "a", "task_type": "edit", "max_size_tokens": 10, "min_tier": "local"}]),
            lambda _: None,
        )
        with self.assertRaises(CatalogError):
            route("edit", 11, FULL, rules, EMPTY_LEDGER, 0.0)
        with self.assertRaises(CatalogError):
            route("debug", 1, FULL, rules, EMPTY_LEDGER, 0.0)

    def test_unknown_type_and_bad_size(self):
        for task, size in (("poetry", 1), ("edit", -1), ("edit", True), ("edit", 1.5), ("edit", "5")):
            with self.subTest(task=task, size=size):
                with self.assertRaises(RouteError):
                    pick(task, size)


class TierWalkTests(unittest.TestCase):
    def test_empty_tiers_are_skipped_with_reason(self):
        catalog = (model("haiku", "haiku"), model("sonnet", "sonnet"))
        decision = pick("trivial", 10, catalog)
        self.assertEqual((decision.tier, decision.model_id), ("haiku", "haiku"))
        self.assertEqual(decision.skipped, (("local", "no models"), ("free", "no models")))
        self.assertEqual(decision.reason, "rule trivial; skipped local (no models), free (no models)")

    def test_min_tier_raises_the_floor_only(self):
        self.assertEqual(route("trivial", 10, FULL, DEFAULT_RULES, EMPTY_LEDGER, 0.0, "haiku").tier, "haiku")
        self.assertEqual(route("design", 10, FULL, DEFAULT_RULES, EMPTY_LEDGER, 0.0, "local").tier, "sonnet")
        with self.assertRaises(RouteError):
            route("trivial", 10, FULL, DEFAULT_RULES, EMPTY_LEDGER, 0.0, "gold")

    def test_no_skips_gives_short_reason(self):
        self.assertEqual(pick("trivial", 10).reason, "rule trivial")

    def test_exhausted_budget_escalates(self):
        catalog = (model("loc", "local", limits=limits(requests=1)), model("free1", "free"), model("haiku", "haiku"))
        ledger = apply_record(EMPTY_LEDGER, "loc", 1, 0, 100.0, window_seconds=60)
        decision = pick("trivial", 10, catalog, ledger, 110.0)
        self.assertEqual((decision.tier, decision.skipped), ("free", (("local", "no budget"),)))

    def test_budget_returns_after_window(self):
        catalog = (model("loc", "local", limits=limits(requests=1)), model("free1", "free"))
        ledger = apply_record(EMPTY_LEDGER, "loc", 1, 0, 100.0, window_seconds=60)
        self.assertEqual(pick("trivial", 10, catalog, ledger, 160.0).tier, "local")

    def test_context_fit_skips_tier(self):
        catalog = (model("loc", "local", context_tokens=4000), model("free1", "free", context_tokens=100000))
        decision = pick("trivial", 4001, catalog)
        self.assertEqual((decision.tier, decision.skipped), ("free", (("local", "none fit size"),)))
        self.assertEqual(pick("trivial", 4000, catalog).tier, "local")

    def test_never_below_min_tier(self):
        self.assertEqual(pick("design", 1).tier, "sonnet")

    def test_no_route_carries_skipped(self):
        catalog = (model("loc", "local"),)
        with self.assertRaises(NoRoute) as caught:
            pick("design", 1, catalog)
        self.assertEqual(
            caught.exception.skipped, (("sonnet", "no models"), ("opus", "no models"))
        )
        self.assertIn("rule design-small", caught.exception.reason)

    def test_next_tier(self):
        self.assertEqual([next_tier(t) for t in TIERS], ["free", "haiku", "sonnet", "opus", None])
        with self.assertRaises(ValueError):
            next_tier("gold")


class WithinTierTests(unittest.TestCase):
    def test_prefers_larger_remaining_fraction(self):
        catalog = (
            model("a", "free", limits=limits(requests=10)),
            model("b", "free", limits=limits(requests=10)),
        )
        ledger = apply_record(EMPTY_LEDGER, "a", 8, 0, 100.0, window_seconds=60)
        self.assertEqual(pick("explain", 99999, catalog, ledger, 101.0).model_id, "b")

    def test_fraction_not_absolute_count(self):
        catalog = (
            model("big", "free", limits=limits(requests=1000)),
            model("small", "free", limits=limits(requests=10)),
        )
        ledger = apply_record(EMPTY_LEDGER, "big", 600, 0, 100.0, window_seconds=60)
        self.assertEqual(pick("explain", 99999, catalog, ledger, 101.0).model_id, "small")

    def test_ties_go_to_catalog_order(self):
        catalog = (model("a", "free", limits=limits(requests=10)), model("b", "free", limits=limits(requests=10)))
        self.assertEqual(pick("explain", 99999, catalog).model_id, "a")
        self.assertEqual(pick("explain", 99999, tuple(reversed(catalog))).model_id, "b")

    def test_unlimited_beats_limited(self):
        catalog = (model("limited", "free", limits=limits(requests=10)), model("open", "free"))
        self.assertEqual(pick("explain", 99999, catalog).model_id, "open")

    def test_header_only_ranks_below_fractions_above_nothing_computable(self):
        headers = {"x-ratelimit-remaining-tokens": "5000", "x-ratelimit-reset-tokens": "1m"}
        catalog = (
            model("raw", "free"),
            model("frac", "free", limits=limits(requests=10)),
        )
        ledger = apply_record(EMPTY_LEDGER, "raw", 0, 0, 100.0, headers, None)
        ledger = apply_record(ledger, "frac", 9, 0, 100.0, window_seconds=60)
        self.assertEqual(pick("explain", 99999, catalog, ledger, 101.0).model_id, "frac")
        only_raw = (model("raw", "free"), model("raw2", "free"))
        ledger = apply_record(EMPTY_LEDGER, "raw", 0, 0, 100.0, headers, None)
        ledger = apply_record(ledger, "raw2", 0, 0, 100.0, {**headers, "x-ratelimit-remaining-tokens": "9000"})
        self.assertEqual(pick("explain", 99999, only_raw, ledger, 101.0).model_id, "raw2")

    def test_ignores_exhausted_model_in_same_tier(self):
        catalog = (model("a", "free", limits=limits(requests=1)), model("b", "free", limits=limits(requests=1)))
        ledger = apply_record(EMPTY_LEDGER, "a", 1, 0, 100.0, window_seconds=60)
        self.assertEqual(pick("explain", 99999, catalog, ledger, 101.0).model_id, "b")


class PropertyTests(unittest.TestCase):
    def _random_case(self, rng):
        catalog = []
        for index in range(rng.randint(1, 8)):
            tier = rng.choice(TIERS)
            lim = limits(requests=rng.choice([None, 1, 5, 50]), tokens=rng.choice([None, 100, 5000])) if rng.random() < 0.6 else None
            context = rng.choice([None, 1000, 20000, 200000])
            catalog.append(model(f"m{index}", tier, context, lim))
        ledger = EMPTY_LEDGER
        for item in catalog:
            if rng.random() < 0.7:
                headers = {"x-ratelimit-remaining-requests": str(rng.randint(0, 5))} if rng.random() < 0.3 else None
                ledger = apply_record(
                    ledger, item.id, rng.randint(0, 60), rng.randint(0, 6000), 100.0, headers,
                    item.limits.window_seconds if item.limits else None,
                )
        return tuple(catalog), ledger, rng.choice(TASK_TYPES), rng.choice([0, 1, 4000, 4001, 16000, 70000, 10**6])

    def test_invariants(self):
        rng = random.Random(1234)
        for _ in range(500):
            catalog, ledger, task, size = self._random_case(rng)
            now = 100.0 + rng.choice([0.0, 5.0, 61.0, 1000.0])
            try:
                decision = pick(task, size, catalog, ledger, now)
            except NoRoute as exc:
                self.assertEqual(pick_again_raises(task, size, catalog, ledger, now).skipped, exc.skipped)
                continue
            rule_min = next(
                r.min_tier for r in DEFAULT_RULES
                if r.task_type == task and (r.max_size_tokens is None or size <= r.max_size_tokens)
            )
            self.assertGreaterEqual(TIERS.index(decision.tier), TIERS.index(rule_min))
            chosen = next(m for m in catalog if m.id == decision.model_id)
            self.assertEqual(chosen.tier, decision.tier)
            self.assertTrue(remaining(ledger, chosen, now).usable)
            if chosen.context_tokens is not None:
                self.assertLessEqual(size, chosen.context_tokens)
            self.assertEqual(decision, pick(task, size, catalog, ledger, now))

    def test_no_route_means_nothing_usable_at_or_above_min_tier(self):
        rng = random.Random(99)
        for _ in range(300):
            catalog, ledger, task, size = self._random_case(rng)
            try:
                pick(task, size, catalog, ledger, 100.0)
            except NoRoute:
                rule_min = next(
                    r.min_tier for r in DEFAULT_RULES
                    if r.task_type == task and (r.max_size_tokens is None or size <= r.max_size_tokens)
                )
                for m in catalog:
                    if TIERS.index(m.tier) >= TIERS.index(rule_min):
                        fits = m.context_tokens is None or size <= m.context_tokens
                        self.assertFalse(fits and remaining(ledger, m, 100.0).usable)


class ServedTierTests(unittest.TestCase):
    def test_first_tier_at_or_above_the_minimum_that_has_a_model(self):
        catalog = (model("loc", "local"), model("haiku", "haiku"))
        self.assertEqual(served_tier("local", catalog), "local")
        self.assertEqual(served_tier("free", catalog), "haiku")
        self.assertEqual(served_tier("haiku", catalog), "haiku")

    def test_none_when_no_tier_at_or_above_the_minimum_has_a_model(self):
        self.assertIsNone(served_tier("sonnet", (model("loc", "local"),)))


def pick_again_raises(task, size, catalog, ledger, now):
    try:
        pick(task, size, catalog, ledger, now)
    except NoRoute as exc:
        return exc
    raise AssertionError("expected NoRoute")


if __name__ == "__main__":
    unittest.main()
