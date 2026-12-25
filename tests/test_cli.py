from __future__ import annotations

import contextlib
import importlib.metadata
import io
import tempfile
import textwrap
import unittest
from collections.abc import Callable
from pathlib import Path
from unittest import mock

from tests.helpers import make_config, make_printer, make_template
from tests.test_usb import UsbFixture
from zplly import __version__
from zplly.cli import _run_doctor, main
from zplly.printers.usb import UsbBackend


class CliTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp_dir.cleanup)
        self.directory = Path(self._temp_dir.name)

    def run_cli(self, *args: str) -> tuple[int, str, str]:
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            try:
                code = main(list(args))
            except SystemExit as exc:
                code = int(exc.code) if isinstance(exc.code, int) else 1
        return code, stdout.getvalue(), stderr.getvalue()

    def run_in_process(self, function: Callable[[], int]) -> tuple[int, str, str]:
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = function()
        return code, stdout.getvalue(), stderr.getvalue()

    def write_valid_project(self) -> Path:
        templates = self.directory / "templates"
        templates.mkdir()
        (templates / "shipping.toml").write_text(
            textwrap.dedent(
                """
                name = "Shipping label"
                zpl = '''
                ^XA
                ^FDHello ${name}^FS
                ^XZ
                '''
                """
            ),
            encoding="utf-8",
        )
        config = self.directory / "zplly.toml"
        config.write_text(
            textwrap.dedent(
                """
                [templates]
                directory = "templates"

                [[printers]]
                id = "shipping"
                backend = "usb"
                vendor_id = 0x0a5f
                product_id = 0x0084
                """
            ),
            encoding="utf-8",
        )
        return config

    def test_version(self) -> None:
        code, stdout, stderr = self.run_cli("version")
        self.assertEqual(code, 0)
        self.assertEqual(stdout, f"zplly {__version__}\n")
        self.assertEqual(stderr, "")

    def test_package_version_matches_metadata(self) -> None:
        self.assertEqual(__version__, importlib.metadata.version("zplly"))

    def test_validate_config_success(self) -> None:
        config = self.write_valid_project()
        code, stdout, stderr = self.run_cli("validate-config", "--config", str(config))
        self.assertEqual(code, 0)
        self.assertEqual(stdout, "configuration is valid: 1 printer, 1 template\n")
        self.assertEqual(stderr, "")

    def test_validate_config_invalid_config(self) -> None:
        config = self.directory / "zplly.toml"
        config.write_text("[server]\nport = 0\n", encoding="utf-8")
        code, stdout, stderr = self.run_cli("validate-config", "--config", str(config))
        self.assertEqual(code, 1)
        self.assertEqual(stdout, "")
        self.assertIn("error: ", stderr)
        self.assertIn(str(config), stderr)
        self.assertIn("server.port", stderr)

    def test_validate_config_invalid_template(self) -> None:
        config = self.write_valid_project()
        (self.directory / "templates" / "shipping.toml").write_text(
            "zpl = '''^XA^XZ^FD${x}'''\n", encoding="utf-8"
        )
        code, stdout, stderr = self.run_cli("validate-config", "--config", str(config))
        self.assertEqual(code, 1)
        self.assertEqual(stdout, "")
        self.assertIn("unterminated ^FD field data", stderr)

    def test_doctor_reports_online_device(self) -> None:
        fixture = UsbFixture(self.directory)
        node = fixture.add_device()
        backend = UsbBackend(sysfs_root=fixture.sys_root, dev_root=fixture.dev_root)
        config = make_config(make_printer("shipping"))
        templates = {"shipping": make_template("shipping")}

        code, stdout, stderr = self.run_in_process(lambda: _run_doctor(config, templates, backend))
        self.assertEqual(code, 0)
        self.assertEqual(stderr, "")
        self.assertIn("configuration: OK", stdout)
        self.assertIn("USB devices visible via usblp: 1", stdout)
        self.assertIn("0a5f:0084", stdout)
        self.assertIn("serial='TEST-SERIAL-01'", stdout)
        self.assertIn(f"ONLINE {node}", stdout)

    def test_doctor_reports_offline_printer(self) -> None:
        fixture = UsbFixture(self.directory)
        backend = UsbBackend(sysfs_root=fixture.sys_root, dev_root=fixture.dev_root)
        config = make_config(make_printer("shipping"))
        templates = {"shipping": make_template("shipping")}

        code, stdout, stderr = self.run_in_process(lambda: _run_doctor(config, templates, backend))
        self.assertEqual(code, 1)
        self.assertEqual(stderr, "")
        self.assertIn("OFFLINE", stdout)
        self.assertIn("device_not_found", stdout)

    def test_doctor_invalid_config_returns_one(self) -> None:
        config = self.directory / "zplly.toml"
        config.write_text("[server]\nport = 0\n", encoding="utf-8")
        code, stdout, stderr = self.run_cli("doctor", "--config", str(config))
        self.assertEqual(code, 1)
        self.assertEqual(stdout, "")
        self.assertIn("error: ", stderr)
        self.assertIn("server.port", stderr)

    def test_serve_starts_uvicorn_with_configured_address(self) -> None:
        config = self.write_valid_project()
        calls: list[dict[str, object]] = []

        def fake_run(app: object, **kwargs: object) -> None:
            calls.append({"app": app, **kwargs})

        with (
            mock.patch("zplly.cli.uvicorn.run", side_effect=fake_run),
            mock.patch("zplly.cli.logging.basicConfig"),
        ):
            code, stdout, stderr = self.run_cli("serve", "--config", str(config))

        self.assertEqual(code, 0)
        self.assertEqual(stdout, "")
        self.assertEqual(stderr, "")
        self.assertEqual(len(calls), 1)
        self.assertIsNotNone(calls[0]["app"])
        self.assertEqual(calls[0]["host"], "127.0.0.1")
        self.assertEqual(calls[0]["port"], 8000)
        self.assertEqual(calls[0]["log_level"], "info")

    def test_missing_command_exits_with_usage_error(self) -> None:
        code, stdout, stderr = self.run_cli()
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("usage:", stderr)


if __name__ == "__main__":
    unittest.main()
