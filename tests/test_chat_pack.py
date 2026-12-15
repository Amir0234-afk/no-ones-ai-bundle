"""The chat pack is advice, not code. These tests keep it from drifting away from the rules."""

import re
import tempfile
import unittest
from pathlib import Path

from notostack.catalog import CLAUDE_TIERS, TASK_TYPES, load_models, load_rules
from notostack.ledger import EMPTY_LEDGER
from notostack.router import route

CHAT_DIR = Path(__file__).resolve().parents[1] / "chat"
SMALL_TOKENS, LARGE_TOKENS = 2_000, 100_000
ROW = re.compile(r"^\| (\w+) \| (Haiku|Sonnet|Opus) \| (Haiku|Sonnet|Opus) \|$", re.MULTILINE)


def plain(text):
    return " ".join(text.replace("`", "").lower().split())


class ChatPackTests(unittest.TestCase):
    def read(self, name):
        return (CHAT_DIR / name).read_text(encoding="utf-8")

    def test_both_files_ship(self):
        for name in ("README.md", "project-instructions.md"):
            with self.subTest(name):
                self.assertTrue(self.read(name).strip())

    def test_it_says_plainly_what_chat_cannot_do(self):
        text = plain(self.read("README.md"))
        for statement in ("cannot read claude.md", "cannot run local tools", "advisory"):
            with self.subTest(statement):
                self.assertIn(statement, text)
        self.assertIn("cannot switch models", plain(self.read("project-instructions.md")))

    def test_the_model_table_matches_the_router(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            claude = [model for model in load_models(home) if model.tier in CLAUDE_TIERS]
            rules = load_rules(home, lambda _: None)
            expected = {
                task: tuple(
                    route(task, size, claude, rules, EMPTY_LEDGER, 0.0, min_tier=CLAUDE_TIERS[0]).tier
                    for size in (SMALL_TOKENS, LARGE_TOKENS)
                )
                for task in TASK_TYPES
            }
        table = {task: (small.lower(), large.lower()) for task, small, large in ROW.findall(self.read("README.md"))}
        self.assertEqual(table, expected)

    def test_no_local_paths_or_secrets(self):
        for name in ("README.md", "project-instructions.md"):
            text = self.read(name)
            for bad in ("/" + "home" + "/", "/" + "Users" + "/", "C:" + "\\", "sk" + "-"):
                self.assertNotIn(bad, text, f"{name} contains {bad!r}")


if __name__ == "__main__":
    unittest.main()
