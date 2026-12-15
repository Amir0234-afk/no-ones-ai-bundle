import json
import tempfile
import unittest
from pathlib import Path

from notostack.manifest import read_manifest
from notostack.markers import BlockError
from notostack.shared_rules import TARGETS, SharedRulesError, install, render, uninstall

USER_TEXT = b"# My rules\r\n\r\nBe brief.\r\n"


class RenderTests(unittest.TestCase):
    def test_generated_from_rules_json(self):
        with tempfile.TemporaryDirectory() as home:
            text = render(Path(home))
            self.assertTrue(text.startswith("## Model routing (notostack)\n"))
            self.assertIn("Tiers, cheapest first: local, free, haiku, sonnet, opus.", text)
            self.assertIn("- edit: up to 4000 tokens local, up to 32000 tokens free, larger haiku", text)
            self.assertIn("- trivial: any size local", text)
            self.assertIn("Explore: explain; Plan: design;", text)
            self.assertIn("any other: edit.", text)
            self.assertFalse(text.endswith("\n"))
            Path(home, "rules.json").write_text(json.dumps({
                "rules": [{"id": "t", "task_type": "trivial", "min_tier": "haiku"}], "subagents": {"*": "trivial"}
            }))
            text = render(Path(home))
            self.assertIn("- trivial: any size haiku", text)
            self.assertIn("- design: \n", text)  # a task type without rules lists nothing

    def test_run_is_suggested_only_for_tiers_the_catalog_can_serve(self):
        claude = {"id": "haiku", "tier": "haiku", "provider": "anthropic"}
        local = {"id": "q", "tier": "local", "provider": "ollama"}
        free = {"id": "f", "tier": "free", "provider": "litellm"}
        with tempfile.TemporaryDirectory() as home:
            self.assertNotIn("notostack run", render(Path(home)), "the shipped catalog has only Claude models")
            expected = {
                "local": ((local, claude), "minimum tier is local,", "to a local model"),
                "free": ((free, claude), "minimum tier is local or free,", "to a free model"),
                "both": ((local, free), "minimum tier is local or free,", "to a local or free model"),
            }
            for name, (models, tasks, target) in expected.items():
                with self.subTest(name):
                    Path(home, "models.json").write_text(json.dumps(models))
                    text = " ".join(render(Path(home)).split())
                    self.assertIn("notostack run --task-type", text)
                    self.assertIn(tasks, text)
                    self.assertIn(target, text)
            Path(home, "models.json").write_text(json.dumps([claude]))
            Path(home, "shared_rules.md").write_text("[$run_advice]\n")
            self.assertEqual(render(Path(home)), "[]")

    def test_template_override_and_bad_placeholders(self):
        with tempfile.TemporaryDirectory() as home:
            Path(home, "shared_rules.md").write_text("Tiers: $tiers\n")
            self.assertEqual(render(Path(home)), "Tiers: local, free, haiku, sonnet, opus")
            for template in ("$unknown", "cost: $", "${tiers"):
                with self.subTest(template=template):
                    Path(home, "shared_rules.md").write_text(template)
                    with self.assertRaisesRegex(SharedRulesError, "placeholder"):
                        render(Path(home))

    def test_one_target_from_sot(self):
        self.assertEqual(list(TARGETS), ["claude-code"])
        self.assertEqual((TARGETS["claude-code"].filename, TARGETS["claude-code"].block_id), ("CLAUDE.md", "routing"))


class InstallTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        root = Path(self._dir.name)
        self.home, self.claude = root / "home", root / "claude"
        self.home.mkdir()
        self.claude.mkdir()
        self.claude_md = self.claude / "CLAUDE.md"
        self.roots = {"claude-code": self.claude}

    def tearDown(self):
        self._dir.cleanup()

    def test_round_trip_is_byte_identical_and_idempotent(self):
        for original in (USER_TEXT, b"# No final newline", b"# Unix\n\ntext\n"):
            with self.subTest(original=original):
                self.claude_md.write_bytes(original)
                install(self.home, self.roots)
                once = self.claude_md.read_bytes()
                install(self.home, self.roots)
                self.assertEqual(self.claude_md.read_bytes(), once)
                self.assertEqual(once.count(b"<!-- notostack:begin routing -->"), 1)
                self.assertIn(render(self.home).splitlines()[0].encode(), once)
                self.assertEqual(len(read_manifest(self.home).blocks), 1)
                uninstall(self.home)
                self.assertEqual(self.claude_md.read_bytes(), original)
                self.assertEqual(read_manifest(self.home).blocks, ())

    def test_rules_change_refreshes_the_copy(self):
        install(self.home, self.roots)
        (self.home / "shared_rules.md").write_text("v2 $tiers\n")
        install(self.home, self.roots)
        self.assertIn("v2 local, free", self.claude_md.read_text())
        self.assertNotIn("Model routing", self.claude_md.read_text())

    def test_created_file_is_removed(self):
        install(self.home, self.roots)
        self.assertTrue(read_manifest(self.home).blocks[0].created_file)
        install(self.home, self.roots)
        self.assertTrue(read_manifest(self.home).blocks[0].created_file)
        uninstall(self.home)
        self.assertEqual(list(self.claude.iterdir()), [])

    def test_user_text_added_later_is_kept(self):
        install(self.home, self.roots)
        self.claude_md.write_text(self.claude_md.read_text() + "\nmine\n")
        uninstall(self.home)
        self.assertEqual(self.claude_md.read_text(), "\nmine\n")

    def test_refusals_write_nothing(self):
        self.claude_md.write_text("<!-- notostack:begin routing -->\n")
        with self.assertRaises(BlockError):
            install(self.home, self.roots)
        self.assertFalse((self.home / "manifest.json").exists())
        with self.assertRaisesRegex(SharedRulesError, "is the claude-code target installed"):
            install(self.home, {"claude-code": self.claude / "missing"})

    def test_uninstall_when_the_file_is_gone(self):
        install(self.home, self.roots)
        self.claude_md.unlink()
        uninstall(self.home)
        self.assertEqual(read_manifest(self.home).blocks, ())


if __name__ == "__main__":
    unittest.main()
