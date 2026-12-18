import json
import tempfile
import unittest
from pathlib import Path

from notostack import hook_log
from notostack.hook_log import LOG_FILENAME, MAX_LOG_BYTES, append_record, read_records


class AppendRecordTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.home = Path(self._dir.name)
        self.log = self.home / LOG_FILENAME

    def tearDown(self):
        self._dir.cleanup()

    def test_each_record_is_one_json_line_appended_in_order(self):
        append_record(self.home, {"n": 1})
        append_record(self.home, {"n": 2})
        lines = self.log.read_text(encoding="utf-8").splitlines()
        self.assertEqual([json.loads(line) for line in lines], [{"n": 1}, {"n": 2}])

    def test_rotates_before_appending_when_over_the_ceiling(self):
        self.log.write_bytes(b"x" * (MAX_LOG_BYTES + 1))
        (self.home / (LOG_FILENAME + ".1")).write_text("older rotation\n", encoding="utf-8")
        append_record(self.home, {"n": 3})
        self.assertEqual(json.loads(self.log.read_text(encoding="utf-8")), {"n": 3})
        self.assertEqual(len((self.home / (LOG_FILENAME + ".1")).read_bytes()), MAX_LOG_BYTES + 1)

    def test_does_not_rotate_at_exactly_the_ceiling(self):
        self.log.write_bytes(b"x" * MAX_LOG_BYTES)
        append_record(self.home, {"n": 4})
        self.assertFalse((self.home / (LOG_FILENAME + ".1")).exists())
        self.assertEqual(self.log.stat().st_size > MAX_LOG_BYTES, True)

    def test_ceiling_is_five_megabytes(self):
        self.assertEqual(hook_log.MAX_LOG_BYTES, 5 * 1024 * 1024)


class ReadRecordsTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.home = Path(self._dir.name)

    def tearDown(self):
        self._dir.cleanup()

    def test_missing_log_gives_no_records(self):
        self.assertEqual(read_records(self.home), ((), 0))

    def test_reads_rotated_file_first_and_counts_bad_lines(self):
        (self.home / (LOG_FILENAME + ".1")).write_text('{"n": 1}\nnot json\n', encoding="utf-8")
        (self.home / LOG_FILENAME).write_text('{"n": 2}\n[1, 2]\n\n', encoding="utf-8")
        records, skipped = read_records(self.home)
        self.assertEqual(records, ({"n": 1}, {"n": 2}))
        self.assertEqual(skipped, 2)  # the non-JSON line and the non-object line; blank lines are ignored
