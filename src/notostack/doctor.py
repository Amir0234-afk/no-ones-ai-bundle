import json
import platform
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import asdict, dataclass

from notostack.registry import ToolSpec

MIN_PYTHON = (3, 10)
KNOWN_SYSTEMS = frozenset({"Linux", "Darwin", "Windows"})
PROBE_TIMEOUT_SECONDS = 10
UV_COMMAND = "uv"
NODE_COMMAND = "node"
NOTOSTACK_COMMAND = "notostack"
OK = "OK"
WARN = "WARN"
FAIL = "FAIL"

Which = Callable[[str], str | None]
Runner = Callable[[list[str]], str]


class ProbeError(Exception):
    pass


@dataclass(frozen=True)
class Check:
    name: str
    status: str
    reason: str


@dataclass(frozen=True)
class DoctorInputs:
    system: str
    machine: str
    python_version: tuple[int, ...]
    which: Which
    runner: Runner
    tools: tuple[ToolSpec, ...]


def _min_python_text() -> str:
    return ".".join(str(part) for part in MIN_PYTHON)


def check_platform(system: str, machine: str) -> Check:
    known = system in KNOWN_SYSTEMS and bool(machine)
    return Check("platform", OK if known else WARN, f"{system or 'unknown OS'} {machine or 'unknown arch'}")


def check_python(version: tuple[int, ...]) -> Check:
    text = ".".join(str(part) for part in version[:3])
    if tuple(version[:2]) >= MIN_PYTHON:
        return Check("python", OK, f"{text} (>= {_min_python_text()} required)")
    return Check("python", FAIL, f"{text} is below required {_min_python_text()}")


def check_uv(which: Which, runner: Runner) -> Check:
    if which(UV_COMMAND) is None:
        return Check("uv", WARN, "not found on PATH")
    try:
        output = runner([UV_COMMAND, "--version"])
    except ProbeError as exc:
        return Check("uv", WARN, f"version probe failed: {exc}")
    return Check("uv", OK, output)


def check_on_path(name: str, which: Which) -> Check:
    if which(name) is None:
        return Check(f"{name} on PATH", WARN, "not found on PATH")
    return Check(f"{name} on PATH", OK, "found")


def check_node(tools: tuple[ToolSpec, ...], which: Which, runner: Runner) -> Check | None:
    if not any(spec.needs_node for spec in tools):
        return None
    if which(NODE_COMMAND) is None:
        return Check("node", FAIL, "required by a registered tool but not found on PATH")
    try:
        output = runner([NODE_COMMAND, "--version"])
    except ProbeError as exc:
        return Check("node", FAIL, f"version probe failed: {exc}")
    return Check("node", OK, output)


def run_checks(inputs: DoctorInputs) -> tuple[Check, ...]:
    checks = [
        check_platform(inputs.system, inputs.machine),
        check_python(inputs.python_version),
        check_uv(inputs.which, inputs.runner),
        check_on_path(NOTOSTACK_COMMAND, inputs.which),
    ]
    node = check_node(inputs.tools, inputs.which, inputs.runner)
    if node is not None:
        checks.append(node)
    return tuple(checks)


def exit_code(checks: tuple[Check, ...]) -> int:
    return 1 if any(check.status == FAIL for check in checks) else 0


def render_text(checks: tuple[Check, ...]) -> str:
    return "".join(f"{check.status:<4} {check.name}: {check.reason}\n" for check in checks)


def render_json(checks: tuple[Check, ...]) -> str:
    payload = {"ok": exit_code(checks) == 0, "checks": [asdict(check) for check in checks]}
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def _run_probe(argv: list[str]) -> str:
    try:
        result = subprocess.run(argv, capture_output=True, text=True, check=True, timeout=PROBE_TIMEOUT_SECONDS)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ProbeError(str(exc)) from exc
    return result.stdout.strip()


def real_inputs(tools: tuple[ToolSpec, ...]) -> DoctorInputs:
    return DoctorInputs(
        system=platform.system(),
        machine=platform.machine(),
        python_version=tuple(sys.version_info[:3]),
        which=shutil.which,
        runner=_run_probe,
        tools=tools,
    )
