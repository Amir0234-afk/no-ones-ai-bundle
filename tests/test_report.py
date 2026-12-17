import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from notostack.cli import Context, main
from notostack.hook_log import append_record
from notostack.ledger import Ledger, Usage, dumps_ledger
from notostack.report import build_report
from notostack.report_render import render_json, render_text

NOW = 1_800_000_000.0  # 2027-01-15T08:00:00Z
DAY = 86_400
IN_WINDOW = "2027-01-15T07:00:00Z"
OLD = "2026-12-01T00:00:00Z"
PROJECT = "-proj"
USAGE_OPUS = {"input_tokens": 1000, "output_tokens": 200}
USAGE_HAIKU = {"input_tokens": 1000, "output_tokens": 200}


def assistant(model, usage, message_id, timestamp=IN_WINDOW):
    return {"type": "assistant", "timestamp": timestamp, "requestId": f"req-{message_id}",
            "message": {"id": message_id, "model": model, "usage": usage}}


class ReportFixture(unittest.TestCase):
    def setUp(self):
        self._home = tempfile.TemporaryDirectory()
        self._claude = tempfile.TemporaryDirectory()
        self.home = Path(self._home.name)
        self.claude = Path(self._claude.name)
        self.project = self.claude / "projects" / PROJECT

    def tearDown(self):
        self._home.cleanup()
        self._claude.cleanup()

    def write_jsonl(self, path, records):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")

    def main_session(self, records):
        self.write_jsonl(self.project / "sess-1.jsonl", records)

    def subagent(self, name, tool_use_id, records, model="haiku"):
        base = self.project / "sess-1" / "subagents"
        self.write_jsonl(base / f"{name}.jsonl", records)
        (base / f"{name}.meta.json").write_text(json.dumps(
            {"agentType": "Explore", "model": model, "toolUseId": tool_use_id, "spawnDepth": 1}), encoding="utf-8")

    def decision(self, **fields):
        base = {"ts": IN_WINDOW.replace("Z", "+00:00"), "tool_name": "Agent", "subagent_type": "Explore",
                "task_type": "explain", "size_tokens": 10, "requested_model": None, "routed_tier": "haiku",
                "changed": True, "notostack_version": "0.9.4"}
        append_record(self.home, {**base, **fields})

    def ledger(self, models):
        document = Ledger(models={k: Usage(**v) for k, v in models.items()})
        (self.home / "ledger.json").write_text(dumps_ledger(document), encoding="utf-8")

    def report(self, days=7):
        return build_report(self.home, self.claude, NOW, days)


class UsageTests(ReportFixture):
    def test_rows_split_main_session_and_subagents_per_model(self):
        self.main_session([assistant("claude-opus-5-5", {"input_tokens": 1_000_000}, "m1")])
        self.subagent("agent-a", "toolu_A", [assistant("claude-haiku-5-5", USAGE_HAIKU, "h1")])
        rows = {(row.model, row.origin): row for row in self.report().usage}
        self.assertEqual(set(rows), {("claude-opus-5-5", "main"), ("claude-haiku-5-5", "subagent")})
        self.assertEqual(rows[("claude-opus-5-5", "main")].input, 1_000_000)
        self.assertAlmostEqual(rows[("claude-opus-5-5", "main")].cost_usd, 4.0)
        self.assertAlmostEqual(rows[("claude-haiku-5-5", "subagent")].cost_usd, 0.0002)

    def test_unknown_model_keeps_tokens_and_has_no_cost(self):
        self.main_session([assistant("mystery-9", USAGE_OPUS, "m1")])
        (row,) = self.report().usage
        self.assertEqual((row.output, row.cost_usd), (200, None))

    def test_window_excludes_older_and_untimed_responses(self):
        self.main_session([assistant("claude-opus-5-5", USAGE_OPUS, "m1", timestamp=OLD),
                           assistant("claude-opus-5-5", USAGE_OPUS, "m2")])
        report = self.report(days=7)
        self.assertEqual(sum(row.responses for row in report.usage), 1)
        self.assertEqual(report.transcripts.responses, 1)

    def test_longer_window_includes_older_responses(self):
        self.main_session([assistant("claude-opus-5-5", USAGE_OPUS, "m1", timestamp=OLD)])
        self.assertEqual(self.report(days=7).usage, ())
        self.assertEqual(sum(row.responses for row in self.report(days=60).usage), 1)

    def test_transcript_stats_are_reported(self):
        self.main_session([assistant("claude-opus-5-5", USAGE_OPUS, "m1"),
                           assistant("claude-opus-5-5", USAGE_OPUS, "m1")])
        stats = self.report().transcripts
        self.assertEqual((stats.files, stats.responses, stats.duplicates), (1, 1, 1))


class DecisionTests(ReportFixture):
    def test_changed_decision_is_joined_to_its_subagent_with_counterfactual(self):
        self.subagent("agent-a", "toolu_A", [assistant("claude-haiku-5-5", USAGE_HAIKU, "h1")])
        self.decision(requested_model="opus", routed_tier="haiku", changed=True, tool_use_id="toolu_A")
        (row,) = self.report().decisions
        self.assertEqual((row.pair, row.changed, row.unchanged, row.matched), ("opus -> haiku", 1, 0, 1))
        self.assertAlmostEqual(row.actual_cost_usd, 0.0002)
        # "opus" is claude-opus-5-5 (input 4, output 20 per million): 1000 * 4 + 200 * 20
        self.assertAlmostEqual(row.counterfactual_cost_usd, 0.008)
        self.assertAlmostEqual(row.difference_usd, 0.0078)
        self.assertEqual(row.tokens, 1200)

    def test_a_decision_without_the_changed_field_counts_as_unchanged(self):
        append_record(self.home, {"ts": IN_WINDOW.replace("Z", "+00:00"), "requested_model": "haiku",
                                  "routed_tier": "haiku"})
        (row,) = self.report().decisions
        self.assertEqual((row.changed, row.unchanged), (0, 1))

    def test_unchanged_decisions_are_counted_per_pair(self):
        self.decision(requested_model="haiku", routed_tier="haiku", changed=False, tool_use_id="toolu_Z")
        self.decision(requested_model="haiku", routed_tier="haiku", changed=False, tool_use_id="toolu_Y")
        (row,) = self.report().decisions
        self.assertEqual((row.pair, row.changed, row.unchanged, row.matched), ("haiku -> haiku", 0, 2, 0))
        self.assertIsNone(row.actual_cost_usd)
        self.assertIsNone(row.difference_usd)

    def test_changed_decision_without_a_requested_model_has_no_counterfactual(self):
        self.subagent("agent-a", "toolu_A", [assistant("claude-haiku-5-5", USAGE_HAIKU, "h1")])
        self.decision(requested_model=None, routed_tier="haiku", changed=True, tool_use_id="toolu_A")
        (row,) = self.report().decisions
        self.assertEqual(row.pair, "none -> haiku")
        self.assertIsNone(row.counterfactual_cost_usd)
        self.assertIsNone(row.difference_usd)
        self.assertAlmostEqual(row.actual_cost_usd, 0.0002)

    def test_changed_decision_with_no_transcript_is_unmatched(self):
        self.decision(requested_model="opus", routed_tier="haiku", changed=True, tool_use_id="toolu_gone")
        (row,) = self.report().decisions
        self.assertEqual((row.changed, row.matched), (1, 0))
        self.assertIsNone(row.actual_cost_usd)

    def test_decisions_outside_the_window_are_ignored(self):
        self.decision(requested_model="opus", routed_tier="haiku", changed=True, tool_use_id="x",
                      ts="2026-12-01T00:00:00+00:00")
        self.assertEqual(self.report().decisions, ())
        self.assertEqual(self.report().hook_log.records, 0)

    def test_hook_log_stats_count_bad_lines(self):
        self.decision(requested_model="opus", routed_tier="haiku", changed=True, tool_use_id="x")
        (self.home / "hook_log.jsonl").write_text(
            (self.home / "hook_log.jsonl").read_text(encoding="utf-8") + "garbage\n", encoding="utf-8")
        stats = self.report().hook_log
        self.assertEqual((stats.records, stats.skipped_lines), (1, 1))


class LedgerTests(ReportFixture):
    def test_rows_group_by_tier_and_keep_only_recently_updated_entries(self):
        self.ledger({
            "haiku": {"requests": 3, "tokens": 300, "cost_usd": 0.5, "updated_at": NOW - 10},
            "opus": {"requests": 1, "tokens": 50, "cost_usd": 2.0, "updated_at": NOW - 10},
            "mystery": {"requests": 2, "tokens": 9, "cost_usd": 0.0, "updated_at": NOW - 10},
            "sonnet": {"requests": 9, "tokens": 9, "cost_usd": 1.0, "updated_at": NOW - 30 * DAY},
        })
        rows = {row.tier: row for row in self.report().ledger}
        self.assertEqual(set(rows), {"haiku", "opus", "unknown"})
        self.assertEqual((rows["haiku"].calls, rows["haiku"].tokens, rows["haiku"].cost_usd), (3, 300, 0.5))
        self.assertEqual(rows["unknown"].calls, 2)

    def test_corrupt_ledger_is_a_warning_not_a_failure(self):
        (self.home / "ledger.json").write_text("{", encoding="utf-8")
        report = self.report()
        self.assertEqual(report.ledger, ())
        self.assertEqual(len(report.ledger_warnings), 1)

    def test_newer_ledger_schema_is_an_error(self):
        from notostack.ledger import LedgerTooNew  # noqa: PLC0415 - only for the assertion
        (self.home / "ledger.json").write_text(json.dumps({"schema_version": 99, "models": {}}), encoding="utf-8")
        with self.assertRaises(LedgerTooNew):
            self.report()


class ReadOnlyTests(ReportFixture):
    def test_report_writes_nothing_to_either_directory(self):
        self.main_session([assistant("claude-opus-5-5", USAGE_OPUS, "m1")])
        self.decision(requested_model="opus", routed_tier="haiku", changed=True, tool_use_id="x")
        self.ledger({"haiku": {"requests": 1, "tokens": 1, "cost_usd": 0.0, "updated_at": NOW}})

        def snapshot(root):
            return sorted((str(p.relative_to(root)), p.read_bytes()) for p in root.rglob("*") if p.is_file())

        before = (snapshot(self.home), snapshot(self.claude))
        self.report()
        self.report(days=30)
        self.assertEqual((snapshot(self.home), snapshot(self.claude)), before)

    def test_notes_explain_the_estimates(self):
        notes = " ".join(self.report().notes)
        self.assertIn("estimate", notes)
        self.assertIn("ledger", notes)


class ReportCliTests(ReportFixture):
    def run_cli(self, *argv):
        context = Context(
            is_tty=lambda: False, ask=input, registry=lambda: (), environment=None,
            clock=None, home=lambda: self.home, epoch=lambda: NOW, claude_dir=lambda: self.claude,
        )
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["report", *argv], context)
        return code, out.getvalue(), err.getvalue()

    def test_text_output_has_the_sections(self):
        self.main_session([assistant("claude-opus-5-5", USAGE_OPUS, "m1")])
        code, out, _ = self.run_cli("--days", "7")
        self.assertEqual(code, 0)
        for heading in ("Claude Code usage", "Hook decisions", "notostack ledger"):
            self.assertIn(heading, out)

    def test_json_output_is_one_object_with_null_for_unknown_cost(self):
        self.main_session([assistant("mystery-9", USAGE_OPUS, "m1")])
        code, out, _ = self.run_cli("--json", "--claude-dir", str(self.claude))
        document = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(sorted(document), sorted(["days", "since", "until", "transcripts", "usage", "decisions",
                                                    "hook_log", "ledger", "ledger_warnings", "notes"]))
        self.assertIsNone(document["usage"][0]["cost_usd"])
        self.assertEqual(document["days"], 7)

    def test_zero_or_non_numeric_days_is_a_usage_error(self):
        for value in ("0", "soon"):
            with self.subTest(value=value), self.assertRaises(SystemExit) as raised:
                self.run_cli("--days", value)
            self.assertEqual(raised.exception.code, 2)

    def test_newer_ledger_is_reported_on_stderr_with_exit_one(self):
        (self.home / "ledger.json").write_text(json.dumps({"schema_version": 99, "models": {}}), encoding="utf-8")
        code, out, err = self.run_cli()
        self.assertEqual((code, out), (1, ""))
        self.assertIn("schema_version 99", err)


class ReportRenderTests(ReportFixture):
    def full_text(self):
        self.subagent("agent-a", "toolu_A", [assistant("claude-haiku-5-5", USAGE_HAIKU, "h1")])
        self.main_session([assistant("claude-opus-5-5", USAGE_OPUS, "m1")])
        self.decision(requested_model="opus", routed_tier="haiku", changed=True, tool_use_id="toolu_A")
        self.decision(requested_model="opus", routed_tier="haiku", changed=True, tool_use_id="toolu_none")
        self.decision(requested_model=None, routed_tier="sonnet", changed=False, tool_use_id="t9")
        self.ledger({"haiku": {"requests": 3, "tokens": 300, "cost_usd": 0.5, "updated_at": NOW}})
        return render_text(self.report())

    def test_text_shows_tables_unknown_costs_and_estimates(self):
        text = self.full_text()
        self.assertIn("opus -> haiku", text)
        self.assertIn("none -> sonnet", text)
        self.assertIn("0.0078", text)  # the estimated difference
        self.assertIn("unknown", text)  # the unmatched changed decision has no cost
        self.assertIn("claude-opus-5-5", text)
        self.assertIn("Notes:", text)

    def test_text_says_when_a_section_is_empty(self):
        text = render_text(self.report())
        self.assertIn("no responses in the window", text)
        self.assertIn("no subagent decisions in the window", text)
        self.assertIn("no ledger entries updated in the window", text)

    def test_text_reports_ledger_warnings(self):
        (self.home / "ledger.json").write_text("{", encoding="utf-8")
        self.assertIn("warning: ledger", render_text(self.report()))

    def test_json_rounds_costs_and_keeps_nulls(self):
        self.subagent("agent-a", "toolu_A", [assistant("claude-haiku-5-5", USAGE_HAIKU, "h1")])
        self.decision(requested_model="opus", routed_tier="haiku", changed=True, tool_use_id="toolu_A")
        document = json.loads(render_json(self.report()))
        (row,) = document["decisions"]
        self.assertEqual(row["actual_cost_usd"], 0.0002)
        self.assertEqual(row["difference_usd"], 0.0078)
        self.assertEqual(document["ledger"], [])
