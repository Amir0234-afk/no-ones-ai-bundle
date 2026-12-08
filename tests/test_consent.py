import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from notostack.consent import grant_consent, has_consent, is_accepted_answer, record_consent
from notostack.manifest import dump_manifest, empty_manifest, load_manifest
from notostack.registry import ToolSpec, load_registry

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "tool_fixture.json"
FIXED_NOW = datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc)
NO_TOOLS = frozenset()


def _silent(line):
    return None


def _spec():
    return load_registry(FIXTURE_PATH.read_text(encoding="utf-8"))[0]


class _Recorder:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.prompts = []
        self.lines = []

    def ask(self, prompt):
        self.prompts.append(prompt)
        if not self.answers:
            raise EOFError
        return self.answers.pop(0)

    def write(self, line):
        self.lines.append(line)


def _clock(when=FIXED_NOW):
    return lambda: when


class AnswerTests(unittest.TestCase):
    def test_yes_and_y_accept_in_any_case_with_whitespace(self):
        for answer in ("y", "Y", "yes", "Yes", "YES", "  y  ", " Yes\n"):
            with self.subTest(answer=answer):
                self.assertTrue(is_accepted_answer(answer))

    def test_everything_else_declines(self):
        for answer in ("", "n", "no", "yep", "yes please", "sure", "ye"):
            with self.subTest(answer=answer):
                self.assertFalse(is_accepted_answer(answer))


class GrantConsentTests(unittest.TestCase):
    def test_prompt_shows_name_version_license_and_url(self):
        recorder = _Recorder("y")
        grant_consent(
            empty_manifest(), _spec(), accepted=NO_TOOLS, ask=recorder.ask, write=recorder.write, clock=_clock()
        )
        self.assertEqual(recorder.lines[0], "Tool:    fixture-tool 9.9.9")
        self.assertEqual(recorder.lines[1], "License: MIT")
        self.assertEqual(recorder.lines[2], "URL:     https://example.invalid/LICENSE")
        self.assertEqual(len(recorder.prompts), 1)

    def test_yes_records_consent_with_utc_timestamp(self):
        manifest, granted = grant_consent(
            empty_manifest(), _spec(), accepted=NO_TOOLS, ask=_Recorder("Y").ask, write=_silent, clock=_clock()
        )
        self.assertTrue(granted)
        entry = manifest.tools[0]
        self.assertEqual((entry.tool, entry.pinned_version, entry.license), ("fixture-tool", "9.9.9", "MIT"))
        self.assertEqual(entry.consent.timestamp, "2026-12-02T10:00:00+00:00")

    def test_timestamp_is_converted_to_utc(self):
        offset = timezone(timedelta(hours=5))
        local = datetime(2026, 12, 2, 15, 0, tzinfo=offset)
        manifest, _ = grant_consent(
            empty_manifest(), _spec(), accepted=NO_TOOLS, ask=_Recorder("y").ask, write=_silent, clock=_clock(local)
        )
        self.assertEqual(manifest.tools[0].consent.timestamp, "2026-12-02T10:00:00+00:00")

    def test_decline_records_nothing(self):
        before = empty_manifest()
        manifest, granted = grant_consent(
            before, _spec(), accepted=NO_TOOLS, ask=_Recorder("").ask, write=_silent, clock=_clock()
        )
        self.assertFalse(granted)
        self.assertEqual(manifest, before)

    def test_eof_on_prompt_declines(self):
        manifest, granted = grant_consent(
            empty_manifest(), _spec(), accepted=NO_TOOLS, ask=_Recorder().ask, write=_silent, clock=_clock()
        )
        self.assertFalse(granted)
        self.assertEqual(manifest.tools, ())

    def test_no_ask_callable_declines_without_prompting(self):
        recorder = _Recorder("y")
        manifest, granted = grant_consent(
            empty_manifest(), _spec(), accepted=NO_TOOLS, ask=None, write=recorder.write, clock=_clock()
        )
        self.assertFalse(granted)
        self.assertEqual(recorder.lines, [])
        self.assertEqual(manifest.tools, ())

    def test_accepted_set_skips_prompt(self):
        recorder = _Recorder()
        manifest, granted = grant_consent(
            empty_manifest(),
            _spec(),
            accepted=frozenset({"fixture-tool"}),
            ask=recorder.ask,
            write=recorder.write,
            clock=_clock(),
        )
        self.assertTrue(granted)
        self.assertEqual(recorder.prompts, [])
        self.assertEqual(recorder.lines[1], "License: MIT")
        self.assertEqual(len(manifest.tools), 1)

    def test_accepted_set_for_other_tool_does_not_accept(self):
        manifest, granted = grant_consent(
            empty_manifest(),
            _spec(),
            accepted=frozenset({"some-other-tool"}),
            ask=None,
            write=_silent,
            clock=_clock(),
        )
        self.assertFalse(granted)
        self.assertEqual(manifest.tools, ())

    def test_existing_consent_for_same_version_does_not_prompt(self):
        granted_once = record_consent(empty_manifest(), _spec(), FIXED_NOW)
        recorder = _Recorder()
        manifest, granted = grant_consent(
            granted_once, _spec(), accepted=NO_TOOLS, ask=recorder.ask, write=recorder.write, clock=_clock()
        )
        self.assertTrue(granted)
        self.assertEqual(recorder.prompts, [])
        self.assertEqual(manifest, granted_once)

    def test_version_change_requires_a_new_prompt(self):
        first = record_consent(empty_manifest(), _spec(), FIXED_NOW)
        newer = ToolSpec("fixture-tool", "9.9.10", "MIT", "https://example.invalid/LICENSE", True)
        self.assertFalse(has_consent(first, "fixture-tool", "9.9.10"))
        recorder = _Recorder("")
        manifest, granted = grant_consent(
            first, newer, accepted=NO_TOOLS, ask=recorder.ask, write=recorder.write, clock=_clock()
        )
        self.assertFalse(granted)
        self.assertEqual(len(recorder.prompts), 1)
        self.assertEqual(manifest, first)


class ConsentRecordTests(unittest.TestCase):
    def test_has_consent_matches_tool_and_version(self):
        manifest = record_consent(empty_manifest(), _spec(), FIXED_NOW)
        self.assertTrue(has_consent(manifest, "fixture-tool", "9.9.9"))
        self.assertFalse(has_consent(manifest, "fixture-tool", "9.9.8"))
        self.assertFalse(has_consent(manifest, "other", "9.9.9"))

    def test_record_consent_does_not_mutate_input(self):
        before = empty_manifest()
        record_consent(before, _spec(), FIXED_NOW)
        self.assertEqual(before.tools, ())

    def test_recorded_consent_survives_manifest_round_trip(self):
        manifest = record_consent(empty_manifest(), _spec(), FIXED_NOW)
        reloaded = load_manifest(dump_manifest(manifest))
        self.assertEqual(reloaded, manifest)
        self.assertTrue(has_consent(reloaded, "fixture-tool", "9.9.9"))


if __name__ == "__main__":
    unittest.main()
