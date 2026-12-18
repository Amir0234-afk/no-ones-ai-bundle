import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path

from notostack import __version__
from notostack.cli import Context, main
from notostack.doctor import DoctorInputs
from notostack.manifest import HookEntry, Manifest, dump_manifest
from notostack.paths import MANIFEST_FILENAME
from notostack.registry import load_registry

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "tool_fixture.json"
FIXED_NOW = datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc)


def _inputs(tools, *, uv_present=True, runner_output="uv 0.11.23", python_version=(3, 12, 1)):
    return DoctorInputs(
        system="Linux",
        machine="x86_64",
        python_version=python_version,
        which=lambda name: None if (name == "uv" and not uv_present) else f"/usr/bin/{name}",
        runner=lambda argv: runner_output,
        tools=tools,
    )


def _context(*, tty=False, answers=(), uv_present=True, python_version=(3, 12, 1), asked=None, home=None):
    replies = iter(answers)

    def ask(prompt):
        if asked is not None:
            asked.append(prompt)
        return next(replies)

    fixture = load_registry(FIXTURE_PATH.read_text(encoding="utf-8"))
    # Only the doctor reads the home, so a test that runs it passes its own temp home.
    home_option = {} if home is None else {"home": lambda: home}
    return Context(
        is_tty=lambda: tty,
        ask=ask,
        registry=lambda: fixture,
        environment=lambda tools: _inputs(tools, uv_present=uv_present, python_version=python_version),
        clock=lambda: FIXED_NOW,
        **home_option,
    )


def _run(argv, context=None):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(argv, context)
    return code, out.getvalue(), err.getvalue()


class CliBasicsTests(unittest.TestCase):
    def test_version_prints_package_version(self):
        code, out, _ = _run(["version"])
        self.assertEqual(code, 0)
        self.assertEqual(out, f"{__version__}\n")

    def test_missing_subcommand_is_a_usage_error(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
            main([])
        self.assertEqual(raised.exception.code, 2)

    def test_entry_point_module_runs(self):
        result = subprocess.run(
            [sys.executable, "-c", "import sys; from notostack.cli import main; sys.exit(main(['version']))"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.strip(), __version__)


class DoctorCommandTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.home = Path(self._dir.name)

    def tearDown(self):
        self._dir.cleanup()

    def _doctor(self, argv, **options):
        return _run(argv, _context(home=self.home, **options))

    def test_text_output_has_one_line_per_check(self):
        code, out, _ = self._doctor(["doctor"])
        self.assertEqual(code, 0)
        lines = out.splitlines()
        self.assertEqual(len(lines), 7)
        self.assertTrue(lines[0].startswith("OK   platform:"))
        self.assertTrue(lines[-3].startswith("OK   node:"))
        self.assertTrue(lines[-2].startswith("WARN claude:"))
        self.assertTrue(lines[-1].startswith("OK   hook:"))

    def test_hook_check_reads_the_notostack_home(self):
        entry = HookEntry(path=str(self.home / "missing-settings.json"), event="PreToolUse", group={}, created="file")
        (self.home / MANIFEST_FILENAME).write_text(dump_manifest(Manifest(schema_version=1, tools=(), hooks=(entry,))))
        code, out, _ = self._doctor(["doctor"])
        self.assertEqual(code, 0)
        self.assertIn("WARN hook: recorded in the manifest but no longer in", out)

    def test_fresh_home_reports_no_hook_and_no_gateway(self):
        code, out, _ = self._doctor(["doctor"])
        self.assertIn("OK   hook: not installed", out)
        self.assertNotIn("gateway", out)

    def test_json_output_is_machine_readable(self):
        code, out, _ = self._doctor(["doctor", "--json"])
        payload = json.loads(out)
        self.assertEqual(code, 0)
        self.assertTrue(payload["ok"])
        self.assertEqual(
            {check["name"] for check in payload["checks"]},
            {"platform", "python", "uv", "notostack on PATH", "node", "claude", "hook"},
        )

    def test_fail_gives_exit_one(self):
        code, out, _ = self._doctor(["doctor"], python_version=(3, 9, 18))
        self.assertEqual(code, 1)
        self.assertIn("FAIL python", out)

    def test_missing_uv_is_only_a_warning(self):
        code, out, _ = self._doctor(["doctor"], uv_present=False)
        self.assertEqual(code, 0)
        self.assertIn("WARN uv: not found on PATH", out)


class ConsentCommandTests(unittest.TestCase):
    def test_unknown_tool_fails(self):
        code, _, err = _run(["consent", "nope"], _context())
        self.assertEqual(code, 1)
        self.assertIn("unknown tool: nope", err)

    def test_accept_flag_accepts_without_prompt(self):
        asked = []
        code, out, _ = _run(["consent", "fixture-tool", "--accept-license"], _context(asked=asked))
        self.assertEqual(code, 0)
        self.assertEqual(asked, [])
        self.assertIn("accepted fixture-tool 9.9.9", out)
        self.assertIn("not persisted yet", out)

    def test_accept_flag_works_without_tty(self):
        code, _, _ = _run(["consent", "fixture-tool", "--accept-license"], _context(tty=False))
        self.assertEqual(code, 0)

    def test_no_tty_and_no_flag_declines_with_hint(self):
        asked = []
        code, out, err = _run(["consent", "fixture-tool"], _context(tty=False, asked=asked))
        self.assertEqual(code, 1)
        self.assertEqual(asked, [])
        self.assertIn("--accept-license", err)
        self.assertEqual(out, "")

    def test_tty_prompt_shows_details_and_accepts_yes(self):
        asked = []
        code, out, _ = _run(["consent", "fixture-tool"], _context(tty=True, answers=["Y"], asked=asked))
        self.assertEqual(code, 0)
        self.assertEqual(len(asked), 1)
        self.assertIn("fixture-tool 9.9.9", out)
        self.assertIn("License: MIT", out)
        self.assertIn("https://example.invalid/LICENSE", out)

    def test_tty_prompt_default_declines(self):
        code, _, err = _run(["consent", "fixture-tool"], _context(tty=True, answers=[""]))
        self.assertEqual(code, 1)
        self.assertIn("declined; nothing recorded", err)

    def test_tty_prompt_other_answer_declines(self):
        code, _, _ = _run(["consent", "fixture-tool"], _context(tty=True, answers=["sure"]))
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
