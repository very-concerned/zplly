from __future__ import annotations

import os
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from zplly.client_config import (
    default_client_config_path,
    load_client_config,
    normalize_server_url,
)
from zplly.errors import ClientConfigError


class ClientConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp_dir.cleanup)
        self.directory = Path(self._temp_dir.name)

    def write_config(self, content: str, path: Path | None = None) -> Path:
        destination = path or (self.directory / "config.toml")
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(textwrap.dedent(content), encoding="utf-8")
        return destination

    def test_default_path_uses_xdg_config_home(self) -> None:
        xdg = self.directory / "xdg"
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(xdg)}, clear=False):
            self.assertEqual(
                default_client_config_path(),
                xdg / "zplly" / "config.toml",
            )

    def test_default_path_falls_back_to_home_config(self) -> None:
        home = self.directory / "home"
        with mock.patch.dict(
            os.environ,
            {"XDG_CONFIG_HOME": "", "HOME": str(home)},
            clear=False,
        ):
            self.assertEqual(
                default_client_config_path(),
                home / ".config" / "zplly" / "config.toml",
            )

    def test_default_path_ignores_relative_xdg_value(self) -> None:
        home = self.directory / "home"
        with mock.patch.dict(
            os.environ,
            {"XDG_CONFIG_HOME": "relative/path", "HOME": str(home)},
            clear=False,
        ):
            self.assertEqual(
                default_client_config_path(),
                home / ".config" / "zplly" / "config.toml",
            )

    def test_missing_default_config_is_empty(self) -> None:
        xdg = self.directory / "empty-xdg"
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(xdg)}, clear=False):
            config = load_client_config()
        self.assertIsNone(config.server)
        self.assertIsNone(config.printer)
        self.assertIsNone(config.source_path)

    def test_explicit_missing_config_is_an_error(self) -> None:
        missing = self.directory / "missing.toml"
        with self.assertRaises(ClientConfigError) as caught:
            load_client_config(missing)
        self.assertIn(str(missing), str(caught.exception))
        self.assertIn("does not exist", str(caught.exception))

    def test_load_client_defaults(self) -> None:
        path = self.write_config(
            """
            [client]
            server = "http://zplly.local:8000/"
            printer = "shipping"
            api_key = "zplly_test_key"
            """
        )
        config = load_client_config(path)
        self.assertEqual(config.server, "http://zplly.local:8000")
        self.assertEqual(config.printer, "shipping")
        self.assertEqual(config.api_key, "zplly_test_key")
        self.assertEqual(config.source_path, path.resolve())

    def test_load_from_default_xdg_location(self) -> None:
        xdg = self.directory / "xdg"
        path = self.write_config(
            """
            [client]
            server = "https://zplly.example.com"
            printer = "warehouse"
            """,
            xdg / "zplly" / "config.toml",
        )
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(xdg)}, clear=False):
            config = load_client_config()
        self.assertEqual(config.server, "https://zplly.example.com")
        self.assertEqual(config.printer, "warehouse")
        self.assertEqual(config.source_path, path.resolve())

    def test_empty_or_partial_config_is_valid(self) -> None:
        path = self.write_config("")
        config = load_client_config(path)
        self.assertIsNone(config.server)
        self.assertIsNone(config.printer)
        self.assertIsNone(config.api_key)

        path = self.write_config('[client]\nprinter = "shipping"\n')
        config = load_client_config(path)
        self.assertIsNone(config.server)
        self.assertEqual(config.printer, "shipping")
        self.assertIsNone(config.api_key)

    def test_invalid_configs_are_rejected(self) -> None:
        cases: list[tuple[str, str, str]] = [
            ("invalid toml", "[client\n", "invalid TOML"),
            ("unknown root", "bogus = 1\n", "unknown key"),
            ("unknown client key", '[client]\nbogus = "x"\n', "unknown key"),
            ("server not string", "[client]\nserver = 1\n", "client.server: expected a string"),
            ("server empty", '[client]\nserver = ""\n', "client.server: must not be empty"),
            (
                "server bad scheme",
                '[client]\nserver = "ftp://example.com"\n',
                "client.server: must be an http:// or https:// URL",
            ),
            (
                "server missing host",
                '[client]\nserver = "http://"\n',
                "client.server: must be an http:// or https:// URL",
            ),
            (
                "server whitespace",
                '[client]\nserver = "http://example.com/a b"\n',
                "client.server: must be a non-empty URL without whitespace",
            ),
            (
                "server query",
                '[client]\nserver = "http://example.com/?x=1"\n',
                "client.server: must not include a query string or fragment",
            ),
            (
                "server fragment",
                '[client]\nserver = "http://example.com/#x"\n',
                "client.server: must not include a query string or fragment",
            ),
            ("printer not string", "[client]\nprinter = 1\n", "client.printer: expected a string"),
            ("printer empty", '[client]\nprinter = ""\n', "client.printer: must not be empty"),
            ("api key not string", "[client]\napi_key = 1\n", "client.api_key: expected a string"),
            ("api key empty", '[client]\napi_key = ""\n', "client.api_key: must not be empty"),
            (
                "api key whitespace",
                '[client]\napi_key = "a b"\n',
                "client.api_key: must not contain whitespace",
            ),
            ("client not table", 'client = "x"\n', "client: expected a table"),
        ]
        for name, content, expected in cases:
            with self.subTest(case=name):
                path = self.write_config(content)
                with self.assertRaises(ClientConfigError) as caught:
                    load_client_config(path)
                self.assertIn(str(path), str(caught.exception))
                self.assertIn(expected, str(caught.exception))

    def test_invalid_utf8_is_rejected(self) -> None:
        path = self.directory / "config.toml"
        path.write_bytes(b"\xff\xfe")
        with self.assertRaises(ClientConfigError) as caught:
            load_client_config(path)
        self.assertIn("not valid UTF-8", str(caught.exception))

    def test_normalize_server_url(self) -> None:
        self.assertEqual(normalize_server_url("http://host:8000/"), "http://host:8000")
        self.assertEqual(
            normalize_server_url("https://host.example/base/"),
            "https://host.example/base",
        )
        with self.assertRaises(ValueError):
            normalize_server_url("host:8000")
        with self.assertRaises(ValueError):
            normalize_server_url("")


if __name__ == "__main__":
    unittest.main()
