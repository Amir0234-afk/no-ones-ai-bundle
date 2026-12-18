import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers_routing import limits, model
from notostack.ledger import (
    EMPTY_LEDGER,
    UnknownModel,
    apply_record,
    dumps_ledger,
    load_ledger,
    loads_ledger,
    record,
    remaining,
)

CATALOG = (model("m", "free", limits=limits(requests=100, window=60)),)

HEADERS = {
    "x-ratelimit-remaining-requests": "7",
    "x-ratelimit-remaining-tokens": "700",
    "x-ratelimit-reset-requests": "30s",
    "x-ratelimit-reset-tokens": "1m",
}


class RecordTests(unittest.TestCase):
    def test_counters_accumulate_within_window(self):
        ledger = apply_record(EMPTY_LEDGER, "m", 1, 10, 100.0, window_seconds=60)
        ledger = apply_record(ledger, "m", 2, 5, 130.0, window_seconds=60)
        usage = ledger.models["m"]
        self.assertEqual((usage.requests, usage.tokens, usage.window_start), (3, 15, 100.0))

    def test_window_resets_when_elapsed_including_boundary(self):
        ledger = apply_record(EMPTY_LEDGER, "m", 3, 30, 100.0, window_seconds=60)
        ledger = apply_record(ledger, "m", 1, 1, 160.0, window_seconds=60)
        usage = ledger.models["m"]
        self.assertEqual((usage.requests, usage.tokens, usage.window_start), (1, 1, 160.0))

    def test_clock_going_backwards_resets_window(self):
        ledger = apply_record(EMPTY_LEDGER, "m", 3, 30, 100.0, window_seconds=60)
        ledger = apply_record(ledger, "m", 1, 1, 50.0, window_seconds=60)
        usage = ledger.models["m"]
        self.assertEqual((usage.requests, usage.window_start), (1, 50.0))

    def test_no_window_never_resets(self):
        ledger = apply_record(EMPTY_LEDGER, "m", 1, 1, 100.0)
        ledger = apply_record(ledger, "m", 1, 1, 10_000_000.0)
        self.assertEqual(ledger.models["m"].requests, 2)

    def test_does_not_mutate_input(self):
        original = apply_record(EMPTY_LEDGER, "m", 1, 1, 1.0)
        apply_record(original, "m", 5, 5, 2.0)
        self.assertEqual(original.models["m"].requests, 1)
        self.assertEqual(EMPTY_LEDGER.models, {})

    def test_rejects_negative_counts(self):
        for requests, tokens in ((-1, 0), (0, -1), (True, 0), (1.5, 0)):
            with self.subTest(requests=requests, tokens=tokens):
                with self.assertRaises(ValueError):
                    apply_record(EMPTY_LEDGER, "m", requests, tokens, 1.0)

    def test_headers_are_stored_with_absolute_reset(self):
        usage = apply_record(EMPTY_LEDGER, "m", 1, 1, 100.0, HEADERS).models["m"]
        self.assertEqual(
            (usage.remaining_requests, usage.remaining_tokens, usage.reset_requests_at, usage.reset_tokens_at, usage.observed_at),
            (7, 700, 130.0, 160.0, 100.0),
        )

    def test_malformed_headers_change_nothing(self):
        usage = apply_record(EMPTY_LEDGER, "m", 1, 1, 100.0, {"x-ratelimit-remaining-requests": "oops"}).models["m"]
        self.assertIsNone(usage.remaining_requests)
        self.assertIsNone(usage.observed_at)

    def test_retry_after_sets_blocked_until(self):
        usage = apply_record(EMPTY_LEDGER, "m", 1, 1, 100.0, {"retry-after": "20"}).models["m"]
        self.assertEqual(usage.blocked_until, 120.0)


class RemainingTests(unittest.TestCase):
    def test_unlimited_without_limits_or_headers(self):
        result = remaining(EMPTY_LEDGER, model("m", "free"), 0.0)
        self.assertEqual((result.requests, result.tokens, result.usable), (None, None, True))

    def test_estimates_from_catalog_limits(self):
        m = model("m", "free", limits=limits(requests=10, tokens=100))
        ledger = apply_record(EMPTY_LEDGER, "m", 4, 30, 100.0, window_seconds=60)
        result = remaining(ledger, m, 110.0)
        self.assertEqual((result.requests, result.tokens), (6, 70))

    def test_exhausted_and_never_negative(self):
        m = model("m", "free", limits=limits(requests=2))
        ledger = apply_record(EMPTY_LEDGER, "m", 5, 0, 100.0, window_seconds=60)
        result = remaining(ledger, m, 101.0)
        self.assertEqual(result.requests, 0)
        self.assertFalse(result.usable)

    def test_estimate_recovers_after_window_elapses(self):
        m = model("m", "free", limits=limits(requests=2))
        ledger = apply_record(EMPTY_LEDGER, "m", 2, 0, 100.0, window_seconds=60)
        self.assertEqual(remaining(ledger, m, 159.0).requests, 0)
        self.assertEqual(remaining(ledger, m, 160.0).requests, 2)

    def test_headers_win_until_reset_then_estimate(self):
        m = model("m", "free", limits=limits(requests=100, tokens=1000, window=600))
        ledger = apply_record(EMPTY_LEDGER, "m", 1, 1, 100.0, HEADERS, window_seconds=600)
        during = remaining(ledger, m, 110.0)
        self.assertEqual((during.requests, during.tokens), (7, 700))
        after_requests = remaining(ledger, m, 131.0)
        self.assertEqual((after_requests.requests, after_requests.tokens), (99, 700))
        after_both = remaining(ledger, m, 161.0)
        self.assertEqual((after_both.requests, after_both.tokens), (99, 999))

    def test_header_without_reset_expires_after_sixty_seconds(self):
        m = model("m", "free")
        ledger = apply_record(EMPTY_LEDGER, "m", 0, 0, 100.0, {"x-ratelimit-remaining-requests": "0"})
        self.assertEqual(remaining(ledger, m, 159.9).requests, 0)
        self.assertIsNone(remaining(ledger, m, 160.0).requests)

    def test_retry_after_blocks_then_releases(self):
        m = model("m", "free")
        ledger = apply_record(EMPTY_LEDGER, "m", 0, 0, 100.0, {"retry-after": "20"})
        self.assertFalse(remaining(ledger, m, 119.9).usable)
        self.assertTrue(remaining(ledger, m, 120.0).usable)


class PersistenceTests(unittest.TestCase):
    def test_round_trip(self):
        ledger = apply_record(EMPTY_LEDGER, "m", 2, 9, 100.0, HEADERS, 60)
        self.assertEqual(loads_ledger(dumps_ledger(ledger)), ledger)

    def test_record_writes_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "ledger.json")
            record(path, CATALOG, "m", 1, 2, 5.0)
            record(path, CATALOG, "m", 1, 2, 6.0)
            self.assertEqual(load_ledger(path).models["m"].requests, 2)
            self.assertEqual(sorted(p.name for p in Path(directory).iterdir()), ["ledger.json", "ledger.json.lock"])

    def test_record_survives_a_denied_read_before_the_lock(self):
        # Windows refuses to open a file another process is replacing; the read under the lock decides.
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "ledger.json")
            record(path, CATALOG, "m", 1, 2, 5.0)
            real_read = Path.read_text
            calls = []

            def denied_once(self, *args, **kwargs):
                calls.append(self)
                if len(calls) == 1:
                    raise PermissionError(13, "Permission denied", str(self))
                return real_read(self, *args, **kwargs)

            with mock.patch.object(Path, "read_text", denied_once):
                record(path, CATALOG, "m", 1, 2, 6.0)
            self.assertEqual(load_ledger(path).models["m"].requests, 2)

    def test_record_uses_catalog_window(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "ledger.json")
            record(path, CATALOG, "m", 5, 0, 100.0)
            record(path, CATALOG, "m", 1, 0, 160.0)
            self.assertEqual(load_ledger(path).models["m"].requests, 1)

    def test_unknown_model_raises_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "ledger.json")
            with self.assertRaises(UnknownModel) as caught:
                record(path, CATALOG, "ghost", 1, 1, 1.0)
            self.assertEqual(str(caught.exception), "unknown model 'ghost'")
            self.assertEqual(os_listing(directory), [])
            record(path, CATALOG, "m", 1, 1, 1.0)
            before = path.read_bytes()
            with self.assertRaises(UnknownModel):
                record(path, CATALOG, "ghost", 1, 1, 2.0)
            self.assertEqual(path.read_bytes(), before)

    def test_missing_ledger_is_empty(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(load_ledger(Path(directory, "nope.json")), EMPTY_LEDGER)


CORRUPT_SAMPLES = (
    "{not json",
    "",
    "[]",
    json.dumps({"schema_version": 0, "models": {}}),
    json.dumps({"schema_version": 1, "models": []}),
    json.dumps({"schema_version": 1, "models": {"m": {"requests": -1}}}),
    json.dumps({"schema_version": 1, "models": {"m": {"requests": "x"}}}),
    json.dumps({"schema_version": 1, "models": {"m": {"surprise": 1}}}),
    json.dumps({"schema_version": 1, "models": {"m": {"window_start": True}}}),
    json.dumps({"schema_version": 1, "models": {"m": {"window_start": "soon"}}}),
)


class CorruptLedgerTests(unittest.TestCase):
    def test_readers_warn_and_do_not_touch_disk(self):
        for text in CORRUPT_SAMPLES:
            with self.subTest(text=text), tempfile.TemporaryDirectory() as directory:
                path = Path(directory, "ledger.json")
                path.write_text(text, encoding="utf-8")
                warnings = []
                self.assertEqual(load_ledger(path, warnings.append), EMPTY_LEDGER)
                self.assertEqual(len(warnings), 1)
                self.assertEqual(path.read_text(encoding="utf-8"), text)
                self.assertEqual(os_listing(directory), ["ledger.json"])

    def test_record_quarantines_and_starts_fresh(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "ledger.json")
            path.write_text("{garbage", encoding="utf-8")
            warnings = []
            record(path, CATALOG, "m", 1, 1, 1_700_000_000.0, warn=warnings.append)
            copies = [p for p in Path(directory).iterdir() if ".bad-" in p.name]
            self.assertEqual(len(copies), 1)
            self.assertTrue(copies[0].name.startswith("ledger.json.bad-20231114T"))
            self.assertEqual(copies[0].read_text(encoding="utf-8"), "{garbage")
            self.assertEqual(len(warnings), 1)
            self.assertEqual(load_ledger(path).models["m"].requests, 1)

    def test_repeated_corruption_in_same_second_keeps_every_copy(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "ledger.json")
            for _ in range(2):
                path.write_text("{garbage", encoding="utf-8")
                record(path, CATALOG, "m", 1, 1, 1_700_000_000.0, warn=lambda _: None)
            self.assertEqual(len([p for p in Path(directory).iterdir() if ".bad-" in p.name]), 2)

    def test_invalid_utf8_is_corrupt(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "ledger.json")
            path.write_bytes(b"\xff\xfe\x00bad")
            self.assertEqual(load_ledger(path, lambda _: None), EMPTY_LEDGER)


def os_listing(directory):
    return sorted(p.name for p in Path(directory).iterdir())


if __name__ == "__main__":
    unittest.main()
