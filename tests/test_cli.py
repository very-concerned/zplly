from __future__ import annotations

import contextlib
import importlib.metadata
import io
import json
import os
import stat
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
from zplly.auth import Scope, hash_api_key, load_key_records
from zplly.cli import _run_doctor, main
from zplly.printers.usb import UsbBackend


class CliTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp_dir.cleanup)
        self.directory = Path(self._temp_dir.name)
        env_patch = mock.patch.dict(
            os.environ,
            {
                "ZPLLY_API_KEY": "",
                "XDG_CONFIG_HOME": str(self.directory / "xdg-isolated"),
            },
        )
        env_patch.start()
        self.addCleanup(env_patch.stop)

    def run_cli(self, *args: str) -> tuple[int, str, str]:
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            try:
                code = main(list(args))
            except SystemExit as exc:
                code = int(exc.code) if isinstance(exc.code, int) else 1
        return code, stdout.getvalue(), stderr.getvalue()

    def write_client_config(
        self,
        *,
        server: str,
        printer: str | None = "shipping",
        api_key: str | None = None,
        path: Path | None = None,
    ) -> Path:
        config = path or (self.directory / "client.toml")
        config.parent.mkdir(parents=True, exist_ok=True)
        lines = ["[client]", f'server = "{server}"']
        if printer is not None:
            lines.append(f'printer = "{printer}"')
        if api_key is not None:
            lines.append(f'api_key = "{api_key}"')
        config.write_text("\n".join(lines) + "\n", encoding="utf-8")
        if api_key is not None:
            config.chmod(0o600)
        return config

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
        (self.directory / "api_keys.toml").write_text("# empty test key file\n", encoding="utf-8")
        return config

    def test_version(self) -> None:
        code, stdout, stderr = self.run_cli("version")
        self.assertEqual(code, 0)
        self.assertEqual(stdout, f"zplly {__version__}\n")
        self.assertEqual(stderr, "")

    def test_package_version_matches_metadata(self) -> None:
        self.assertEqual(__version__, importlib.metadata.version("zplly"))

    def test_version_locations_are_consistent(self) -> None:
        repo_root = Path(__file__).resolve().parent.parent
        package_obj: object = json.loads((repo_root / "web" / "package.json").read_text())
        openapi_obj: object = json.loads((repo_root / "web" / "openapi.json").read_text())
        assert isinstance(package_obj, dict)
        assert isinstance(openapi_obj, dict)
        self.assertEqual(package_obj["version"], __version__)
        info = openapi_obj["info"]
        assert isinstance(info, dict)
        self.assertEqual(info["version"], __version__)

    def test_openapi_export_check_and_stdout(self) -> None:
        output = self.directory / "schema" / "openapi.json"
        code, stdout, stderr = self.run_cli("openapi", "--output", str(output))
        self.assertEqual(code, 0)
        self.assertEqual(stdout, "")
        self.assertEqual(stderr, "")
        rendered = output.read_text(encoding="utf-8")
        schema_obj: object = json.loads(rendered)
        assert isinstance(schema_obj, dict)
        schema: dict[str, object] = schema_obj
        paths_obj = schema["paths"]
        assert isinstance(paths_obj, dict)
        for path in [
            "/api/v1/auth/me",
            "/api/v1/print",
            "/api/v1/print/batch",
            "/api/v1/templates",
            "/healthz",
        ]:
            self.assertIn(path, paths_obj)
        self.assertNotIn("/{full_path}", paths_obj)
        components_obj = schema["components"]
        assert isinstance(components_obj, dict)
        schemes_obj = components_obj["securitySchemes"]
        assert isinstance(schemes_obj, dict)
        self.assertIn("ZpllyBearer", schemes_obj)
        print_path = paths_obj["/api/v1/print"]
        assert isinstance(print_path, dict)
        print_post = print_path["post"]
        assert isinstance(print_post, dict)
        responses = print_post["responses"]
        assert isinstance(responses, dict)
        assert isinstance(responses["413"], dict)
        assert isinstance(responses["422"], dict)
        self.assertEqual(responses["413"]["description"], "Payload Too Large")
        self.assertEqual(responses["422"]["description"], "Unprocessable Entity")

        code, stdout, stderr = self.run_cli("openapi", "--check", str(output))
        self.assertEqual(code, 0)
        self.assertEqual(stdout, "")
        self.assertEqual(stderr, "")

        output.write_text(rendered + "\n", encoding="utf-8")
        code, stdout, stderr = self.run_cli("openapi", "--check", str(output))
        self.assertEqual(code, 1)
        self.assertEqual(stdout, "")
        self.assertIn("out of date", stderr)

        code, stdout, stderr = self.run_cli("openapi")
        self.assertEqual(code, 0)
        self.assertEqual(stderr, "")
        self.assertEqual(json.loads(stdout), schema)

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
            mock.patch("uvicorn.run", side_effect=fake_run),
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

    def test_serve_missing_api_keys_file_is_a_clear_error(self) -> None:
        config = self.write_valid_project()
        (self.directory / "api_keys.toml").unlink()
        with mock.patch("zplly.cli.logging.basicConfig"):
            code, stdout, stderr = self.run_cli("serve", "--config", str(config))
        self.assertEqual(code, 1)
        self.assertEqual(stdout, "")
        self.assertIn("API keys file does not exist", stderr)
        self.assertIn("apikey create", stderr)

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

    def test_print_uses_client_config_defaults(self) -> None:
        server = StubHttpServer({("POST", "/api/v1/print"): [(202, job_payload(status="queued"))]})
        self.addCleanup(server.close)
        config = self.write_client_config(server=server.base_url, printer="shipping")
        data = {"name": "Ada", "count": 2, "ok": True}

        code, stdout, stderr = self.run_cli(
            "print",
            "--client-config",
            str(config),
            "--template",
            "shipping",
            "--data",
            json.dumps(data),
            "--reference",
            "order-1",
        )
        self.assertEqual(code, 0)
        self.assertEqual(stderr, "")
        self.assertIn("print job job-1 accepted", stdout)
        self.assertEqual(server.requests, [("POST", "/api/v1/print")])
        self.assertEqual(
            server.bodies,
            [
                {
                    "printer": "shipping",
                    "template": "shipping",
                    "data": data,
                    "reference": "order-1",
                }
            ],
        )

    def test_print_reads_xdg_config_automatically(self) -> None:
        server = StubHttpServer({("POST", "/api/v1/print"): [(202, job_payload(status="queued"))]})
        self.addCleanup(server.close)
        xdg = self.directory / "xdg"
        self.write_client_config(
            server=server.base_url,
            printer="warehouse",
            path=xdg / "zplly" / "config.toml",
        )
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(xdg)}, clear=False):
            code, stdout, stderr = self.run_cli(
                "print",
                "--template",
                "shipping",
                "--set",
                "name=Ada",
            )
        self.assertEqual(code, 0)
        self.assertEqual(stderr, "")
        self.assertIn("print job job-1 accepted", stdout)
        self.assertEqual(
            server.bodies,
            [{"printer": "warehouse", "template": "shipping", "data": {"name": "Ada"}}],
        )

    def test_print_sends_api_key_from_config(self) -> None:
        server = StubHttpServer({("POST", "/api/v1/print"): [(202, job_payload(status="queued"))]})
        self.addCleanup(server.close)
        config = self.write_client_config(
            server=server.base_url,
            api_key="zplly_config_key",
        )
        code, stdout, stderr = self.run_cli(
            "print",
            "--client-config",
            str(config),
            "--template",
            "shipping",
        )
        self.assertEqual(code, 0)
        self.assertEqual(stderr, "")
        self.assertIn("accepted", stdout)
        self.assertEqual(server.authorization, ["Bearer zplly_config_key"])

    def test_print_api_key_precedence(self) -> None:
        server = StubHttpServer(
            {
                ("POST", "/api/v1/print"): [
                    (202, job_payload(status="queued")),
                    (202, job_payload(status="queued")),
                    (202, job_payload(status="queued")),
                ]
            }
        )
        self.addCleanup(server.close)
        config = self.write_client_config(
            server=server.base_url,
            api_key="zplly_config_key",
        )
        common = [
            "print",
            "--client-config",
            str(config),
            "--template",
            "shipping",
        ]

        code, _, stderr = self.run_cli(*common, "--api-key", "zplly_flag_key")
        self.assertEqual(code, 0)
        self.assertEqual(stderr, "")

        with mock.patch.dict(os.environ, {"ZPLLY_API_KEY": "zplly_env_key"}):
            code, _, stderr = self.run_cli(*common)
        self.assertEqual(code, 0)
        self.assertEqual(stderr, "")

        code, _, stderr = self.run_cli(*common)
        self.assertEqual(code, 0)
        self.assertEqual(stderr, "")
        self.assertEqual(
            server.authorization,
            [
                "Bearer zplly_flag_key",
                "Bearer zplly_env_key",
                "Bearer zplly_config_key",
            ],
        )

    def test_client_config_api_key_permissions_warning(self) -> None:
        server = StubHttpServer(
            {
                ("POST", "/api/v1/print"): [
                    (202, job_payload(status="queued")),
                    (202, job_payload(status="queued")),
                ]
            }
        )
        self.addCleanup(server.close)
        config = self.write_client_config(
            server=server.base_url,
            api_key="zplly_config_key",
        )
        config.chmod(0o644)
        code, stdout, stderr = self.run_cli(
            "print",
            "--client-config",
            str(config),
            "--template",
            "shipping",
        )
        self.assertEqual(code, 0)
        self.assertIn("accepted", stdout)
        self.assertIn("accessible by group/others", stderr)
        self.assertIn("chmod 600", stderr)

        config.chmod(0o600)
        code, stdout, stderr = self.run_cli(
            "print",
            "--client-config",
            str(config),
            "--template",
            "shipping",
        )
        self.assertEqual(code, 0)
        self.assertIn("accepted", stdout)
        self.assertEqual(stderr, "")

    def test_calibrate_and_test_print_use_xdg_api_key(self) -> None:
        server = StubHttpServer(
            {
                ("POST", "/api/v1/printers/shipping/calibrate"): [(200, calibration_payload())],
                ("POST", "/api/v1/printers/shipping/test-print"): [
                    (202, job_payload(status="queued"))
                ],
                ("GET", "/api/v1/jobs/job-1"): [(200, job_payload())],
            }
        )
        self.addCleanup(server.close)
        config = self.write_maintenance_config(port=server.port)
        xdg = self.directory / "xdg-calibrate"
        self.write_client_config(
            server=server.base_url,
            api_key="zplly_xdg_key",
            path=xdg / "zplly" / "config.toml",
        )

        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(xdg)}):
            code, _, stderr = self.run_cli(
                "calibrate",
                "--config",
                str(config),
                "--printer",
                "shipping",
            )
            self.assertEqual(code, 0)
            self.assertEqual(stderr, "")
            code, _, stderr = self.run_cli(
                "test-print",
                "--config",
                str(config),
                "--printer",
                "shipping",
            )
            self.assertEqual(code, 0)
            self.assertEqual(stderr, "")

        self.assertEqual(
            server.authorization,
            ["Bearer zplly_xdg_key", "Bearer zplly_xdg_key", "Bearer zplly_xdg_key"],
        )

    def test_calibrate_and_test_print_send_api_keys(self) -> None:
        server = StubHttpServer(
            {
                ("POST", "/api/v1/printers/shipping/calibrate"): [(200, calibration_payload())],
                ("POST", "/api/v1/printers/shipping/test-print"): [
                    (202, job_payload(status="queued"))
                ],
                ("GET", "/api/v1/jobs/job-1"): [(200, job_payload())],
            }
        )
        self.addCleanup(server.close)
        config = self.write_maintenance_config(port=server.port)

        code, _, stderr = self.run_cli(
            "calibrate",
            "--config",
            str(config),
            "--printer",
            "shipping",
            "--api-key",
            "zplly_flag_key",
        )
        self.assertEqual(code, 0)
        self.assertEqual(stderr, "")

        with mock.patch.dict(os.environ, {"ZPLLY_API_KEY": "zplly_env_key"}):
            code, _, stderr = self.run_cli(
                "test-print",
                "--config",
                str(config),
                "--printer",
                "shipping",
            )
        self.assertEqual(code, 0)
        self.assertEqual(stderr, "")
        self.assertEqual(
            server.authorization,
            ["Bearer zplly_flag_key", "Bearer zplly_env_key", "Bearer zplly_env_key"],
        )

    def test_apikey_create_list_revoke(self) -> None:
        config = self.write_valid_project()
        keys_path = self.directory / "api_keys.toml"
        code, stdout, stderr = self.run_cli(
            "apikey",
            "create",
            "--config",
            str(config),
            "--name",
            "laptop",
            "--scope",
            "print",
            "--scope",
            "read",
        )
        self.assertEqual(code, 0)
        self.assertEqual(stderr, "")
        self.assertIn("created API key 'laptop'", stdout)
        token = ""
        for line in stdout.splitlines():
            if line.startswith("key: "):
                token = line.removeprefix("key: ").strip()
        self.assertTrue(token.startswith("zplly_"))
        self.assertEqual(stat.S_IMODE(keys_path.stat().st_mode), 0o600)
        content = keys_path.read_text(encoding="utf-8")
        self.assertNotIn(token, content)
        self.assertIn(hash_api_key(token), content)

        records = load_key_records(keys_path)
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].name, "laptop")
        self.assertEqual(records[0].scopes, (Scope.PRINT, Scope.READ))

        code, stdout, stderr = self.run_cli("apikey", "list", "--config", str(config))
        self.assertEqual(code, 0)
        self.assertEqual(stderr, "")
        self.assertEqual(stdout, "laptop: print, read\n")

        code, stdout, stderr = self.run_cli(
            "apikey",
            "create",
            "--config",
            str(config),
            "--name",
            "laptop",
            "--scope",
            "admin",
        )
        self.assertEqual(code, 1)
        self.assertEqual(stdout, "")
        self.assertIn("already exists", stderr)

        code, stdout, stderr = self.run_cli(
            "apikey",
            "revoke",
            "--config",
            str(config),
            "--name",
            "laptop",
        )
        self.assertEqual(code, 0)
        self.assertEqual(stderr, "")
        self.assertIn("revoked API key 'laptop'", stdout)
        self.assertEqual(load_key_records(keys_path), ())

        code, stdout, stderr = self.run_cli("apikey", "list", "--config", str(config))
        self.assertEqual(code, 0)
        self.assertEqual(stdout, "no API keys configured\n")

        code, stdout, stderr = self.run_cli(
            "apikey",
            "revoke",
            "--config",
            str(config),
            "--name",
            "missing",
        )
        self.assertEqual(code, 1)
        self.assertEqual(stdout, "")
        self.assertIn("unknown API key", stderr)

    def test_apikey_create_rejects_invalid_name(self) -> None:
        config = self.write_valid_project()
        code, stdout, stderr = self.run_cli(
            "apikey",
            "create",
            "--config",
            str(config),
            "--name",
            "bad name",
            "--scope",
            "print",
        )
        self.assertEqual(code, 1)
        self.assertEqual(stdout, "")
        self.assertIn("key name must be", stderr)

    def test_print_batch_sends_file_items_and_cut_flag(self) -> None:
        server = StubHttpServer(
            {
                ("POST", "/api/v1/print/batch"): [(202, job_payload(status="queued"))],
                ("GET", "/api/v1/jobs/job-1"): [(200, job_payload())],
            }
        )
        self.addCleanup(server.close)
        config = self.write_client_config(server=server.base_url)
        batch_file = self.directory / "batch.json"
        batch_file.write_text(
            json.dumps(
                [
                    {"template": "asset", "data": {"asset_id": "123"}},
                    {"template": "asset"},
                ]
            ),
            encoding="utf-8",
        )

        code, stdout, stderr = self.run_cli(
            "print-batch",
            "--client-config",
            str(config),
            "--file",
            str(batch_file),
            "--cut",
            "--reference",
            "batch-1",
            "--wait",
        )
        self.assertEqual(code, 0)
        self.assertEqual(stderr, "")
        self.assertIn("print batch job job-1 accepted", stdout)
        self.assertIn("print batch job job-1 completed", stdout)
        self.assertEqual(
            server.requests,
            [("POST", "/api/v1/print/batch"), ("GET", "/api/v1/jobs/job-1")],
        )
        self.assertEqual(
            server.bodies[0],
            {
                "printer": "shipping",
                "items": [
                    {"template": "asset", "data": {"asset_id": "123"}},
                    {"template": "asset", "data": {}},
                ],
                "cut": True,
                "reference": "batch-1",
            },
        )

    def test_print_batch_defaults_to_no_cut(self) -> None:
        server = StubHttpServer(
            {("POST", "/api/v1/print/batch"): [(202, job_payload(status="queued"))]}
        )
        self.addCleanup(server.close)
        config = self.write_client_config(server=server.base_url)
        batch_file = self.directory / "batch.json"
        batch_file.write_text(
            json.dumps([{"template": "asset", "data": {"asset_id": "123"}}]),
            encoding="utf-8",
        )
        code, stdout, stderr = self.run_cli(
            "print-batch",
            "--client-config",
            str(config),
            "--file",
            str(batch_file),
        )
        self.assertEqual(code, 0)
        self.assertEqual(stderr, "")
        self.assertIn("accepted", stdout)
        self.assertEqual(
            server.bodies,
            [
                {
                    "printer": "shipping",
                    "items": [{"template": "asset", "data": {"asset_id": "123"}}],
                    "cut": False,
                }
            ],
        )

    def test_print_batch_rejects_bad_files_before_http(self) -> None:
        server = StubHttpServer({})
        self.addCleanup(server.close)
        config = self.write_client_config(server=server.base_url)

        cases: list[tuple[str, str]] = [
            ("{bad", "invalid JSON"),
            ('{"items": []}', "must contain a JSON array"),
            ("[]", "between 1 and 100 items"),
            ('["nope"]', "item 1 must be a JSON object"),
            ('[{"template": "x", "bogus": 1}]', "unknown key"),
            ('[{"template": ""}]', "template must be a non-empty string"),
            ('[{"template": "x", "data": []}]', "must contain a JSON object"),
            ('[{"template": "x", "data": {"n": null}}]', "must be a string, number, or boolean"),
        ]
        for index, (content, expected) in enumerate(cases):
            with self.subTest(case=expected):
                batch_file = self.directory / f"bad-{index}.json"
                batch_file.write_text(content, encoding="utf-8")
                code, stdout, stderr = self.run_cli(
                    "print-batch",
                    "--client-config",
                    str(config),
                    "--file",
                    str(batch_file),
                )
                self.assertEqual(code, 1)
                self.assertEqual(stdout, "")
                self.assertIn(expected, stderr)
        self.assertEqual(server.requests, [])

    def test_print_cut_flag_is_sent(self) -> None:
        server = StubHttpServer({("POST", "/api/v1/print"): [(202, job_payload(status="queued"))]})
        self.addCleanup(server.close)
        config = self.write_client_config(server=server.base_url)
        code, stdout, stderr = self.run_cli(
            "print",
            "--client-config",
            str(config),
            "--template",
            "shipping",
            "--cut",
        )
        self.assertEqual(code, 0)
        self.assertEqual(stderr, "")
        self.assertIn("accepted", stdout)
        self.assertEqual(
            server.bodies,
            [
                {
                    "printer": "shipping",
                    "template": "shipping",
                    "data": {},
                    "cut": True,
                }
            ],
        )

    def test_print_short_data_items(self) -> None:
        server = StubHttpServer({("POST", "/api/v1/print"): [(202, job_payload(status="queued"))]})
        self.addCleanup(server.close)
        config = self.write_client_config(server=server.base_url)

        code, stdout, stderr = self.run_cli(
            "print",
            "--client-config",
            str(config),
            "--template",
            "asset",
            "-d",
            "asset_id=123",
            "-d",
            "asset_location=wherever",
        )
        self.assertEqual(code, 0)
        self.assertEqual(stderr, "")
        self.assertIn("print job job-1 accepted", stdout)
        self.assertEqual(
            server.bodies,
            [
                {
                    "printer": "shipping",
                    "template": "asset",
                    "data": {"asset_id": "123", "asset_location": "wherever"},
                }
            ],
        )

    def test_print_cli_overrides_config(self) -> None:
        server = StubHttpServer({("POST", "/api/v1/print"): [(202, job_payload(status="queued"))]})
        self.addCleanup(server.close)
        config = self.write_client_config(
            server="http://127.0.0.1:1",
            printer="wrong",
        )
        code, stdout, stderr = self.run_cli(
            "print",
            "--client-config",
            str(config),
            "--server",
            server.base_url + "/",
            "--printer",
            "returns",
            "--template",
            "returns",
            "--set",
            "order_id=ORD-1",
        )
        self.assertEqual(code, 0)
        self.assertEqual(stderr, "")
        self.assertIn("accepted", stdout)
        self.assertEqual(
            server.bodies,
            [
                {
                    "printer": "returns",
                    "template": "returns",
                    "data": {"order_id": "ORD-1"},
                }
            ],
        )

    def test_print_requires_server_and_printer(self) -> None:
        empty_config = self.directory / "client.toml"
        empty_config.write_text("", encoding="utf-8")
        code, stdout, stderr = self.run_cli(
            "print", "--client-config", str(empty_config), "--template", "shipping"
        )
        self.assertEqual(code, 1)
        self.assertEqual(stdout, "")
        self.assertIn("no server configured", stderr)
        self.assertIn(str(empty_config), stderr)

        server_only = self.write_client_config(server="http://127.0.0.1:8000", printer=None)
        code, stdout, stderr = self.run_cli(
            "print", "--client-config", str(server_only), "--template", "shipping"
        )
        self.assertEqual(code, 1)
        self.assertEqual(stdout, "")
        self.assertIn("no printer configured", stderr)

    def test_print_set_and_data_file_sources(self) -> None:
        server = StubHttpServer(
            {
                ("POST", "/api/v1/print"): [
                    (202, job_payload(status="queued")),
                    (202, job_payload(status="queued")),
                ]
            }
        )
        self.addCleanup(server.close)
        config = self.write_client_config(server=server.base_url)
        data_file = self.directory / "data.json"
        data_file.write_text('{"name": "Ada", "count": 3, "ok": false}', encoding="utf-8")

        code, _, stderr = self.run_cli(
            "print",
            "--client-config",
            str(config),
            "--template",
            "shipping",
            "--set",
            "name=Ada",
            "--set",
            "note=a=b",
        )
        self.assertEqual(code, 0)
        self.assertEqual(stderr, "")

        code, _, stderr = self.run_cli(
            "print",
            "--client-config",
            str(config),
            "--template",
            "shipping",
            "--data-file",
            str(data_file),
        )
        self.assertEqual(code, 0)
        self.assertEqual(stderr, "")
        self.assertEqual(
            server.bodies,
            [
                {
                    "printer": "shipping",
                    "template": "shipping",
                    "data": {"name": "Ada", "note": "a=b"},
                },
                {
                    "printer": "shipping",
                    "template": "shipping",
                    "data": {"name": "Ada", "count": 3, "ok": False},
                },
            ],
        )

    def test_print_rejects_bad_or_conflicting_data_sources(self) -> None:
        server = StubHttpServer({})
        self.addCleanup(server.close)
        config = self.write_client_config(server=server.base_url)

        cases: list[tuple[list[str], str]] = [
            (["--data", "{bad"], "invalid JSON in --data"),
            (["--data", "[]"], "must contain a JSON object"),
            (["--data", '{"name": null}'], "value for 'name' must be a string, number, or boolean"),
            (["--data", '{"name": [1]}'], "value for 'name' must be a string, number, or boolean"),
            (["--data", '{"name": NaN}'], "value for 'name' must be a finite number"),
            (["--data", "{}", "--set", "name=Ada"], "cannot be combined"),
            (["--set", "noequals"], "expects KEY=VALUE"),
            (["--set", "=value"], "expects KEY=VALUE"),
            (["--set", "a=1", "--set", "a=2"], "duplicate data item key"),
            (["-d", "a=1", "--data", "{}"], "cannot be combined"),
        ]
        for extra_args, expected in cases:
            with self.subTest(args=extra_args):
                code, stdout, stderr = self.run_cli(
                    "print",
                    "--client-config",
                    str(config),
                    "--template",
                    "shipping",
                    *extra_args,
                )
                self.assertEqual(code, 1)
                self.assertEqual(stdout, "")
                self.assertIn(expected, stderr)
        self.assertEqual(server.requests, [])

    def test_print_wait_polls_until_completed(self) -> None:
        server = StubHttpServer(
            {
                ("POST", "/api/v1/print"): [(202, job_payload(status="queued"))],
                ("GET", "/api/v1/jobs/job-1"): [(200, job_payload())],
            }
        )
        self.addCleanup(server.close)
        config = self.write_client_config(server=server.base_url)

        code, stdout, stderr = self.run_cli(
            "print",
            "--client-config",
            str(config),
            "--template",
            "shipping",
            "--wait",
        )
        self.assertEqual(code, 0)
        self.assertEqual(stderr, "")
        self.assertIn("print job job-1 accepted", stdout)
        self.assertIn("print job job-1 completed", stdout)
        self.assertEqual(
            server.requests,
            [("POST", "/api/v1/print"), ("GET", "/api/v1/jobs/job-1")],
        )

    def test_print_invalid_client_config(self) -> None:
        config = self.directory / "client.toml"
        config.write_text("[client\n", encoding="utf-8")
        code, stdout, stderr = self.run_cli(
            "print", "--client-config", str(config), "--template", "shipping"
        )
        self.assertEqual(code, 1)
        self.assertEqual(stdout, "")
        self.assertIn("invalid TOML", stderr)
        self.assertIn(str(config), stderr)

    def test_missing_command_exits_with_usage_error(self) -> None:
        code, stdout, stderr = self.run_cli()
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("usage:", stderr)


if __name__ == "__main__":
    unittest.main()
