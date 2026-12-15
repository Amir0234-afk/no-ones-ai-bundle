import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone

from notostack.cli import Context, main
from notostack.manifest import read_manifest
from notostack.secretstore import (
    FILE_BACKEND,
    PASSPHRASE_ENV,
    SECRETS_FILENAME,
    SERVICE,
    SecretsError,
    SecretStore,
    backend_id,
    check_name,
    default_passphrase,
    delete_secret,
    get_secret,
    list_secrets,
    open_file_backend,
    open_store,
    select_backend,
    set_secret,
)

VALUE = "sk-test-value-0123456789"


class FakeBackend:
    priority = 5

    def __init__(self):
        self.data = {}

    def get_password(self, service, username):
        return self.data.get((service, username))

    def set_password(self, service, username, password):
        self.data[(service, username)] = password

    def delete_password(self, service, username):
        del self.data[(service, username)]


def backend_class(module, name="Keyring", priority=5):
    return type(name, (FakeBackend,), {"__module__": module, "priority": priority})


def fake_keyring_modules(backends, cryptfile_class=None):
    """sys.modules entries standing in for keyring (and keyrings.cryptfile when given)."""
    backend_module = types.ModuleType("keyring.backend")
    backend_module.get_all_keyring = lambda: backends
    modules = {"keyring": types.ModuleType("keyring"), "keyring.backend": backend_module}
    if cryptfile_class is not None:
        cryptfile = types.ModuleType("keyrings.cryptfile.cryptfile")
        cryptfile.CryptFileKeyring = cryptfile_class
        modules.update({
            "keyrings": types.ModuleType("keyrings"),
            "keyrings.cryptfile": types.ModuleType("keyrings.cryptfile"),
            "keyrings.cryptfile.cryptfile": cryptfile,
        })
    return modules


class FakeCryptFile(FakeBackend):
    """Mimics CryptFileKeyring: file_path set on the instance, keyring_key unlocks or raises ValueError."""

    good = "right"

    @property
    def keyring_key(self):
        return None

    @keyring_key.setter
    def keyring_key(self, key):
        if Path(self.file_path).exists() and key != self.good:
            raise ValueError("MAC check failed")
        Path(self.file_path).write_text("check", encoding="utf-8")


FakeCryptFile.__module__ = "keyrings.cryptfile.cryptfile"
FakeCryptFile.__qualname__ = "CryptFileKeyring"


class StoreTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.home = Path(self._dir.name)
        self.store = SecretStore(self.home, FakeBackend())

    def tearDown(self):
        self._dir.cleanup()

    def test_set_get_list_delete_round_trip(self):
        set_secret(self.store, "openrouter", VALUE)
        self.assertEqual(get_secret(self.store, "openrouter"), VALUE)
        self.assertEqual([(e.name, e.backend) for e in list_secrets(self.home)],
                         [("openrouter", backend_id(self.store.backend))])
        self.assertTrue(delete_secret(self.store, "openrouter"))
        self.assertIsNone(get_secret(self.store, "openrouter"))
        self.assertEqual(list_secrets(self.home), ())
        self.assertFalse(delete_secret(self.store, "openrouter"))

    def test_manifest_holds_names_never_values(self):
        set_secret(self.store, "groq", VALUE)
        text = (self.home / "manifest.json").read_text(encoding="utf-8")
        self.assertNotIn(VALUE, text)
        self.assertEqual(json.loads(text)["secrets"], [{"name": "groq", "backend": backend_id(self.store.backend)}])
        self.assertEqual(self.store.backend.data[(SERVICE, "groq")], VALUE)

    def test_overwrite_keeps_one_manifest_entry(self):
        set_secret(self.store, "groq", "a")
        set_secret(self.store, "groq", "b")
        self.assertEqual(len(read_manifest(self.home).secrets), 1)
        self.assertEqual(get_secret(self.store, "groq"), "b")

    def test_rejects_bad_names_and_empty_value(self):
        for name in ("", "UPPER", "has_underscore", "-lead", "a" * 65, "sp ace"):
            with self.subTest(name=name), self.assertRaises(SecretsError):
                check_name(name)
        with self.assertRaises(SecretsError):
            set_secret(self.store, "groq", "")
        self.assertFalse((self.home / "manifest.json").exists())

    def test_backend_errors_hide_the_message(self):
        class Leaky(FakeBackend):
            def set_password(self, service, username, password):
                raise RuntimeError(f"cannot store {password}")

        with self.assertRaises(SecretsError) as caught:
            set_secret(SecretStore(self.home, Leaky()), "groq", VALUE)
        self.assertNotIn(VALUE, str(caught.exception))
        self.assertIn("RuntimeError", str(caught.exception))
        self.assertIsNone(caught.exception.__cause__)
        self.assertEqual(list_secrets(self.home), ())

    def test_delete_refuses_a_different_backend(self):
        set_secret(self.store, "groq", VALUE)
        other = SecretStore(self.home, backend_class("keyring.backends.macOS")())
        with self.assertRaises(SecretsError):
            delete_secret(other, "groq")
        self.assertEqual(len(list_secrets(self.home)), 1)

    def test_delete_when_backend_already_lost_it(self):
        set_secret(self.store, "groq", VALUE)
        self.store.backend.data.clear()
        self.assertTrue(delete_secret(self.store, "groq"))

    def test_last_file_secret_removes_the_file(self):
        store = SecretStore(self.home, FakeCryptFile())
        (self.home / SECRETS_FILENAME).write_text("check", encoding="utf-8")
        self.assertEqual(backend_id(store.backend), FILE_BACKEND)
        set_secret(store, "a", "1")
        set_secret(store, "b", "2")
        delete_secret(store, "a")
        self.assertTrue((self.home / SECRETS_FILENAME).exists())
        delete_secret(store, "b")
        self.assertFalse((self.home / SECRETS_FILENAME).exists())


class SelectionTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.home = Path(self._dir.name)

    def tearDown(self):
        self._dir.cleanup()

    def select(self, backends, passphrase=lambda is_new: "right"):
        with mock.patch.dict(sys.modules, fake_keyring_modules(backends, FakeCryptFile)):
            return select_backend(self.home, passphrase)

    def test_picks_highest_priority_native_backend(self):
        low = backend_class("keyring.backends.kwallet", "DBusKeyring", 1)()
        high = backend_class("keyring.backends.SecretService", "Keyring", 5)()
        self.assertIs(self.select([low, high]), high)

    def test_never_picks_plaintext_fail_null_or_chainer(self):
        others = [
            backend_class("keyrings.cryptfile.file", "PlaintextKeyring", 9)(),
            backend_class("keyrings.alt.file", "PlaintextKeyring", 9)(),
            backend_class("keyring.backends.fail")(),
            backend_class("keyring.backends.null")(),
            backend_class("keyring.backends.chainer", "ChainerBackend", 10)(),
            backend_class("keyring.backends.SecretService", "Keyring", 0)(),
        ]
        chosen = self.select(others)
        self.assertEqual(backend_id(chosen), FILE_BACKEND)
        self.assertEqual(chosen.file_path, str(self.home / SECRETS_FILENAME))

    def test_file_backend_new_then_wrong_passphrase(self):
        seen = []
        self.select([], lambda is_new: seen.append(is_new) or "right")
        self.select([], lambda is_new: seen.append(is_new) or "right")
        self.assertEqual(seen, [True, False])
        with self.assertRaises(SecretsError) as caught:
            self.select([], lambda is_new: "wrong")
        self.assertIn("wrong passphrase", str(caught.exception))

    def test_missing_extra_gives_install_hint(self):
        with mock.patch.dict(sys.modules, {"keyring": None, "keyring.backend": None}):
            with self.assertRaises(SecretsError) as caught:
                open_store(self.home, lambda is_new: "x")
        self.assertIn("notostack[secrets]", str(caught.exception))
        with mock.patch.dict(sys.modules, {"keyrings": None, "keyrings.cryptfile": None,
                                           "keyrings.cryptfile.cryptfile": None}):
            with self.assertRaises(SecretsError):
                open_file_backend(self.home, lambda is_new: "x")

    def test_importing_notostack_does_not_import_keyring(self):
        code = "import sys, notostack.cli, notostack.secretstore; print('keyring' in sys.modules)"
        result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.strip(), "False")


class PassphraseTests(unittest.TestCase):
    def test_env_wins(self):
        self.assertEqual(default_passphrase({PASSPHRASE_ENV: "p"}, lambda: False)(True), "p")

    def test_non_tty_without_env_fails(self):
        with self.assertRaises(SecretsError):
            default_passphrase({}, lambda: False)(False)

    def test_prompt_confirms_only_for_a_new_file(self):
        answers = iter(["p", "p", "p"])
        passphrase = default_passphrase({}, lambda: True, lambda prompt: next(answers))
        self.assertEqual((passphrase(True), passphrase(False)), ("p", "p"))
        mismatch = iter(["p", "q"])
        with self.assertRaises(SecretsError):
            default_passphrase({}, lambda: True, lambda prompt: next(mismatch))(True)
        with self.assertRaises(SecretsError):
            default_passphrase({}, lambda: True, lambda prompt: "")(False)


def has_cryptfile():
    try:
        return importlib.util.find_spec("keyrings.cryptfile") is not None
    except ModuleNotFoundError:
        return False


@unittest.skipUnless(has_cryptfile(), "optional extra notostack[secrets] not installed")
class RealCryptFileTests(unittest.TestCase):
    """Runs the real keyrings.cryptfile against a temp home. Never touches the OS keychain."""

    def test_round_trip_wrong_passphrase_and_no_plaintext(self):
        with tempfile.TemporaryDirectory() as home:
            home = Path(home)
            store = SecretStore(home, open_file_backend(home, lambda is_new: "correct horse"))
            set_secret(store, "openrouter", VALUE)
            data = (home / SECRETS_FILENAME).read_bytes()
            if os.name != "nt":
                self.assertEqual((home / SECRETS_FILENAME).stat().st_mode & 0o777, 0o600)
            self.assertNotIn(VALUE.encode(), data)
            reopened = SecretStore(home, open_file_backend(home, lambda is_new: "correct horse"))
            self.assertEqual(get_secret(reopened, "openrouter"), VALUE)
            with self.assertRaises(SecretsError):
                open_file_backend(home, lambda is_new: "wrong")
            self.assertTrue(delete_secret(reopened, "openrouter"))
            self.assertFalse((home / SECRETS_FILENAME).exists())


class SecretCommandTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.home = Path(self._dir.name)
        self.backend = FakeBackend()

    def tearDown(self):
        self._dir.cleanup()

    def run_cli(self, argv, tty=False, stdin="", store=None):
        def open_store_fake(home):
            if isinstance(store, Exception):
                raise store
            return SecretStore(home, self.backend)

        context = Context(
            is_tty=lambda: tty, ask=input, registry=lambda: (), environment=lambda t: None,
            clock=lambda: datetime.now(timezone.utc), home=lambda: self.home,
            secret_store=open_store_fake, read_secret=lambda prompt: VALUE,
        )
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), mock.patch("sys.stdin", io.StringIO(stdin)):
            try:
                code = main(argv, context)
            except SystemExit as exc:
                code = exc.code
        self.assertNotIn(VALUE, out.getvalue() + err.getvalue())
        return code, out.getvalue(), err.getvalue()

    def test_set_from_tty_and_stdin_list_delete(self):
        self.assertEqual(self.run_cli(["secret", "set", "groq"], tty=True)[:2], (0, "stored groq\n"))
        self.assertEqual(self.run_cli(["secret", "set", "openrouter"], stdin=VALUE + "\r\n")[0], 0)
        self.assertEqual(self.backend.data[(SERVICE, "openrouter")], VALUE)
        code, out, _ = self.run_cli(["secret", "list"])
        self.assertEqual((code, [line.split("\t")[0] for line in out.splitlines()]), (0, ["groq", "openrouter"]))
        code, out, _ = self.run_cli(["secret", "list", "--json"])
        self.assertEqual([e["name"] for e in json.loads(out)], ["groq", "openrouter"])
        self.assertEqual(self.run_cli(["secret", "delete", "groq"])[:2], (0, "deleted groq\n"))
        self.assertEqual(self.run_cli(["secret", "delete", "groq"])[0], 1)

    def test_usage_and_runtime_errors(self):
        self.assertEqual(self.run_cli(["secret", "set", "Bad_Name"])[0], 2)
        self.assertEqual(self.run_cli(["secret", "set", "groq"], stdin="\n")[0], 2)
        code, _, err = self.run_cli(["secret", "set", "groq"], stdin=VALUE, store=SecretsError("no keychain"))
        self.assertEqual((code, err), (1, "error: no keychain\n"))
        self.assertEqual(self.run_cli(["secret", "list"])[1], "")


if __name__ == "__main__":
    unittest.main()
