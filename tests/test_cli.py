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
from tests.http_stub import StubHttpServer
from tests.test_client import calibration_payload, job_payload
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

    def write_maintenance_config(self, *, port: int, media: bool = True) -> Path:
        media_block = ""
        if media:
            media_block = textwrap.dedent(
                """
                [printers.media]
                tracking = "gap"
                width_mm = 50.8
                height_mm = 25.4
                dpmm = 8
                gap_mm = 3.0
                label_top_dots = 0
                left_shift_dots = 0
                """
            )
        config = self.directory / "zplly.toml"
        config.write_text(
            textwrap.dedent(
                f"""
                [server]
                host = "127.0.0.1"
                port = {port}

                [[printers]]
                id = "shipping"
                backend = "usb"
                vendor_id = 0x0a5f
                product_id = 0x0084
                """
            )
            + media_block,
            encoding="utf-8",
        )
        return config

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

    def test_calibrate_calls_running_server(self) -> None:
        server = StubHttpServer(
            {("POST", "/api/v1/printers/shipping/calibrate"): [(200, calibration_payload())]}
        )
        self.addCleanup(server.close)
        config = self.write_maintenance_config(port=server.port)

        code, stdout, stderr = self.run_cli(
            "calibrate", "--config", str(config), "--printer", "shipping"
        )
        self.assertEqual(code, 0)
        self.assertEqual(stderr, "")
        self.assertIn("media calibration sent", stdout)
        self.assertIn("29 bytes written", stdout)
        self.assertEqual(
            server.requests,
            [("POST", "/api/v1/printers/shipping/calibrate")],
        )

    def test_calibrate_server_error(self) -> None:
        server = StubHttpServer(
            {
                ("POST", "/api/v1/printers/shipping/calibrate"): [
                    (
                        503,
                        {
                            "error": {
                                "code": "printer_unavailable",
                                "message": "printer 'shipping' is unavailable: offline",
                            }
                        },
                    )
                ]
            }
        )
        self.addCleanup(server.close)
        config = self.write_maintenance_config(port=server.port)

        code, stdout, stderr = self.run_cli(
            "calibrate", "--config", str(config), "--printer", "shipping"
        )
        self.assertEqual(code, 1)
        self.assertEqual(stdout, "")
        self.assertIn("unavailable", stderr)

    def test_calibrate_requires_media_profile_locally(self) -> None:
        config = self.write_maintenance_config(port=1, media=False)
        code, stdout, stderr = self.run_cli(
            "calibrate", "--config", str(config), "--printer", "shipping"
        )
        self.assertEqual(code, 1)
        self.assertEqual(stdout, "")
        self.assertIn("no [printers.media] profile", stderr)

    def test_test_print_calls_server_and_waits_for_completion(self) -> None:
        server = StubHttpServer(
            {
                ("POST", "/api/v1/printers/shipping/test-print"): [
                    (202, job_payload(status="queued"))
                ],
                ("GET", "/api/v1/jobs/job-1"): [(200, job_payload())],
            }
        )
        self.addCleanup(server.close)
        config = self.write_maintenance_config(port=server.port)

        code, stdout, stderr = self.run_cli(
            "test-print", "--config", str(config), "--printer", "shipping"
        )
        self.assertEqual(code, 0)
        self.assertEqual(stderr, "")
        self.assertIn("job job-1 accepted", stdout)
        self.assertIn("job job-1 completed", stdout)
        self.assertEqual(
            server.requests,
            [
                ("POST", "/api/v1/printers/shipping/test-print"),
                ("GET", "/api/v1/jobs/job-1"),
            ],
        )

    def test_test_print_timeout_when_job_stays_queued(self) -> None:
        server = StubHttpServer(
            {
                ("POST", "/api/v1/printers/shipping/test-print"): [
                    (202, job_payload(status="queued"))
                ],
                ("GET", "/api/v1/jobs/job-1"): [(200, job_payload(status="queued"))],
            }
        )
        self.addCleanup(server.close)
        config = self.write_maintenance_config(port=server.port)

        code, stdout, stderr = self.run_cli(
            "test-print",
            "--config",
            str(config),
            "--printer",
            "shipping",
            "--timeout",
            "0.05",
        )
        self.assertEqual(code, 1)
        self.assertIn("accepted", stdout)
        self.assertIn("still queued", stderr)

    def test_test_print_reports_failed_job(self) -> None:
        failed_job = job_payload(status="unknown")
        failed_job["error"] = {"code": "io_error", "message": "write failed"}
        server = StubHttpServer(
            {
                ("POST", "/api/v1/printers/shipping/test-print"): [
                    (202, job_payload(status="queued"))
                ],
                ("GET", "/api/v1/jobs/job-1"): [(200, failed_job)],
            }
        )
        self.addCleanup(server.close)
        config = self.write_maintenance_config(port=server.port)

        code, stdout, stderr = self.run_cli(
            "test-print", "--config", str(config), "--printer", "shipping"
        )
        self.assertEqual(code, 1)
        self.assertIn("accepted", stdout)
        self.assertIn("unknown", stderr)
        self.assertIn("io_error", stderr)

    def test_maintenance_command_unknown_printer(self) -> None:
        config = self.write_maintenance_config(port=1)
        code, stdout, stderr = self.run_cli(
            "test-print", "--config", str(config), "--printer", "missing"
        )
        self.assertEqual(code, 1)
        self.assertEqual(stdout, "")
        self.assertIn("unknown printer", stderr)

    def test_missing_command_exits_with_usage_error(self) -> None:
        code, stdout, stderr = self.run_cli()
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("usage:", stderr)


if __name__ == "__main__":
    unittest.main()
