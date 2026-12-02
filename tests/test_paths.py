import unittest
from pathlib import Path

from tstack.paths import manifest_path, tstack_home


class TstackHomeTests(unittest.TestCase):
    def test_override_from_environment(self):
        self.assertEqual(tstack_home({"TSTACK_HOME": "/srv/tstack"}), Path("/srv/tstack"))

    def test_default_is_dot_tstack_under_home(self):
        self.assertEqual(tstack_home({}), Path.home() / ".tstack")

    def test_empty_override_is_treated_as_unset(self):
        self.assertEqual(tstack_home({"TSTACK_HOME": ""}), Path.home() / ".tstack")

    def test_manifest_lives_in_home(self):
        self.assertEqual(manifest_path({"TSTACK_HOME": "/srv/tstack"}), Path("/srv/tstack/manifest.json"))
        self.assertEqual(manifest_path({}), Path.home() / ".tstack" / "manifest.json")

    def test_nothing_is_created(self):
        target = Path("/nonexistent-tstack-test-root/never-created")
        tstack_home({"TSTACK_HOME": str(target)})
        self.assertFalse(target.exists())


if __name__ == "__main__":
    unittest.main()
