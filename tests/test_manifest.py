import copy
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from notostack.manifest import (
    Consent,
    HookEntry,
    OwnedBlock,
    JsonKey,
    Manifest,
    ManifestError,
    MarkedBlock,
    SecretEntry,
    ToolEntry,
    dump_manifest,
    empty_manifest,
    load_manifest,
    manifest_from_dict,
    manifest_to_dict,
    read_manifest,
    update_manifest,
)

VALID_TOOL = {
    "tool": "example-tool",
    "pinned_version": "1.2.3",
    "license": "MIT",
    "consent": {"accepted": True, "timestamp": "2026-12-02T10:00:00+00:00"},
    "files_touched": ["~/.claude/CLAUDE.md", "~/.claude/settings.json"],
    "marked_blocks": [{"path": "~/.claude/CLAUDE.md", "block_id": "example-tool"}],
    "json_keys": [{"path": "~/.claude/settings.json", "key": "_notostack"}],
}
VALID_DATA = {"schema_version": 1, "tools": [VALID_TOOL]}


def _with_tool(**changes):
    tool = copy.deepcopy(VALID_TOOL)
    tool.update(changes)
    return {"schema_version": 1, "tools": [tool]}


class ManifestRoundTripTests(unittest.TestCase):
    def test_valid_manifest_parses_into_typed_entries(self):
        manifest = manifest_from_dict(VALID_DATA)
        entry = manifest.tools[0]
        self.assertEqual(manifest.schema_version, 1)
        self.assertEqual(entry.tool, "example-tool")
        self.assertEqual(entry.consent, Consent(True, "2026-12-02T10:00:00+00:00"))
        self.assertEqual(entry.marked_blocks, (MarkedBlock("~/.claude/CLAUDE.md", "example-tool"),))
        self.assertEqual(entry.json_keys, (JsonKey("~/.claude/settings.json", "_notostack"),))

    def test_dump_then_load_is_identity(self):
        manifest = manifest_from_dict(VALID_DATA)
        self.assertEqual(load_manifest(dump_manifest(manifest)), manifest)

    def test_dump_is_stable_json_with_trailing_newline(self):
        text = dump_manifest(manifest_from_dict(VALID_DATA))
        self.assertTrue(text.endswith("\n"))
        self.assertEqual(json.loads(text), VALID_DATA)

    def test_to_dict_matches_input_shape(self):
        self.assertEqual(manifest_to_dict(manifest_from_dict(VALID_DATA)), VALID_DATA)

    def test_empty_manifest_round_trips(self):
        empty = empty_manifest()
        self.assertEqual(empty, Manifest(schema_version=1, tools=()))
        self.assertEqual(load_manifest(dump_manifest(empty)), empty)

    def test_same_tool_at_two_versions_is_allowed(self):
        second = copy.deepcopy(VALID_TOOL)
        second["pinned_version"] = "1.2.4"
        manifest = manifest_from_dict({"schema_version": 1, "tools": [VALID_TOOL, second]})
        self.assertEqual([entry.pinned_version for entry in manifest.tools], ["1.2.3", "1.2.4"])

    def test_declined_consent_has_null_timestamp(self):
        data = _with_tool(consent={"accepted": False, "timestamp": None})
        self.assertEqual(manifest_from_dict(data).tools[0].consent, Consent(False, None))

    def test_manifest_and_entries_are_immutable(self):
        manifest = manifest_from_dict(VALID_DATA)
        with self.assertRaises(AttributeError):
            manifest.schema_version = 2
        with self.assertRaises(AttributeError):
            manifest.tools[0].tool = "other"
        self.assertIsInstance(manifest.tools[0], ToolEntry)


class ManifestValidationTests(unittest.TestCase):
    def assertRejected(self, data, fragment: str) -> None:
        with self.assertRaises(ManifestError) as raised:
            manifest_from_dict(data)
        self.assertIn(fragment, str(raised.exception))

    def test_rejects_non_object_top_level(self):
        self.assertRejected([], "manifest must be an object")

    def test_rejects_missing_schema_version(self):
        self.assertRejected({"tools": []}, "missing fields")

    def test_rejects_wrong_schema_version(self):
        for bad in (0, 2, "1", 1.0, True):
            with self.subTest(schema_version=bad):
                self.assertRejected({"schema_version": bad, "tools": []}, "schema_version must be 1")

    def test_rejects_top_level_tool_fields(self):
        self.assertRejected({**VALID_DATA, "tool": "x"}, "unknown fields")

    def test_rejects_tools_that_are_not_a_list(self):
        self.assertRejected({"schema_version": 1, "tools": {}}, "tools must be a list")

    def test_rejects_missing_tool_field(self):
        tool = copy.deepcopy(VALID_TOOL)
        del tool["license"]
        self.assertRejected({"schema_version": 1, "tools": [tool]}, "missing fields")

    def test_rejects_unknown_tool_field(self):
        self.assertRejected(_with_tool(extra=1), "unknown fields")

    def test_rejects_range_instead_of_exact_version(self):
        for bad in (">=1.2.3", "^1.2.3", "1.*", "", "  "):
            with self.subTest(version=bad):
                self.assertRejected(_with_tool(pinned_version=bad), "pinned_version")

    def test_rejects_blank_tool_and_license(self):
        self.assertRejected(_with_tool(tool=" "), "must be a non-empty string")
        self.assertRejected(_with_tool(license=""), "must be a non-empty string")

    def test_rejects_accepted_consent_without_timestamp(self):
        self.assertRejected(_with_tool(consent={"accepted": True, "timestamp": None}), "consent.timestamp")

    def test_rejects_timestamp_without_offset(self):
        bad = _with_tool(consent={"accepted": True, "timestamp": "2026-12-02T10:00:00"})
        self.assertRejected(bad, "UTC offset")

    def test_rejects_unparseable_timestamp(self):
        self.assertRejected(_with_tool(consent={"accepted": True, "timestamp": "yesterday"}), "ISO 8601")

    def test_rejects_timestamp_on_declined_consent(self):
        bad = _with_tool(consent={"accepted": False, "timestamp": "2026-12-02T10:00:00+00:00"})
        self.assertRejected(bad, "must be null when not accepted")

    def test_rejects_duplicate_files(self):
        self.assertRejected(_with_tool(files_touched=["a", "a"]), "duplicates")

    def test_rejects_invalid_block_id(self):
        bad = _with_tool(marked_blocks=[{"path": "~/.claude/CLAUDE.md", "block_id": "bad id"}])
        self.assertRejected(bad, "invalid block_id")

    def test_rejects_path_used_but_not_listed_in_same_tool(self):
        bad = _with_tool(json_keys=[{"path": "/elsewhere/settings.json", "key": "_notostack"}])
        self.assertRejected(bad, "not in files_touched")

    def test_rejects_duplicate_marked_block(self):
        block = {"path": "~/.claude/CLAUDE.md", "block_id": "example-tool"}
        self.assertRejected(_with_tool(marked_blocks=[block, block]), "duplicates")

    def test_rejects_duplicate_tool_and_version(self):
        self.assertRejected({"schema_version": 1, "tools": [VALID_TOOL, VALID_TOOL]}, "duplicate tool")

    def test_load_rejects_invalid_json(self):
        with self.assertRaises(ManifestError):
            load_manifest("{not json")

    def test_dump_rejects_invalid_in_memory_manifest(self):
        bad = Manifest(schema_version=1, tools=(ToolEntry("t", ">=1", "MIT", Consent(False, None), (), (), ()),))
        with self.assertRaises(ManifestError):
            dump_manifest(bad)


class SecretsFieldTests(unittest.TestCase):
    def test_secrets_round_trip_and_absent_when_empty(self):
        data = {**VALID_DATA, "secrets": [{"name": "groq", "backend": "keyring.backends.macOS.Keyring"}]}
        manifest = manifest_from_dict(data)
        self.assertEqual(manifest.secrets, (SecretEntry("groq", "keyring.backends.macOS.Keyring"),))
        self.assertEqual(manifest_to_dict(manifest), data)
        self.assertNotIn("secrets", manifest_to_dict(manifest_from_dict(VALID_DATA)))

    def test_rejects_bad_secrets(self):
        good = {"name": "groq", "backend": "b"}
        for secrets, message in (
            ([good, good], "duplicate names"),
            ([{"name": "groq"}], "missing fields"),
            ([{**good, "value": "x"}], "unknown fields"),
            ({}, "secrets must be a list"),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(ManifestError, message):
                manifest_from_dict({**VALID_DATA, "secrets": secrets})


class HooksAndBlocksFieldTests(unittest.TestCase):
    HOOK = {"path": "/c/settings.json", "event": "PreToolUse", "group": {"matcher": "Agent", "hooks": []},
            "created": "event"}
    BLOCK = {"path": "/c/CLAUDE.md", "block_id": "routing", "created_file": False}

    def test_round_trip_and_absent_when_empty(self):
        data = {**VALID_DATA, "hooks": [self.HOOK], "blocks": [self.BLOCK]}
        manifest = manifest_from_dict(data)
        self.assertEqual(manifest.hooks, (HookEntry("/c/settings.json", "PreToolUse", self.HOOK["group"], "event"),))
        self.assertEqual(manifest.blocks, (OwnedBlock("/c/CLAUDE.md", "routing", False),))
        self.assertEqual(manifest_to_dict(manifest), data)
        self.assertEqual(set(manifest_to_dict(manifest_from_dict(VALID_DATA))), {"schema_version", "tools"})

    def test_rejects_bad_entries(self):
        for field, value, message in (
            ("hooks", [self.HOOK, self.HOOK], "two groups"),
            ("hooks", [{**self.HOOK, "created": "maybe"}], "created must be one of"),
            ("hooks", [{**self.HOOK, "group": []}], "group must be an object"),
            ("hooks", [{**self.HOOK, "extra": 1}], "unknown fields"),
            ("blocks", [self.BLOCK, self.BLOCK], "duplicates"),
            ("blocks", [{**self.BLOCK, "block_id": "a b"}], "invalid block_id"),
            ("blocks", [{**self.BLOCK, "created_file": "no"}], "must be a boolean"),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(ManifestError, message):
                manifest_from_dict({**VALID_DATA, field: value})


class ManifestDiskTests(unittest.TestCase):
    def test_missing_file_reads_empty_and_update_writes(self):
        with tempfile.TemporaryDirectory() as home:
            home = Path(home)
            self.assertEqual(read_manifest(home), empty_manifest())
            entry = SecretEntry("groq", "b")
            written = update_manifest(home, lambda m: replace(m, secrets=(entry,)))
            self.assertEqual(read_manifest(home), written)
            self.assertEqual((home / "manifest.json").read_text(encoding="utf-8"), dump_manifest(written))
            self.assertTrue((home / "manifest.json.lock").exists())

    def test_invalid_change_writes_nothing(self):
        with tempfile.TemporaryDirectory() as home:
            home = Path(home)
            bad = SecretEntry("groq", "b")
            with self.assertRaises(ManifestError):
                update_manifest(home, lambda m: replace(m, secrets=(bad, bad)))
            self.assertFalse((home / "manifest.json").exists())


if __name__ == "__main__":
    unittest.main()
