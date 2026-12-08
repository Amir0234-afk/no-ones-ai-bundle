"""A stand-in for the `claude` binary: a Python script run as `python stub.py <claude args>`.

It records what it was given (arguments, stdin, environment, working directory) in `seen.json`
and answers with canned output. No test runs the real `claude`.
"""

import json
import os
import sys
from pathlib import Path

WINDOWS_START_NAMES = ("SYSTEMROOT", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP")


def user_environ(**extra):
    """A user environment for the adapter. On Windows a Python stub cannot start without SystemRoot."""
    base = {"PATH": os.environ.get("PATH", ""), "HOME": "/fake/home"}
    if os.name == "nt":
        base.update({k: v for k, v in os.environ.items() if k.upper() in WINDOWS_START_NAMES})
    return {**base, **extra}

STUB_SOURCE = """import json, os, sys, time
here = {here!r}
args = sys.argv[1:]
if args == ["--version"]:
    with open(os.path.join(here, "version_calls"), "a") as handle:
        handle.write("x")
    sys.stdout.write({version!r})
    sys.exit({version_exit!r})
stdin = sys.stdin.buffer.read().decode("utf-8")
seen = {{"argv": args, "stdin": stdin, "env": dict(os.environ), "cwd": os.getcwd()}}
with open(os.path.join(here, "seen.json"), "w") as handle:
    json.dump(seen, handle)
time.sleep({sleep!r})
sys.stdout.write({stdout!r})
sys.exit({exit_code!r})
"""


def model_usage(*names, input_tokens=8, output_tokens=723, cost=0.0284):
    return {
        name: {"inputTokens": input_tokens, "outputTokens": output_tokens, "cacheReadInputTokens": 98777,
               "cacheCreationInputTokens": 164486, "costUSD": cost, "costBasis": "list", "canonicalModel": name}
        for name in names
    }


def result_json(result="ok", models=("claude-haiku-5-5",), cost=0.0284, **overrides):
    document = {"type": "result", "subtype": "success", "is_error": False, "result": result,
                "total_cost_usd": cost, "modelUsage": model_usage(*models, cost=cost)}
    document.update(overrides)
    return json.dumps({key: value for key, value in document.items() if value is not ...})


class Stub:
    def __init__(self, directory, stdout, exit_code=0, version="2.1.339 (Claude Code)", version_exit=0, sleep=0):
        self.directory = Path(directory)
        self.script = self.directory / "stub_claude.py"
        self.script.write_text(STUB_SOURCE.format(
            here=str(self.directory), version=version, version_exit=version_exit, sleep=sleep, stdout=stdout,
            exit_code=exit_code), encoding="utf-8")
        self.command = (sys.executable, str(self.script))

    def seen(self):
        return json.loads((self.directory / "seen.json").read_text(encoding="utf-8"))

    def version_calls(self):
        path = self.directory / "version_calls"
        return len(path.read_text()) if path.exists() else 0
