import unittest
from pathlib import Path

from notostack.paths import manifest_path, notostack_home


class NotostackHomeTests(unittest.TestCase):
    def test_override_from_environment(self):
        self.assertEqual(notostack_home({"NOTOSTACK_HOME": "/srv/notostack"}), Path("/srv/notostack"))

    def test_default_is_dot_notostack_under_home(self):
        self.assertEqual(notostack_home({}), Path.home() / ".notostack")

    def test_empty_override_is_treated_as_unset(self):
        self.assertEqual(notostack_home({"NOTOSTACK_HOME": ""}), Path.home() / ".notostack")

    def test_manifest_lives_in_home(self):
        self.assertEqual(manifest_path({"NOTOSTACK_HOME": "/srv/notostack"}), Path("/srv/notostack/manifest.json"))
        self.assertEqual(manifest_path({}), Path.home() / ".notostack" / "manifest.json")

    def test_nothing_is_created(self):
        target = Path("/nonexistent-notostack-test-root/never-created")
        notostack_home({"NOTOSTACK_HOME": str(target)})
        self.assertFalse(target.exists())


if __name__ == "__main__":
    unittest.main()
