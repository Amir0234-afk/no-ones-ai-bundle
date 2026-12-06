"""Item 8 end to end with stubs: the runner, the `run` command, and the Phase 1 "Done when"."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from helpers_claude import Stub, result_json, user_environ
from notostack.adapters import AdapterError, Completion
from notostack.claude_adapter import claude_cli
from notostack.cli import Context, main
from notostack.ledger import LEDGER_FILENAME, load_ledger
from notostack.runner import run_task

NOW = 1_700_000_000.0
MODELS = [
    {"id": "qwen-gw", "tier": "local", "provider": "litellm", "upstream": "qwen2.5:0.5b"},
    {"id": "haiku", "tier": "haiku", "provider": "anthropic"},
    {"id": "sonnet", "tier": "sonnet", "provider": "anthropic"},
]


def local_answer(model_id, prompt):
    return Completion(text="local says hi", model="ollama_chat/qwen2.5:0.5b", tokens=12)


def local_down(model_id, prompt):
    raise AdapterError("cannot reach the gateway")


class ClaudeRunTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.dir = Path(self._dir.name)
        self.home = self.dir / "home"
        self.home.mkdir()
        (self.home / "models.json").write_text(json.dumps(MODELS), encoding="utf-8")
        self.warnings = []

    def tearDown(self):
        self._dir.cleanup()

    def claude(self, stdout, **options):
        stub = Stub(self.dir, stdout, **options)
        return claude_cli(self.home, command=stub.command, warn=self.warnings.append,
                          environ=user_environ(HOME=str(self.dir)))

    def run_task(self, adapters, task_type="trivial"):
        return run_task("say hi", task_type, home=self.home, adapters=adapters, clock=lambda: NOW,
                        warn=self.warnings.append)

    def ledger(self):
        return load_ledger(self.home / LEDGER_FILENAME).models

    def test_done_when_local_task_then_claude_tier_each_log_the_model_that_ran(self):
        local = self.run_task({"litellm": local_answer, "anthropic": self.claude(result_json())})
        self.assertEqual((local.text, local.tier, local.actual_model), ("local says hi", "local", "ollama_chat/qwen2.5:0.5b"))
        self.assertEqual(self.ledger()["qwen-gw"].last_model, "ollama_chat/qwen2.5:0.5b")
        escalated = self.run_task({"litellm": local_down, "anthropic": self.claude(result_json("from claude", cost=0.03))})
        self.assertEqual((escalated.text, escalated.tier, escalated.actual_model), ("from claude", "haiku", "claude-haiku-5-5"))
        usage = self.ledger()["haiku"]
        self.assertEqual((usage.requests, usage.tokens, usage.cost_usd, usage.last_model),
                         (1, 731, 0.03, "claude-haiku-5-5"))

    def test_a_failed_claude_attempt_that_answered_is_counted_then_escalates(self):
        calls = []

        def spy_sonnet(model_id, prompt):
            calls.append(model_id)
            return Completion(text="sonnet answer", model="claude-sonnet-5-5", tokens=3, cost_usd=0.1)

        bad = self.claude(result_json("limit reached", is_error=True, cost=0.02))
        adapters = {"litellm": local_down, "anthropic": lambda m, p: bad(m, p) if m == "haiku" else spy_sonnet(m, p)}
        result = self.run_task(adapters)
        self.assertEqual((result.model_id, calls), ("sonnet", ["sonnet"]))
        self.assertEqual([a.tier for a in result.attempts], ["local", "haiku", "sonnet"])
        usage = self.ledger()["haiku"]
        self.assertEqual((usage.requests, usage.tokens, usage.cost_usd, usage.last_model),
                         (1, 731, 0.02, "claude-haiku-5-5"))
        self.assertEqual(self.ledger()["sonnet"].last_model, "claude-sonnet-5-5")
        self.assertNotIn("qwen-gw", self.ledger())  # nothing answered there, so nothing counted

    def test_a_claude_attempt_with_no_usage_records_nothing_and_escalates(self):
        calls = []

        def spy_sonnet(model_id, prompt):
            calls.append(model_id)
            return Completion(text="sonnet answer", model="claude-sonnet-5-5", tokens=3)

        bad = self.claude("not json")
        adapters = {"litellm": local_down, "anthropic": lambda m, p: bad(m, p) if m == "haiku" else spy_sonnet(m, p)}
        result = self.run_task(adapters)
        self.assertEqual((result.model_id, calls), ("sonnet", ["sonnet"]))
        self.assertNotIn("haiku", self.ledger())

    def test_mismatch_is_warned_and_the_actual_model_is_recorded(self):
        result = self.run_task({"litellm": local_down, "anthropic": self.claude(result_json(models=("claude-sonnet-5-5",)))})
        self.assertEqual(result.actual_model, "claude-sonnet-5-5")
        self.assertEqual(self.ledger()["haiku"].last_model, "claude-sonnet-5-5")
        self.assertTrue(any("claude-sonnet-5-5" in warning and "haiku" in warning for warning in self.warnings))

    def run_cli(self, adapters, argv):
        context = Context(
            is_tty=lambda: False, ask=input, registry=lambda: (), environment=lambda t: None,
            clock=lambda: datetime.now(timezone.utc), home=lambda: self.home, epoch=lambda: NOW,
            adapters=lambda home: adapters)
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), mock.patch("sys.stdin", io.StringIO("")):
            code = main(argv, context)
        return code, out.getvalue(), err.getvalue()

    def test_run_prints_the_cost_as_an_estimate_and_json_has_it(self):
        adapters = {"litellm": local_down, "anthropic": self.claude(result_json("hello", cost=0.0284))}
        code, out, err = self.run_cli(adapters, ["run", "--task-type", "trivial", "--json", "say hi"])
        payload = json.loads(out)
        self.assertEqual((code, payload["actual_model"], payload["cost_usd"]), (0, "claude-haiku-5-5", 0.0284))
        code, out, err = self.run_cli(adapters, ["run", "--task-type", "trivial", "say hi"])
        self.assertEqual((code, out), (0, "hello\n"))
        self.assertIn("ran as claude-haiku-5-5", err)
        self.assertIn("$0.0284 (list-price estimate)", err)

    def test_local_run_does_not_print_a_cost(self):
        code, out, err = self.run_cli({"litellm": local_answer}, ["run", "--task-type", "trivial", "say hi"])
        self.assertEqual(code, 0)
        self.assertNotIn("$", err)


if __name__ == "__main__":
    unittest.main()
