import os
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path

from notostack.fileio import LOCK_POLL_SECONDS, LockTimeout, atomic_write_text, file_lock, replace_with_retry


class AtomicWriteTests(unittest.TestCase):
    def test_writes_and_leaves_only_target(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory, "ledger.json")
            atomic_write_text(target, "one\n")
            atomic_write_text(target, "two\n")
            self.assertEqual(target.read_text(encoding="utf-8"), "two\n")
            self.assertEqual(os.listdir(directory), ["ledger.json"])

    def test_failed_replace_keeps_original_and_leaves_no_partial_file(self):
        def failing(source, target):
            raise OSError("boom")

        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory, "ledger.json")
            target.write_text("original\n", encoding="utf-8")
            with self.assertRaises(OSError):
                atomic_write_text(target, "new\n", replace=failing)
            self.assertEqual(target.read_text(encoding="utf-8"), "original\n")
            self.assertEqual(os.listdir(directory), ["ledger.json"])

    def test_failed_write_to_new_file_leaves_nothing(self):
        def failing(source, target):
            raise OSError("boom")

        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(OSError):
                atomic_write_text(Path(directory, "ledger.json"), "new\n", replace=failing)
            self.assertEqual(os.listdir(directory), [])


class ReplaceRetryTests(unittest.TestCase):
    def _flaky(self, failures):
        calls = []

        def replace(source, target):
            calls.append(source)
            if len(calls) <= failures:
                raise PermissionError("in use")

        return replace, calls

    def test_retries_then_succeeds(self):
        replace, calls = self._flaky(5)
        sleeps = []
        replace_with_retry("a", Path("b"), replace, sleeps.append)
        self.assertEqual((len(calls), sleeps), (6, [0.02] * 5))

    def test_gives_up_after_five_retries(self):
        replace, calls = self._flaky(100)
        sleeps = []
        with self.assertRaises(PermissionError):
            replace_with_retry("a", Path("b"), replace, sleeps.append)
        self.assertEqual((len(calls), len(sleeps)), (6, 5))

    def test_other_errors_are_not_retried(self):
        calls = []

        def replace(source, target):
            calls.append(1)
            raise OSError("disk")

        with self.assertRaises(OSError):
            replace_with_retry("a", Path("b"), replace, lambda _: None)
        self.assertEqual(len(calls), 1)

    def test_atomic_write_uses_retry(self):
        calls = []

        def replace(source, target):
            calls.append(1)
            if len(calls) < 3:
                raise PermissionError("in use")
            os.replace(source, target)

        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory, "f.json")
            atomic_write_text(target, "x", replace=replace, sleep=lambda _: None)
            self.assertEqual(target.read_text(encoding="utf-8"), "x")
            self.assertEqual(os.listdir(directory), ["f.json"])


class LockTests(unittest.TestCase):
    def test_second_holder_times_out(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "x.lock")
            ticks = iter(range(0, 1000))
            with file_lock(path):
                with self.assertRaises(LockTimeout):
                    with file_lock(path, timeout=1, sleep=lambda _: None, monotonic=lambda: next(ticks)):
                        pass

    def test_waits_for_busy_lock_then_acquires(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "x.lock")
            holder = ExitStack()
            holder.enter_context(file_lock(path))
            sleeps = []

            def sleep(seconds):
                sleeps.append(seconds)
                if len(sleeps) == 3:
                    holder.close()

            acquired = False
            with file_lock(path, timeout=1, sleep=sleep, monotonic=lambda: 0.0):
                acquired = True
            holder.close()
            self.assertTrue(acquired)
            self.assertEqual(sleeps, [LOCK_POLL_SECONDS] * 3)

    def test_lock_is_released(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "x.lock")
            with file_lock(path):
                pass
            with file_lock(path, timeout=0.5):
                pass


if __name__ == "__main__":
    unittest.main()
