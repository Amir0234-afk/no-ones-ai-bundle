import json
import os
import tempfile
import unittest
from pathlib import Path

from helpers_routing import limits, model
from notostack.ledger import (
    EMPTY_LEDGER, LedgerFormatError, LedgerTooNew, SCHEMA_VERSION, dumps_ledger, load_ledger, loads_ledger, record,
)
from test_routing_cli import MODELS, run, snapshot, write

CATALOG = (model("m", "free", limits=limits(requests=100, window=60)),)
V1_TEXT = json.dumps({"schema_version": 1, "models": {"m": {"requests": 2, "tokens": 9, "window_start": 50.0}}})


class SchemaVersionTests(unittest.TestCase):
    def test_the_written_version_is_2(self):
        self.assertEqual(SCHEMA_VERSION, 2)
        self.assertEqual(json.loads(dumps_ledger(EMPTY_LEDGER))["schema_version"], 2)

    def test_v1_loads_with_defaults_and_the_next_write_is_v2(self):
        usage = loads_ledger(V1_TEXT).models["m"]
        self.assertEqual((usage.requests, usage.tokens, usage.cost_usd, usage.last_model), (2, 9, 0.0, None))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "ledger.json")
            path.write_text(V1_TEXT, encoding="utf-8")
            record(path, CATALOG, "m", 1, 1, 60.0, cost_usd=0.5, actual_model="x")
            document = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(document["schema_version"], 2)
        self.assertEqual((document["models"]["m"]["requests"], document["models"]["m"]["cost_usd"]), (3, 0.5))

    def test_v2_loads(self):
        text = dumps_ledger(loads_ledger(V1_TEXT))
        self.assertEqual(loads_ledger(text), loads_ledger(V1_TEXT))

    def test_a_newer_version_is_an_explicit_error_not_corruption(self):
        for version in (3, 4, 99):
            text = json.dumps({"schema_version": version, "models": {"m": {"anything": "new"}}})
            with self.subTest(version=version), self.assertRaisesRegex(LedgerTooNew, f"schema_version {version}"):
                loads_ledger(text)

    def test_other_bad_versions_are_corrupt(self):
        for version in (0, -1, 1.5, "2", True, None, 2.0):
            text = json.dumps({"schema_version": version, "models": {}})
            with self.subTest(version=version), self.assertRaises(LedgerFormatError):
                loads_ledger(text)
        with self.assertRaises(LedgerFormatError):
            loads_ledger(json.dumps({"models": {}}))

    def test_too_new_is_never_a_format_error(self):
        self.assertFalse(issubclass(LedgerTooNew, LedgerFormatError))

    def test_readers_and_record_raise_and_touch_nothing(self):
        text = json.dumps({"schema_version": 3, "models": {}})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "ledger.json")
            path.write_text(text, encoding="utf-8")
            warnings = []
            with self.assertRaises(LedgerTooNew):
                load_ledger(path, warnings.append)
            with self.assertRaises(LedgerTooNew):
                record(path, CATALOG, "m", 1, 1, 60.0, warn=warnings.append)
            self.assertEqual(warnings, [])
            self.assertEqual(sorted(os.listdir(directory)), ["ledger.json"])
            self.assertEqual(path.read_text(encoding="utf-8"), text)


class SchemaCommandTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.home = self._dir.name
        write(self.home, "models.json", MODELS)
        write(self.home, "ledger.json", {"schema_version": 3, "models": {}})
        self.before = snapshot(self.home)

    def tearDown(self):
        self._dir.cleanup()

    def test_every_ledger_command_exits_1_with_a_clear_message_and_changes_nothing(self):
        commands = (
            ["route", "--task-type", "trivial", "--size", "5"],
            ["ledger", "show"],
            ["ledger", "record", "--model", "loc", "--requests", "1"],
            ["run", "--task-type", "trivial", "say hi"],
        )
        for argv in commands:
            with self.subTest(argv=argv):
                code, out, err = run(self.home, argv)
                self.assertEqual(code, 1)
                self.assertIn("newer", err)
                self.assertIn("upgrade notostack", err)
                self.assertIn("not changed", err)
                self.assertEqual(snapshot(self.home), self.before)


if __name__ == "__main__":
    unittest.main()
