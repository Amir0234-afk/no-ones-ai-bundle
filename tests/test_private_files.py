"""File modes of what notostack writes in its home: owner-only on POSIX. Windows has no such modes."""

import os
import stat
import tempfile
import unittest
from pathlib import Path

from helpers_routing import limits, model
from notostack.hook_log import LOG_FILENAME, append_record
from notostack.ledger import record
from notostack.manifest import update_manifest

POSIX_ONLY = unittest.skipIf(os.name == "nt", "Windows has no POSIX file modes; chmod there only sets read-only")
CATALOG = (model("m", "free", limits=limits(requests=100, window=60)),)


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


@POSIX_ONLY
class PrivateFileTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / ".notostack"

    def test_a_new_hook_log_is_owner_only(self):
        self.home.mkdir()
        append_record(self.home, {"n": 1})
        self.assertEqual(mode(self.home / LOG_FILENAME), 0o600)

    def test_a_broader_hook_log_is_tightened_on_the_next_write(self):
        self.home.mkdir()
        log = self.home / LOG_FILENAME
        log.write_text("{}\n", encoding="utf-8")
        log.chmod(0o644)
        append_record(self.home, {"n": 1})
        self.assertEqual(mode(log), 0o600)
        self.assertEqual(log.read_text(encoding="utf-8").count("\n"), 2)

    def test_the_hook_log_never_creates_the_home(self):
        with self.assertRaises(FileNotFoundError):
            append_record(self.home, {"n": 1})
        self.assertFalse(self.home.exists())

    def test_a_home_created_by_notostack_is_owner_only(self):
        record(self.home / "ledger.json", CATALOG, "m", 1, 2, 5.0)
        self.assertEqual(mode(self.home), 0o700)

    def test_an_existing_home_keeps_its_mode(self):
        self.home.mkdir()
        self.home.chmod(0o755)
        record(self.home / "ledger.json", CATALOG, "m", 1, 2, 5.0)
        self.assertEqual(mode(self.home), 0o755)

    def test_ledger_and_manifest_are_owner_only(self):
        # Both are written through a mkstemp file, which is 0600, and renamed into place.
        record(self.home / "ledger.json", CATALOG, "m", 1, 2, 5.0)
        update_manifest(self.home, lambda manifest: manifest)
        self.assertEqual(mode(self.home / "ledger.json"), 0o600)
        self.assertEqual(mode(self.home / "manifest.json"), 0o600)


if __name__ == "__main__":
    unittest.main()
