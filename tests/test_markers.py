import random
import tempfile
import unittest
from pathlib import Path

from notostack.markers import (
    HASH_STYLE,
    HTML_STYLE,
    BlockError,
    remove_block,
    remove_block_in_file,
    upsert_block,
    upsert_block_in_file,
)

BLOCK_ID = "example-tool"
PROPERTY_CASES = 300
SEED = 20261202
USER_LINE_CHARS = "abc XYZ#<>!-é\t"
BODY_LINE_CHARS = "abc XYZ-_=é"


def _random_user_text(rng: random.Random) -> str:
    lines = []
    for _ in range(rng.randint(0, 6)):
        content = "".join(rng.choice(USER_LINE_CHARS) for _ in range(rng.randint(0, 12)))
        lines.append(content + rng.choice(["\n", "\r\n"]))
    text = "".join(lines)
    if lines and rng.random() < 0.5:
        text = text[: len(text) - len(lines[-1]) + len(lines[-1].rstrip("\r\n"))]
    return text


def _random_body(rng: random.Random) -> str:
    return "\n".join(
        "".join(rng.choice(BODY_LINE_CHARS) for _ in range(rng.randint(0, 10)))
        for _ in range(rng.randint(0, 4))
    )


class InsertTests(unittest.TestCase):
    def test_insert_into_empty_text_creates_block(self):
        result = upsert_block("", BLOCK_ID, "line one\nline two\n")
        self.assertEqual(
            result,
            "# notostack:begin example-tool\nline one\nline two\n# notostack:end example-tool\n",
        )

    def test_insert_appends_after_user_content(self):
        result = upsert_block("user line\n", BLOCK_ID, "body\n")
        self.assertTrue(result.startswith("user line\n# notostack:begin"))

    def test_insert_into_file_without_final_newline_keeps_it_that_way(self):
        result = upsert_block("user line", BLOCK_ID, "body\n")
        self.assertTrue(result.startswith("user line\n# notostack:begin"))
        self.assertFalse(result.endswith("\n"))

    def test_crlf_file_gets_crlf_block(self):
        result = upsert_block("a\r\nb\r\n", BLOCK_ID, "body\n")
        self.assertEqual(result, "a\r\nb\r\n# notostack:begin example-tool\r\nbody\r\n# notostack:end example-tool\r\n")

    def test_html_style_markers(self):
        result = upsert_block("", BLOCK_ID, "body\n", HTML_STYLE)
        self.assertEqual(result, "<!-- notostack:begin example-tool -->\nbody\n<!-- notostack:end example-tool -->\n")


class UpdateAndRemoveTests(unittest.TestCase):
    def test_update_replaces_only_block_content_in_place(self):
        before = "top\n# notostack:begin example-tool\nold\n# notostack:end example-tool\nbottom\n"
        after = upsert_block(before, BLOCK_ID, "new\n")
        self.assertEqual(after, "top\n# notostack:begin example-tool\nnew\n# notostack:end example-tool\nbottom\n")

    def test_remove_deletes_block_and_nothing_else(self):
        before = "top\n# notostack:begin example-tool\nold\n# notostack:end example-tool\nbottom\n"
        self.assertEqual(remove_block(before, BLOCK_ID), "top\nbottom\n")

    def test_remove_when_absent_is_noop(self):
        self.assertEqual(remove_block("plain\n", BLOCK_ID), "plain\n")

    def test_remove_restores_file_without_final_newline(self):
        original = "user line"
        block = upsert_block(original, BLOCK_ID, "body\n")
        self.assertEqual(remove_block(block, BLOCK_ID), original)

    def test_empty_body_block(self):
        block = upsert_block("x\n", BLOCK_ID, "")
        self.assertEqual(block, "x\n# notostack:begin example-tool\n# notostack:end example-tool\n")
        self.assertEqual(remove_block(block, BLOCK_ID), "x\n")


class ValidationTests(unittest.TestCase):
    def test_rejects_body_containing_own_marker(self):
        with self.assertRaises(BlockError):
            upsert_block("", BLOCK_ID, "# notostack:end example-tool\n")

    def test_rejects_invalid_block_id(self):
        for bad in ("", "has space", "new\nline"):
            with self.subTest(block_id=bad), self.assertRaises(BlockError):
                upsert_block("", bad, "body\n")

    def test_rejects_begin_without_end(self):
        with self.assertRaises(BlockError):
            upsert_block("# notostack:begin example-tool\nx\n", BLOCK_ID, "body\n")

    def test_rejects_end_before_begin(self):
        text = "# notostack:end example-tool\n# notostack:begin example-tool\n"
        with self.assertRaises(BlockError):
            remove_block(text, BLOCK_ID)

    def test_rejects_duplicate_blocks(self):
        block = upsert_block("", BLOCK_ID, "body\n")
        with self.assertRaises(BlockError):
            upsert_block(block + block, BLOCK_ID, "body\n")

    def test_malformed_block_leaves_file_untouched_on_disk(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "env"
            path.write_bytes(b"KEEP=1\n# notostack:begin example-tool\n")
            with self.assertRaises(BlockError):
                upsert_block_in_file(path, BLOCK_ID, "body\n")
            self.assertEqual(path.read_bytes(), b"KEEP=1\n# notostack:begin example-tool\n")


class PropertyTests(unittest.TestCase):
    def test_insert_then_remove_restores_original_bytes(self):
        rng = random.Random(SEED)
        for _ in range(PROPERTY_CASES):
            original = _random_user_text(rng)
            block = upsert_block(original, BLOCK_ID, _random_body(rng), HASH_STYLE)
            self.assertEqual(remove_block(block, BLOCK_ID, HASH_STYLE), original, repr(original))

    def test_upsert_is_idempotent(self):
        rng = random.Random(SEED + 1)
        for _ in range(PROPERTY_CASES):
            original = _random_user_text(rng)
            body = _random_body(rng)
            once = upsert_block(original, BLOCK_ID, body)
            self.assertEqual(upsert_block(once, BLOCK_ID, body), once)

    def test_update_preserves_user_content_outside_block(self):
        rng = random.Random(SEED + 2)
        for _ in range(PROPERTY_CASES):
            original = _random_user_text(rng)
            first = upsert_block(original, BLOCK_ID, _random_body(rng))
            updated = upsert_block(first, BLOCK_ID, _random_body(rng))
            self.assertEqual(remove_block(updated, BLOCK_ID), original, repr(original))

    def test_removing_absent_block_is_identity(self):
        rng = random.Random(SEED + 3)
        for _ in range(PROPERTY_CASES):
            original = _random_user_text(rng)
            self.assertEqual(remove_block(original, BLOCK_ID), original)

    def test_block_content_round_trips(self):
        rng = random.Random(SEED + 4)
        for _ in range(PROPERTY_CASES):
            body = _random_body(rng)
            text = upsert_block(_random_user_text(rng), BLOCK_ID, body)
            self.assertEqual(
                upsert_block(text, BLOCK_ID, body),
                text,
                "rewriting the same body must not change the file",
            )


class FileTests(unittest.TestCase):
    def test_file_round_trip_is_byte_identical(self):
        original = b"# My rules\r\n\xc3\xa9t\xc3\xa9 line\r\n"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "CLAUDE.md"
            path.write_bytes(original)
            self.assertTrue(upsert_block_in_file(path, BLOCK_ID, "rules\n", HTML_STYLE))
            self.assertFalse(upsert_block_in_file(path, BLOCK_ID, "rules\n", HTML_STYLE))
            self.assertTrue(remove_block_in_file(path, BLOCK_ID, HTML_STYLE))
            self.assertEqual(path.read_bytes(), original)

    def test_remove_on_missing_file_creates_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "absent.env"
            self.assertFalse(remove_block_in_file(path, BLOCK_ID))
            self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
