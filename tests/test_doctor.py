import json
import unittest

from notostack.doctor import (
    FAIL,
    OK,
    WARN,
    Check,
    DoctorInputs,
    ProbeError,
    check_node,
    check_on_path,
    check_platform,
    check_python,
    check_uv,
    exit_code,
    render_json,
    render_text,
    run_checks,
)
from notostack.registry import ToolSpec

NODE_TOOL = ToolSpec("needs-node-tool", "1.0.0", "MIT", "https://example.invalid/LICENSE", True)
PLAIN_TOOL = ToolSpec("plain-tool", "1.0.0", "MIT", "https://example.invalid/LICENSE", False)


class FakeSystem:
    def __init__(self, present=("uv", "notostack", "node"), outputs=None, errors=()):
        self.present = set(present)
        self.outputs = outputs or {}
        self.errors = set(errors)
        self.calls = []

    def which(self, name):
        return f"/usr/bin/{name}" if name in self.present else None

    def runner(self, argv):
        self.calls.append(argv)
        key = " ".join(argv)
        if key in self.errors:
            raise ProbeError("boom")
        return self.outputs.get(key, "")


def _default_outputs():
    return {"uv --version": "uv 0.11.23", "node --version": "v22.0.0"}


class PlatformTests(unittest.TestCase):
    def test_known_systems_are_ok(self):
        for system in ("Linux", "Darwin", "Windows"):
            with self.subTest(system=system):
                self.assertEqual(check_platform(system, "x86_64").status, OK)

    def test_unknown_system_or_arch_is_warning(self):
        self.assertEqual(check_platform("Plan9", "x86_64").status, WARN)
        self.assertEqual(check_platform("Linux", "").status, WARN)


class PythonTests(unittest.TestCase):
    def test_python_310_and_newer_are_ok(self):
        for version in ((3, 10, 0), (3, 12, 1), (3, 14, 0)):
            with self.subTest(version=version):
                self.assertEqual(check_python(version).status, OK)

    def test_below_310_fails(self):
        check = check_python((3, 9, 18))
        self.assertEqual(check.status, FAIL)
        self.assertIn("3.9.18", check.reason)

    def test_reason_uses_only_major_minor_patch(self):
        self.assertEqual(check_python((3, 12, 1, "final", 0)).reason, "3.12.1 (>= 3.10 required)")


class UvTests(unittest.TestCase):
    def test_missing_uv_is_warning_and_never_probed(self):
        system = FakeSystem(present=())
        check = check_uv(system.which, system.runner)
        self.assertEqual(check.status, WARN)
        self.assertEqual(system.calls, [])

    def test_present_uv_reports_version(self):
        system = FakeSystem(outputs=_default_outputs())
        check = check_uv(system.which, system.runner)
        self.assertEqual(check, Check("uv", OK, "uv 0.11.23"))
        self.assertEqual(system.calls, [["uv", "--version"]])

    def test_failed_probe_is_warning(self):
        system = FakeSystem(errors={"uv --version"})
        self.assertEqual(check_uv(system.which, system.runner).status, WARN)


class PathTests(unittest.TestCase):
    def test_found_and_missing(self):
        self.assertEqual(check_on_path("notostack", FakeSystem().which).status, OK)
        self.assertEqual(check_on_path("notostack", FakeSystem(present=()).which).status, WARN)


class NodeTests(unittest.TestCase):
    def test_skipped_when_no_tool_needs_node(self):
        system = FakeSystem(present=())
        self.assertIsNone(check_node((PLAIN_TOOL,), system.which, system.runner))
        self.assertEqual(system.calls, [])

    def test_missing_node_fails_when_required(self):
        system = FakeSystem(present=())
        check = check_node((NODE_TOOL,), system.which, system.runner)
        self.assertEqual(check.status, FAIL)
        self.assertEqual(system.calls, [])

    def test_node_version_probe_failure_fails(self):
        system = FakeSystem(errors={"node --version"})
        self.assertEqual(check_node((NODE_TOOL,), system.which, system.runner).status, FAIL)

    def test_present_node_reports_version(self):
        system = FakeSystem(outputs=_default_outputs())
        self.assertEqual(check_node((NODE_TOOL,), system.which, system.runner), Check("node", OK, "v22.0.0"))


class RunChecksTests(unittest.TestCase):
    def _inputs(self, system, tools=(), python_version=(3, 12, 1)):
        return DoctorInputs(
            system="Linux",
            machine="x86_64",
            python_version=python_version,
            which=system.which,
            runner=system.runner,
            tools=tools,
        )

    def test_default_checks_without_node_tools(self):
        system = FakeSystem(outputs=_default_outputs())
        checks = run_checks(self._inputs(system, tools=(PLAIN_TOOL,)))
        self.assertEqual([check.name for check in checks], ["platform", "python", "uv", "notostack on PATH"])

    def test_node_check_added_when_tool_needs_it(self):
        system = FakeSystem(outputs=_default_outputs())
        checks = run_checks(self._inputs(system, tools=(NODE_TOOL,)))
        self.assertEqual(checks[-1].name, "node")

    def test_only_read_only_probes_are_run(self):
        system = FakeSystem(outputs=_default_outputs())
        run_checks(self._inputs(system, tools=(NODE_TOOL,)))
        self.assertEqual(system.calls, [["uv", "--version"], ["node", "--version"]])

    def test_exit_code_is_one_only_on_fail(self):
        warn_only = run_checks(self._inputs(FakeSystem(present=(), outputs=_default_outputs())))
        self.assertEqual(exit_code(warn_only), 0)
        failing = run_checks(self._inputs(FakeSystem(outputs=_default_outputs()), python_version=(3, 8, 0)))
        self.assertEqual(exit_code(failing), 1)


class RenderTests(unittest.TestCase):
    CHECKS = (Check("platform", OK, "Linux x86_64"), Check("uv", WARN, "not found on PATH"))

    def test_text_has_one_line_per_check(self):
        self.assertEqual(
            render_text(self.CHECKS),
            "OK   platform: Linux x86_64\nWARN uv: not found on PATH\n",
        )

    def test_json_has_ok_flag_and_checks(self):
        payload = json.loads(render_json(self.CHECKS))
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["checks"][1], {"name": "uv", "status": "WARN", "reason": "not found on PATH"})

    def test_json_ok_is_false_on_fail(self):
        payload = json.loads(render_json((Check("python", FAIL, "old"),)))
        self.assertFalse(payload["ok"])


if __name__ == "__main__":
    unittest.main()
