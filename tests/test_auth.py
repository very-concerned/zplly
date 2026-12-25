from __future__ import annotations

import stat
import tempfile
import unittest
from pathlib import Path

from zplly.auth import (
    ApiKeyRecord,
    ApiKeyStore,
    Scope,
    create_key_record,
    generate_api_key,
    hash_api_key,
    load_key_records,
    load_key_store,
    validate_key_name,
    write_key_records,
)
from zplly.errors import AuthConfigError


class AuthTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp_dir.cleanup)
        self.directory = Path(self._temp_dir.name)
        self.keys_path = self.directory / "api_keys.toml"

    def key_block(
        self,
        *,
        name: str = '"laptop"',
        hash_value: str | None = None,
        scopes: str = '["print", "read"]',
    ) -> str:
        if hash_value is None:
            hash_value = f'"{hash_api_key("test-token")}"'
        return f"[[keys]]\nname = {name}\nhash = {hash_value}\nscopes = {scopes}\n"

    def test_generate_and_hash_api_key(self) -> None:
        first = generate_api_key()
        second = generate_api_key()
        self.assertTrue(first.startswith("zplly_"))
        self.assertNotEqual(first, second)
        self.assertGreaterEqual(len(first), 40)

        hashed = hash_api_key(first)
        self.assertTrue(hashed.startswith("sha256$"))
        self.assertEqual(len(hashed), len("sha256$") + 64)
        self.assertEqual(hashed, hash_api_key(first))
        self.assertNotEqual(hashed, hash_api_key(second))
        self.assertNotIn(first, hashed)

    def test_store_authentication_and_admin_superset(self) -> None:
        records = [
            ApiKeyRecord("admin", hash_api_key("admin-token"), (Scope.ADMIN,)),
            ApiKeyRecord("printer", hash_api_key("print-token"), (Scope.PRINT,)),
            ApiKeyRecord("viewer", hash_api_key("read-token"), (Scope.READ,)),
        ]
        store = ApiKeyStore(records)
        self.assertEqual(len(store), 3)
        self.assertEqual(store.names, ("admin", "printer", "viewer"))

        admin = store.authenticate("admin-token")
        assert admin is not None
        self.assertEqual(admin.name, "admin")
        self.assertTrue(admin.allows(Scope.ADMIN))
        self.assertTrue(admin.allows(Scope.PRINT))
        self.assertTrue(admin.allows(Scope.READ))

        printer = store.authenticate("print-token")
        assert printer is not None
        self.assertEqual(printer.name, "printer")
        self.assertTrue(printer.allows(Scope.PRINT))
        self.assertFalse(printer.allows(Scope.READ))
        self.assertFalse(printer.allows(Scope.ADMIN))

        viewer = store.authenticate("read-token")
        assert viewer is not None
        self.assertTrue(viewer.allows(Scope.READ))
        self.assertFalse(viewer.allows(Scope.PRINT))
        self.assertFalse(viewer.allows(Scope.ADMIN))

        self.assertIsNone(store.authenticate("wrong-token"))
        self.assertIsNone(store.authenticate(""))
        self.assertIsNone(ApiKeyStore().authenticate("admin-token"))

    def test_create_key_record(self) -> None:
        record, token = create_key_record(
            "laptop",
            [Scope.PRINT, Scope.READ, Scope.PRINT],
        )
        self.assertEqual(record.name, "laptop")
        self.assertEqual(record.scopes, (Scope.PRINT, Scope.READ))
        self.assertEqual(record.key_hash, hash_api_key(token))
        self.assertNotIn(token, record.key_hash)

        with self.assertRaises(ValueError):
            create_key_record("laptop", [])
        for invalid_name in ["", "-bad", "has space", "a/b", "a" * 65]:
            with self.subTest(name=invalid_name), self.assertRaises(ValueError):
                validate_key_name(invalid_name)
        self.assertEqual(validate_key_name("a" * 64), "a" * 64)

    def test_write_and_load_round_trip(self) -> None:
        first, first_token = create_key_record("laptop", [Scope.PRINT, Scope.READ])
        second, second_token = create_key_record("admin", [Scope.ADMIN])
        write_key_records(self.keys_path, [first, second])

        mode = stat.S_IMODE(self.keys_path.stat().st_mode)
        self.assertEqual(mode, 0o600)
        content = self.keys_path.read_text(encoding="utf-8")
        self.assertNotIn(first_token, content)
        self.assertNotIn(second_token, content)
        self.assertIn(first.key_hash, content)

        records = load_key_records(self.keys_path)
        self.assertEqual(records, (first, second))
        store = load_key_store(self.keys_path)
        identity = store.authenticate(first_token)
        assert identity is not None
        self.assertEqual(identity.name, "laptop")
        self.assertTrue(identity.allows(Scope.PRINT))
        self.assertFalse(identity.allows(Scope.ADMIN))

    def test_write_empty_records(self) -> None:
        write_key_records(self.keys_path, [])
        self.assertEqual(load_key_records(self.keys_path), ())
        self.assertEqual(stat.S_IMODE(self.keys_path.stat().st_mode), 0o600)

    def test_missing_file(self) -> None:
        with self.assertRaises(AuthConfigError) as caught:
            load_key_records(self.keys_path)
        self.assertIn(str(self.keys_path), str(caught.exception))
        self.assertIn("apikey create", str(caught.exception))
        self.assertEqual(load_key_records(self.keys_path, missing_ok=True), ())

    def test_invalid_key_files_are_rejected(self) -> None:
        cases: list[tuple[str, str, str]] = [
            ("invalid toml", "[[keys]\n", "invalid TOML"),
            ("unknown root key", "bogus = 1\n", "unknown key"),
            ("keys wrong type", 'keys = "nope"\n', "keys: expected an array of tables"),
            ("record not table", 'keys = ["nope"]\n', "keys[0]: expected a table"),
            (
                "unknown record key",
                self.key_block() + "bogus = 1\n",
                "unknown key",
            ),
            (
                "missing name",
                self.key_block().replace('name = "laptop"\n', ""),
                ".name: missing required key",
            ),
            (
                "missing hash",
                self.key_block().replace(f'hash = "{hash_api_key("test-token")}"\n', ""),
                ".hash: missing required key",
            ),
            (
                "missing scopes",
                self.key_block().replace('scopes = ["print", "read"]\n', ""),
                ".scopes: missing required key",
            ),
            ("bad name", self.key_block(name='"bad name"'), "keys[0].name:"),
            ("bad hash prefix", self.key_block(hash_value='"md5$abc"'), "keys[0].hash:"),
            ("bad hash length", self.key_block(hash_value='"sha256$abcd"'), "keys[0].hash:"),
            (
                "uppercase hash",
                self.key_block(hash_value=f'"sha256${"A" * 64}"'),
                "keys[0].hash:",
            ),
            (
                "scopes not list",
                self.key_block(scopes='"print"'),
                "keys[0].scopes: expected an array of scopes",
            ),
            (
                "empty scopes",
                self.key_block(scopes="[]"),
                "keys[0].scopes: must contain at least one scope",
            ),
            (
                "unknown scope",
                self.key_block(scopes='["bogus"]'),
                "keys[0].scopes[0]: unknown scope",
            ),
            (
                "duplicate scope",
                self.key_block(scopes='["print", "print"]'),
                "keys[0].scopes: duplicate scope",
            ),
            (
                "non-string scope",
                self.key_block(scopes="[1]"),
                "keys[0].scopes[0]: expected a string",
            ),
            (
                "duplicate name",
                self.key_block() + self.key_block(hash_value=f'"{hash_api_key("other")}"'),
                "duplicate key name 'laptop'",
            ),
        ]
        for name, content, expected in cases:
            with self.subTest(case=name):
                self.keys_path.write_text(content, encoding="utf-8")
                with self.assertRaises(AuthConfigError) as caught:
                    load_key_records(self.keys_path)
                self.assertIn(str(self.keys_path), str(caught.exception))
                self.assertIn(expected, str(caught.exception))

    def test_invalid_utf8_is_rejected(self) -> None:
        self.keys_path.write_bytes(b"\xff\xfe")
        with self.assertRaises(AuthConfigError) as caught:
            load_key_records(self.keys_path)
        self.assertIn("not valid UTF-8", str(caught.exception))

    def test_write_errors(self) -> None:
        missing_parent = self.directory / "missing" / "api_keys.toml"
        with self.assertRaises(AuthConfigError) as caught:
            write_key_records(missing_parent, [])
        self.assertIn("parent directory does not exist", str(caught.exception))

        record = ApiKeyRecord("laptop", "not-a-hash", (Scope.PRINT,))
        with self.assertRaises(ValueError):
            write_key_records(self.keys_path, [record])
        record = ApiKeyRecord("laptop", hash_api_key("x"), ())
        with self.assertRaises(ValueError):
            write_key_records(self.keys_path, [record])


if __name__ == "__main__":
    unittest.main()
