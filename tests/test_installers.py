import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
INSTALL_SH = REPO_ROOT / "install.sh"
INSTALL_PS1 = REPO_ROOT / "install.ps1"
IS_WINDOWS = os.name == "nt"
PS_TIMEOUT_SECONDS = 30


def _isolated_env(home: Path, extra_path: str = "") -> dict[str, str]:
    env = dict(os.environ)
    env["HOME"] = str(home)
    env["USERPROFILE"] = str(home)
    env["NOTOSTACK_HOME"] = str(home / ".notostack-test")
    if extra_path:
        env["PATH"] = extra_path + os.pathsep + env.get("PATH", "")
    return env


def _write_fake_tool(bin_dir: Path, name: str, marker: Path) -> None:
    script = bin_dir / name
    script.write_text(f"#!/bin/sh\ntouch '{marker}'\nexit 1\n", encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IXUSR)


def _write_uv_stub_sh(bin_dir: Path, marker: Path, list_stdout: str, list_stderr: str, list_status: int) -> None:
    script = bin_dir / "uv"
    script.write_text(
        "#!/bin/sh\n"
        'case "$1 $2" in\n'
        f'  "tool list") printf \'%s\' "{list_stdout}"; printf \'%s\' "{list_stderr}" >&2; exit {list_status} ;;\n'
        f'  "tool uninstall") touch \'{marker}\'; exit 0 ;;\n'
        "esac\n"
        'case "$1" in --version) echo "uv 0.0.0"; exit 0 ;; esac\n'
        "exit 0\n",
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)


def _write_uv_stub_cmd(bin_dir: Path, marker: Path, list_stderr: str, list_status: int) -> None:
    (bin_dir / "uv.cmd").write_text(
        "@echo off\r\n"
        'if "%1"=="--version" (echo uv 0.0.0& exit /b 0)\r\n'
        f'if "%1"=="tool" if "%2"=="list" (echo {list_stderr} 1>&2& exit /b {list_status})\r\n'
        f'if "%1"=="tool" if "%2"=="uninstall" (echo called> "{marker}"& exit /b 0)\r\n'
        "exit /b 0\r\n",
        encoding="ascii",
    )


@unittest.skipIf(IS_WINDOWS, "POSIX installer")
class InstallShTests(unittest.TestCase):
    def test_syntax_is_valid_posix_sh(self):
        result = subprocess.run(["sh", "-n", str(INSTALL_SH)], capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_dry_run_prints_plan_and_creates_no_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            result = subprocess.run(
                ["sh", str(INSTALL_SH), "--dry-run"],
                cwd=REPO_ROOT,
                env=_isolated_env(home),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Plan:", result.stdout)
            self.assertIn("Dry run: nothing was changed.", result.stdout)
            self.assertEqual(list(home.iterdir()), [])

    def test_dry_run_never_calls_curl_or_wget(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            marker = root / "network-called"
            _write_fake_tool(bin_dir, "curl", marker)
            _write_fake_tool(bin_dir, "wget", marker)
            result = subprocess.run(
                ["sh", str(INSTALL_SH), "--dry-run"],
                cwd=REPO_ROOT,
                env=_isolated_env(root / "home", extra_path=str(bin_dir)),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(marker.exists(), "dry run must not reach the network")

    def test_uninstall_dry_run_prints_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run(
                ["sh", str(INSTALL_SH), "--uninstall", "--dry-run"],
                cwd=REPO_ROOT,
                env=_isolated_env(Path(tmp)),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("uv tool uninstall notostack", result.stdout)

    def _run_uninstall_with_stub(self, list_stdout, list_stderr, list_status):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            marker = root / "uninstall-called"
            _write_uv_stub_sh(bin_dir, marker, list_stdout, list_stderr, list_status)
            result = subprocess.run(
                ["sh", str(INSTALL_SH), "--uninstall", "--yes"],
                cwd=REPO_ROOT,
                env=_isolated_env(root / "home", extra_path=str(bin_dir)),
                capture_output=True,
                text=True,
                check=False,
            )
            return result, marker.exists()

    def test_uninstall_with_no_tools_installed_exits_zero_without_uninstalling(self):
        result, uninstall_called = self._run_uninstall_with_stub("", "error: No tools installed\n", 1)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("notostack is not installed", result.stdout)
        self.assertFalse(uninstall_called)

    def test_uninstall_with_only_other_tools_reports_not_installed(self):
        result, uninstall_called = self._run_uninstall_with_stub("ruff v0.1.0\n- ruff\n", "", 0)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("notostack is not installed", result.stdout)
        self.assertFalse(uninstall_called)

    def test_uninstall_runs_uv_uninstall_when_notostack_is_listed(self):
        result, uninstall_called = self._run_uninstall_with_stub("notostack v0.1.0\n- notostack\n", "", 0)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("uv was left in place", result.stdout)
        self.assertTrue(uninstall_called)

    def _plan(self, *args):
        with tempfile.TemporaryDirectory() as tmp:
            return subprocess.run(
                ["sh", str(INSTALL_SH), "--dry-run", *args], cwd=REPO_ROOT, env=_isolated_env(Path(tmp)),
                capture_output=True, text=True, check=False,
            )

    def test_install_plan_has_the_next_step_and_no_claude_edit(self):
        result = self._plan()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("notostack install --dry-run", result.stdout)
        self.assertIn("does not edit ~/.claude", result.stdout)

    def test_secrets_flag_installs_the_pinned_extra(self):
        plain, with_extra = self._plan(), self._plan("--secrets")
        self.assertNotIn("[secrets]", plain.stdout)
        self.assertRegex(with_extra.stdout, r"notostack\[secrets\] @ file://")

    def test_secrets_flag_refuses_a_source_that_cannot_be_a_url(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {**_isolated_env(Path(tmp)), "NOTOSTACK_SOURCE": "/tmp/a#b"}
            result = subprocess.run(
                ["sh", str(INSTALL_SH), "--dry-run", "--secrets"], cwd=REPO_ROOT, env=env,
                capture_output=True, text=True, check=False,
            )
        self.assertEqual(result.returncode, 1)
        self.assertIn("--secrets cannot use", result.stderr)

    def _uninstall_order(self, notostack_exit):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir, tool_bin, log = root / "bin", root / "toolbin", root / "log"
            bin_dir.mkdir()
            tool_bin.mkdir()
            uv = bin_dir / "uv"
            uv.write_text(
                "#!/bin/sh\n"
                f'case "$1 $2" in\n  "tool list") echo "notostack v0"; exit 0 ;;\n'
                f'  "tool dir") echo "{tool_bin}"; exit 0 ;;\n'
                f'  "tool uninstall") echo "uv tool uninstall" >> "{log}"; exit 0 ;;\nesac\nexit 0\n',
                encoding="utf-8",
            )
            fake = tool_bin / "notostack"
            fake.write_text(f'#!/bin/sh\necho "notostack $*" >> "{log}"\nexit {notostack_exit}\n', encoding="utf-8")
            for script in (uv, fake):
                script.chmod(script.stat().st_mode | stat.S_IXUSR)
            result = subprocess.run(
                ["sh", str(INSTALL_SH), "--uninstall", "--yes"], cwd=REPO_ROOT,
                env=_isolated_env(root / "home", extra_path=str(bin_dir)), capture_output=True, text=True, check=False,
            )
            return result, log.read_text(encoding="utf-8").splitlines() if log.exists() else []

    def test_uninstall_runs_notostack_uninstall_before_the_tool_is_removed(self):
        result, calls = self._uninstall_order(0)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["notostack uninstall --yes", "uv tool uninstall"])

    def test_a_failed_notostack_uninstall_leaves_the_tool_in_place(self):
        result, calls = self._uninstall_order(1)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(calls, ["notostack uninstall --yes"])
        self.assertIn("left in place", result.stderr)

    def test_unknown_option_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run(
                ["sh", str(INSTALL_SH), "--bogus"],
                cwd=REPO_ROOT,
                env=_isolated_env(Path(tmp)),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("unknown option", result.stderr)

    @unittest.skipIf(shutil.which("shellcheck") is None, "shellcheck is not installed")
    def test_shellcheck_passes_when_installed(self):
        result = subprocess.run(["shellcheck", str(INSTALL_SH)], capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


@unittest.skipUnless(IS_WINDOWS, "Windows PowerShell installer")
class InstallPs1Tests(unittest.TestCase):
    def test_dry_run_prints_plan_and_creates_no_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            result = subprocess.run(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(INSTALL_PS1),
                    "-DryRun",
                ],
                cwd=REPO_ROOT,
                env=_isolated_env(home),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Plan:", result.stdout)
            self.assertIn("Dry run: nothing was changed.", result.stdout)
            entries = {entry.name for entry in home.iterdir()}
            self.assertNotIn(".local", entries)
            self.assertNotIn(".notostack", entries)
            self.assertFalse(Path(_isolated_env(home)["NOTOSTACK_HOME"]).exists())

    def test_plan_has_the_next_step_and_the_secrets_extra(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run(
                ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(INSTALL_PS1),
                 "-DryRun", "-Secrets"],
                cwd=REPO_ROOT, env=_isolated_env(Path(tmp)), capture_output=True, text=True, check=False,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("notostack install --dry-run", result.stdout)
        self.assertRegex(result.stdout, r"notostack\[secrets\] @ file:///")

    def test_redirected_stdin_without_yes_exits_one_without_prompting(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.devnull, "rb") as devnull:
                result = subprocess.run(
                    ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(INSTALL_PS1)],
                    cwd=REPO_ROOT,
                    env=_isolated_env(Path(tmp)),
                    stdin=devnull,
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=PS_TIMEOUT_SECONDS,
                )
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("non-interactive: pass -Yes to continue", result.stdout + result.stderr)

    def test_uninstall_with_no_tools_installed_exits_zero_without_uninstalling(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            marker = root / "uninstall-called"
            _write_uv_stub_cmd(bin_dir, marker, "error: No tools installed", 1)
            result = subprocess.run(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(INSTALL_PS1),
                    "-Uninstall",
                    "-Yes",
                ],
                cwd=REPO_ROOT,
                env=_isolated_env(root / "home", extra_path=str(bin_dir)),
                capture_output=True,
                text=True,
                check=False,
                timeout=PS_TIMEOUT_SECONDS,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("notostack is not installed", result.stdout)
            self.assertFalse(marker.exists())


if __name__ == "__main__":
    unittest.main()
