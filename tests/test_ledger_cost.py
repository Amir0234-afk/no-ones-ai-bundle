import json
import tempfile
import unittest
from pathlib import Path

from helpers_routing import limits, model
from notostack.ledger import EMPTY_LEDGER, LedgerFormatError, apply_record, dumps_ledger, load_ledger, loads_ledger, record

CATALOG = (model("haiku", "haiku", limits=limits(requests=100, window=60)),)


class CostAndActualModelTests(unittest.TestCase):
    def test_cost_accumulates_and_last_model_is_the_latest(self):
        ledger = apply_record(EMPTY_LEDGER, "haiku", 1, 10, 100.0, cost_usd=0.25, actual_model="claude-haiku-5-5",
                              window_seconds=60)
        ledger = apply_record(ledger, "haiku", 1, 5, 130.0, cost_usd=0.5, actual_model="claude-sonnet-5-5",
                              window_seconds=60)
        usage = ledger.models["haiku"]
        self.assertEqual((usage.cost_usd, usage.last_model, usage.requests), (0.75, "claude-sonnet-5-5", 2))

    def test_cost_resets_with_the_window(self):
        ledger = apply_record(EMPTY_LEDGER, "haiku", 1, 1, 100.0, cost_usd=1.0, window_seconds=60)
        ledger = apply_record(ledger, "haiku", 1, 1, 200.0, cost_usd=0.5, window_seconds=60)
        self.assertEqual(ledger.models["haiku"].cost_usd, 0.5)

    def test_a_call_without_model_keeps_the_previous_last_model(self):
        ledger = apply_record(EMPTY_LEDGER, "haiku", 1, 1, 100.0, actual_model="a")
        ledger = apply_record(ledger, "haiku", 1, 1, 101.0)
        self.assertEqual(ledger.models["haiku"].last_model, "a")

    def test_bad_values_are_rejected(self):
        for cost in (-0.1, float("nan"), float("inf"), True, "1"):
            with self.subTest(cost=cost), self.assertRaises(ValueError):
                apply_record(EMPTY_LEDGER, "haiku", 1, 1, 100.0, cost_usd=cost)
        with self.assertRaises(ValueError):
            apply_record(EMPTY_LEDGER, "haiku", 1, 1, 100.0, actual_model="")

    def test_round_trip(self):
        ledger = apply_record(EMPTY_LEDGER, "haiku", 1, 7, 100.0, cost_usd=0.0284, actual_model="claude-haiku-5-5")
        self.assertEqual(loads_ledger(dumps_ledger(ledger)), ledger)

    def test_a_ledger_from_before_v0_7_loads_with_defaults(self):
        old = json.dumps({"schema_version": 1, "models": {"haiku": {"requests": 2, "tokens": 9, "window_start": 1.0}}})
        usage = loads_ledger(old).models["haiku"]
        self.assertEqual((usage.requests, usage.cost_usd, usage.last_model), (2, 0.0, None))

    def test_bad_stored_values_are_a_format_error(self):
        for entry in ({"cost_usd": "1"}, {"cost_usd": -1}, {"cost_usd": None}, {"last_model": 3}, {"last_model": ""}):
            with self.subTest(entry=entry), self.assertRaises(LedgerFormatError):
                loads_ledger(json.dumps({"schema_version": 2, "models": {"haiku": entry}}))

    def test_record_writes_cost_and_model_through_the_one_write_path(self):
        with tempfile.TemporaryDirectory() as home:
            path = Path(home) / "ledger.json"
            record(path, CATALOG, "haiku", 1, 731, 100.0, cost_usd=0.0284, actual_model="claude-haiku-5-5")
            usage = load_ledger(path).models["haiku"]
        self.assertEqual((usage.tokens, usage.cost_usd, usage.last_model), (731, 0.0284, "claude-haiku-5-5"))


if __name__ == "__main__":
    unittest.main()
