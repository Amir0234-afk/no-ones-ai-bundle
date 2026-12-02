import json
import random
import tempfile
import unittest
from pathlib import Path

from notostack.jsonkey import (
    NOTOSTACK_KEY,
    JsonKeyError,
    remove_json_key,
    remove_json_key_in_file,
    set_json_key,
    set_json_key_in_file,
)

PROPERTY_CASES = 300
SEED = 20261203
OWNED_VALUE = {"version": "1.0.0", "files": ["a"]}


class JsonKeyTests(unittest.TestCase):
    def test_set_appends_key_and_keeps_others_in_order(self):
        text = '{\n  "zeta": 1,\n  "alpha": 2\n}\n'
        result = set_json_key(text, NOTOSTACK_KEY, OWNED_VALUE)
        self.assertEqual(list(json.loads(result)), ["zeta", "alpha", NOTOSTACK_KEY])
        self.assertEqual(
            result,
            '{\n  "zeta": 1,\n  "alpha": 2,\n  "_notostack": {\n    "version": "1.0.0",\n    "files": [\n      "a"\n    ]\n  }\n}\n',
        )

    def test_set_existing_key_keeps_its_position(self):
        text = '{"a": 1, "_notostack": 0, "b": 2}'
        result = set_json_key(text, NOTOSTACK_KEY, 9)
        self.assertEqual(result, '{"a": 1, "_notostack": 9, "b": 2}')

    def test_indent_is_taken_from_file(self):
        four = '{\n    "a": 1\n}\n'
        tab = '{\n\t"a": 1\n}\n'
        self.assertIn('\n    "_notostack": 1', set_json_key(four, NOTOSTACK_KEY, 1))
        self.assertIn('\n\t"_notostack": 1', set_json_key(tab, NOTOSTACK_KEY, 1))

    def test_compact_file_stays_compact(self):
        self.assertEqual(set_json_key('{"a":1}', NOTOSTACK_KEY, 1), '{"a": 1, "_notostack": 1}')

    def test_crlf_file_stays_crlf(self):
        result = set_json_key('{\r\n  "a": 1\r\n}\r\n', NOTOSTACK_KEY, 1)
        self.assertNotIn("\r\r", result)
        self.assertTrue(result.endswith("}\r\n"))
        self.assertNotRegex(result.replace("\r\n", ""), "\n")

    def test_remove_deletes_only_owned_key(self):
        text = '{\n  "a": 1,\n  "_notostack": {"x": 1},\n  "b": 2\n}\n'
        result = remove_json_key(text, NOTOSTACK_KEY)
        self.assertEqual(json.loads(result), {"a": 1, "b": 2})
        self.assertEqual(list(json.loads(result)), ["a", "b"])

    def test_remove_when_absent_returns_text_unchanged(self):
        text = '{ "a":   1 }'
        self.assertEqual(remove_json_key(text, NOTOSTACK_KEY), text)

    def test_unparseable_file_raises(self):
        for bad in ("", "{", '{"a": 1,}', "[1, 2]"):
            with self.subTest(text=bad), self.assertRaises(JsonKeyError):
                set_json_key(bad, NOTOSTACK_KEY, 1)

    def test_duplicate_keys_raise_instead_of_silently_dropping_data(self):
        with self.assertRaises(JsonKeyError):
            remove_json_key('{"a": 1, "a": 2}', NOTOSTACK_KEY)

    def test_unserializable_value_raises(self):
        with self.assertRaises(JsonKeyError):
            set_json_key("{}", NOTOSTACK_KEY, object())

    def test_set_is_idempotent(self):
        once = set_json_key('{"a": 1}\n', NOTOSTACK_KEY, OWNED_VALUE)
        self.assertEqual(set_json_key(once, NOTOSTACK_KEY, OWNED_VALUE), once)


class JsonKeyFileTests(unittest.TestCase):
    def test_bad_json_file_is_not_touched(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            path.write_bytes(b'{"a": 1,')
            with self.assertRaises(JsonKeyError):
                set_json_key_in_file(path, NOTOSTACK_KEY, 1)
            self.assertEqual(path.read_bytes(), b'{"a": 1,')

    def test_missing_file_is_created_then_cleaned_up_by_key_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            self.assertTrue(set_json_key_in_file(path, NOTOSTACK_KEY, 1))
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {NOTOSTACK_KEY: 1})
            self.assertTrue(remove_json_key_in_file(path, NOTOSTACK_KEY))
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {})

    def test_remove_on_missing_file_creates_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "absent.json"
            self.assertFalse(remove_json_key_in_file(path, NOTOSTACK_KEY))
            self.assertFalse(path.exists())


class JsonKeyPropertyTests(unittest.TestCase):
    def test_set_then_remove_keeps_other_keys_values_and_order(self):
        rng = random.Random(SEED)
        for _ in range(PROPERTY_CASES):
            original = _random_object(rng)
            indent = rng.choice([None, 2, 4, "\t"])
            text = json.dumps(original, indent=indent)
            added = set_json_key(text, NOTOSTACK_KEY, OWNED_VALUE)
            self.assertEqual(json.loads(added), {**original, NOTOSTACK_KEY: OWNED_VALUE})
            self.assertEqual(list(json.loads(added)), [*original, NOTOSTACK_KEY])
            restored = remove_json_key(added, NOTOSTACK_KEY)
            self.assertEqual(json.loads(restored), original)
            self.assertEqual(list(json.loads(restored)), list(original))


class CanonicalRoundTripTests(unittest.TestCase):
    CANONICAL_INDENTS = (2, 4, "\t")

    def test_install_then_uninstall_is_byte_identical_for_canonical_text(self):
        rng = random.Random(SEED + 1)
        for indent in self.CANONICAL_INDENTS:
            for trailing in ("", "\n"):
                for _ in range(PROPERTY_CASES // len(self.CANONICAL_INDENTS)):
                    original = json.dumps(_random_object(rng), indent=indent, ensure_ascii=False) + trailing
                    with self.subTest(indent=indent, trailing=trailing, text=original):
                        installed = set_json_key(original, NOTOSTACK_KEY, OWNED_VALUE)
                        self.assertEqual(remove_json_key(installed, NOTOSTACK_KEY), original)

    def test_file_round_trip_is_byte_identical_for_each_indent(self):
        for indent in self.CANONICAL_INDENTS:
            with self.subTest(indent=indent), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "settings.json"
                original = json.dumps({"model": "x", "nested": {"k": [1, 2]}}, indent=indent, ensure_ascii=False) + "\n"
                path.write_text(original, encoding="utf-8", newline="")
                set_json_key_in_file(path, NOTOSTACK_KEY, OWNED_VALUE)
                remove_json_key_in_file(path, NOTOSTACK_KEY)
                self.assertEqual(path.read_bytes(), original.encode("utf-8"))

    def test_tab_indent_is_kept_on_install(self):
        self.assertIn('\n\t"_notostack": 1', set_json_key('{\n\t"a": 1\n}', NOTOSTACK_KEY, 1))

    def test_missing_trailing_newline_stays_absent(self):
        self.assertFalse(set_json_key('{\n  "a": 1\n}', NOTOSTACK_KEY, 1).endswith("\n"))

    def test_non_canonical_inline_arrays_are_normalized_on_first_write(self):
        result = set_json_key('{\n  "a": [1, 2]\n}\n', NOTOSTACK_KEY, 1)
        self.assertEqual(result, '{\n  "a": [\n    1,\n    2\n  ],\n  "_notostack": 1\n}\n')


def _random_value(rng: random.Random, depth: int):
    choices = ["int", "str", "bool", "null", "float"]
    if depth < 2:
        choices += ["list", "object"]
    kind = rng.choice(choices)
    if kind == "int":
        return rng.randint(-1000, 1000)
    if kind == "str":
        return "".join(rng.choice("abcé /\"") for _ in range(rng.randint(0, 8)))
    if kind == "bool":
        return rng.random() < 0.5
    if kind == "null":
        return None
    if kind == "float":
        return rng.uniform(-10, 10)
    if kind == "list":
        return [_random_value(rng, depth + 1) for _ in range(rng.randint(0, 3))]
    return _random_object(rng, depth + 1)


def _random_object(rng: random.Random, depth: int = 0) -> dict:
    keys = {"".join(rng.choice("abcxyz_") for _ in range(rng.randint(1, 6))) for _ in range(rng.randint(0, 5))}
    keys.discard(NOTOSTACK_KEY)
    return {key: _random_value(rng, depth) for key in rng.sample(sorted(keys), len(keys))}


if __name__ == "__main__":
    unittest.main()
