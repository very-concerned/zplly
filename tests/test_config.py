from __future__ import annotations

import tempfile
import textwrap
import unittest
from pathlib import Path

from zplly.config import MediaTracking, load_config
from zplly.errors import ConfigError


class ConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp_dir.cleanup)
        self.directory = Path(self._temp_dir.name)

    def write_config(self, content: str, name: str = "zplly.toml") -> Path:
        path = self.directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(content), encoding="utf-8")
        return path

    def minimal_printer(self, extra: str = "") -> str:
        return textwrap.dedent(
            f"""
            [[printers]]
            id = "shipping"
            backend = "usb"
            vendor_id = 0x0a5f
            product_id = 0x0084
            {extra}
            """
        )

    def config_with_media(self, media_lines: list[str]) -> str:
        return (
            textwrap.dedent(
                """
            [[printers]]
            id = "shipping"
            backend = "usb"
            vendor_id = 0x0a5f
            product_id = 0x0084

            [printers.media]
            """
            )
            + "\n".join(media_lines)
            + "\n"
        )

    def media_lines(self, **overrides: str | None) -> list[str]:
        fields: dict[str, str] = {
            "tracking": 'tracking = "gap"',
            "width_mm": "width_mm = 50.8",
            "height_mm": "height_mm = 25.4",
            "dpmm": "dpmm = 8",
        }
        for key, value in overrides.items():
            if value is None:
                fields.pop(key, None)
            else:
                fields[key] = f"{key} = {value}"
        return list(fields.values())

    def assert_config_error(self, content: str, expected: str) -> ConfigError:
        path = self.write_config(content)
        with self.assertRaises(ConfigError) as caught:
            load_config(path)
        self.assertIn(expected, str(caught.exception))
        self.assertIn(str(path), str(caught.exception))
        return caught.exception

    def test_minimal_config_uses_defaults(self) -> None:
        path = self.write_config("")
        config = load_config(path)

        self.assertEqual(config.source_path, path.resolve())
        self.assertEqual(config.server.host, "127.0.0.1")
        self.assertEqual(config.server.port, 8000)
        self.assertEqual(config.templates.directory, (self.directory / "templates").resolve())
        self.assertEqual(config.auth.keys_file, (self.directory / "api_keys.toml").resolve())
        self.assertEqual(config.queue.max_pending_total, 1000)
        self.assertEqual(config.queue.max_pending_per_printer, 100)
        self.assertEqual(config.queue.max_zpl_bytes, 131_072)
        self.assertEqual(config.queue.max_request_bytes, 1_048_576)
        self.assertEqual(config.queue.retained_jobs, 10_000)
        self.assertEqual(config.queue.retention_seconds, 3600.0)
        self.assertEqual(config.printers, ())

    def test_full_config(self) -> None:
        path = self.write_config(
            """
            [server]
            host = "::1"
            port = 9000

            [templates]
            directory = "labels"

            [queue]
            max_pending_total = 10
            max_pending_per_printer = 3
            max_zpl_bytes = 2048
            max_request_bytes = 4096
            retained_jobs = 20
            retention_seconds = 1.5

            [auth]
            keys_file = "secrets/api_keys.toml"

            [[printers]]
            id = "shipping"
            name = "Shipping label printer"
            backend = "usb"
            vendor_id = 0x0a5f
            product_id = 0x0084
            serial = "TEST-SERIAL-01"
            usb_port = "3-4"
            poll_interval_seconds = 1
            write_timeout_seconds = 2.5
            """
        )
        config = load_config(path)

        self.assertEqual(config.server.host, "::1")
        self.assertEqual(config.server.port, 9000)
        self.assertEqual(config.templates.directory, (self.directory / "labels").resolve())
        self.assertEqual(config.queue.max_pending_total, 10)
        self.assertEqual(config.queue.max_pending_per_printer, 3)
        self.assertEqual(config.queue.max_zpl_bytes, 2048)
        self.assertEqual(config.queue.max_request_bytes, 4096)
        self.assertEqual(config.queue.retained_jobs, 20)
        self.assertEqual(config.queue.retention_seconds, 1.5)
        self.assertEqual(
            config.auth.keys_file,
            (self.directory / "secrets" / "api_keys.toml").resolve(),
        )
        printer = config.printers[0]
        self.assertEqual(printer.id, "shipping")
        self.assertEqual(printer.name, "Shipping label printer")
        self.assertEqual(printer.backend, "usb")
        self.assertEqual(printer.vendor_id, 0x0A5F)
        self.assertEqual(printer.product_id, 0x0084)
        self.assertEqual(printer.serial, "TEST-SERIAL-01")
        self.assertEqual(printer.usb_port, "3-4")
        self.assertEqual(printer.poll_interval_seconds, 1.0)
        self.assertEqual(printer.write_timeout_seconds, 2.5)

    def test_printer_name_defaults_to_id(self) -> None:
        path = self.write_config(self.minimal_printer())
        printer = load_config(path).printers[0]
        self.assertEqual(printer.name, "shipping")
        self.assertIsNone(printer.serial)
        self.assertIsNone(printer.usb_port)
        self.assertIsNone(printer.media)
        self.assertIsNone(printer.cutter)
        self.assertFalse(printer.cutter_enabled)

    def test_printer_media_profile(self) -> None:
        path = self.write_config(
            self.config_with_media(
                [
                    'tracking = "gap"',
                    "width_mm = 50.8",
                    "height_mm = 25.4",
                    "dpmm = 8",
                    "gap_mm = 3.0",
                    "label_top_dots = 0",
                    "left_shift_dots = 0",
                ]
            )
        )
        media = load_config(path).printers[0].media
        self.assertIsNotNone(media)
        assert media is not None
        self.assertIs(media.tracking, MediaTracking.GAP)
        self.assertEqual(media.width_mm, 50.8)
        self.assertEqual(media.height_mm, 25.4)
        self.assertEqual(media.dpmm, 8)
        self.assertEqual(media.gap_mm, 3.0)
        self.assertEqual(media.label_top_dots, 0)
        self.assertEqual(media.left_shift_dots, 0)

    def test_printer_media_profile_minimal(self) -> None:
        path = self.write_config(self.config_with_media(self.media_lines()))
        media = load_config(path).printers[0].media
        assert media is not None
        self.assertIs(media.tracking, MediaTracking.GAP)
        self.assertIsNone(media.gap_mm)
        self.assertIsNone(media.label_top_dots)
        self.assertIsNone(media.left_shift_dots)

    def test_printer_media_tracking_variants(self) -> None:
        for tracking, expected in [
            ("gap", MediaTracking.GAP),
            ("mark", MediaTracking.MARK),
            ("continuous", MediaTracking.CONTINUOUS),
        ]:
            with self.subTest(tracking=tracking):
                path = self.write_config(
                    self.config_with_media(self.media_lines(tracking=f'"{tracking}"'))
                )
                media = load_config(path).printers[0].media
                assert media is not None
                self.assertIs(media.tracking, expected)

    def test_printer_media_profile_validation(self) -> None:
        cases: list[tuple[str, dict[str, str | None], str]] = [
            ("missing tracking", {"tracking": None}, ".tracking: missing required key"),
            ("missing width", {"width_mm": None}, ".width_mm: missing required key"),
            ("missing height", {"height_mm": None}, ".height_mm: missing required key"),
            ("missing dpmm", {"dpmm": None}, ".dpmm: missing required key"),
            (
                "invalid tracking",
                {"tracking": '"web"'},
                ".tracking: expected one of 'gap', 'mark', or 'continuous'",
            ),
            ("width zero", {"width_mm": "0"}, ".width_mm: must be a finite number greater than 0"),
            (
                "width negative",
                {"width_mm": "-50"},
                ".width_mm: must be a finite number greater than 0",
            ),
            ("width string", {"width_mm": '"50"'}, ".width_mm: expected a number"),
            ("height inf", {"height_mm": "inf"}, ".height_mm: must be a finite number"),
            (
                "dpmm zero",
                {"dpmm": "0"},
                ".dpmm: must be at least 1",
            ),
            ("dpmm too large", {"dpmm": "65"}, ".dpmm: must be at most 64"),
            ("dpmm string", {"dpmm": '"8"'}, ".dpmm: expected an integer"),
            (
                "gap negative",
                {"gap_mm": "-1"},
                ".gap_mm: must be a finite number greater than or equal to 0",
            ),
            ("gap string", {"gap_mm": '"3"'}, ".gap_mm: expected a number"),
            (
                "label top too low",
                {"label_top_dots": "-121"},
                ".label_top_dots: must be at least -120",
            ),
            (
                "label top too high",
                {"label_top_dots": "121"},
                ".label_top_dots: must be at most 120",
            ),
            (
                "left shift too low",
                {"left_shift_dots": "-10000"},
                ".left_shift_dots: must be at least -9999",
            ),
            (
                "left shift too high",
                {"left_shift_dots": "10000"},
                ".left_shift_dots: must be at most 9999",
            ),
            ("unknown media key", {"bogus": "1"}, "unknown key"),
        ]
        for name, overrides, expected in cases:
            with self.subTest(case=name):
                content = self.config_with_media(self.media_lines(**overrides))
                self.assert_config_error(content, expected)

    def test_printer_cutter_config(self) -> None:
        path = self.write_config(self.minimal_printer() + "\n[printers.cutter]\nenabled = true\n")
        printer = load_config(path).printers[0]
        assert printer.cutter is not None
        self.assertTrue(printer.cutter.enabled)
        self.assertTrue(printer.cutter_enabled)

        disabled_path = self.write_config(
            self.minimal_printer() + "\n[printers.cutter]\nenabled = false\n"
        )
        disabled = load_config(disabled_path).printers[0]
        assert disabled.cutter is not None
        self.assertFalse(disabled.cutter.enabled)
        self.assertFalse(disabled.cutter_enabled)

    def test_printer_cutter_validation(self) -> None:
        cases = [
            (
                "[printers.cutter]\n",
                ".cutter.enabled: missing required key",
            ),
            (
                "[printers.cutter]\nenabled = 'yes'\n",
                ".cutter.enabled: expected a boolean",
            ),
            (
                "[printers.cutter]\nenabled = true\nbogus = 1\n",
                "unknown key",
            ),
            (
                'cutter = "yes"\n',
                "printers[0].cutter: expected a table",
            ),
        ]
        for extra, expected in cases:
            with self.subTest(extra=extra):
                content = (
                    self.minimal_printer(extra)
                    if extra.startswith("cutter")
                    else self.minimal_printer() + "\n" + extra
                )
                self.assert_config_error(content, expected)

    def test_printer_media_must_be_a_table(self) -> None:
        content = self.minimal_printer().replace(
            "product_id = 0x0084",
            'product_id = 0x0084\nmedia = "gap"',
        )
        self.assert_config_error(content, "printers[0].media: expected a table")

    def test_usb_port_accepts_nested_hub_path(self) -> None:
        path = self.write_config(self.minimal_printer('usb_port = "1-1.4"'))
        self.assertEqual(load_config(path).printers[0].usb_port, "1-1.4")

    def test_relative_template_directory_is_relative_to_config_file(self) -> None:
        path = self.write_config("[templates]\ndirectory = 'labels'\n", name="conf/zplly.toml")
        config = load_config(path)
        self.assertEqual(config.templates.directory, (self.directory / "conf" / "labels").resolve())

    def test_absolute_template_directory_is_kept(self) -> None:
        absolute = self.directory / "absolute-labels"
        path = self.write_config(f'[templates]\ndirectory = "{absolute}"\n')
        self.assertEqual(load_config(path).templates.directory, absolute.resolve())

    def test_unknown_keys_are_rejected(self) -> None:
        cases = {
            "top-level": "bogus = 1\n",
            "server": "[server]\nbogus = 1\n",
            "templates": "[templates]\nbogus = 1\n",
            "queue": "[queue]\nbogus = 1\n",
            "auth": "[auth]\nbogus = 1\n",
            "printer": self.minimal_printer("bogus = 1"),
        }
        for name, content in cases.items():
            with self.subTest(section=name):
                self.assert_config_error(content, "unknown key")

    def test_invalid_toml(self) -> None:
        self.assert_config_error("[server\nport = 8000", "invalid TOML")

    def test_missing_file(self) -> None:
        path = self.directory / "missing.toml"
        with self.assertRaises(ConfigError) as caught:
            load_config(path)
        self.assertIn(str(path), str(caught.exception))
        self.assertIn("cannot read config file", str(caught.exception))

    def test_invalid_utf8(self) -> None:
        path = self.directory / "zplly.toml"
        path.write_bytes(b"\xff\xfe")
        with self.assertRaises(ConfigError) as caught:
            load_config(path)
        self.assertIn("not valid UTF-8", str(caught.exception))

    def test_sections_must_be_tables(self) -> None:
        for content in ["server = 'x'", "templates = 1", "queue = []", "auth = 'x'"]:
            with self.subTest(content=content):
                self.assert_config_error(content, "expected a table")

    def test_auth_validation(self) -> None:
        cases = {
            "keys file empty": (
                '[auth]\nkeys_file = ""',
                "auth.keys_file: must not be empty",
            ),
            "keys file not string": (
                "[auth]\nkeys_file = 1",
                "auth.keys_file: expected a string",
            ),
        }
        for name, (content, expected) in cases.items():
            with self.subTest(case=name):
                self.assert_config_error(content, expected)

        absolute = self.directory / "keys.toml"
        path = self.write_config(f'[auth]\nkeys_file = "{absolute}"\n')
        self.assertEqual(load_config(path).auth.keys_file, absolute.resolve())

    def test_printers_must_be_an_array_of_tables(self) -> None:
        self.assert_config_error("printers = 'shipping'", "expected an array of tables")
        self.assert_config_error('printers = ["shipping"]', "expected a table")

    def test_server_validation(self) -> None:
        cases = {
            "port zero": ("[server]\nport = 0", "server.port: must be at least 1"),
            "port too large": (
                "[server]\nport = 65536",
                "server.port: must be at most 65535",
            ),
            "port string": ('[server]\nport = "8000"', "server.port: expected an integer"),
            "port bool": ("[server]\nport = true", "server.port: expected an integer"),
            "empty host": ('[server]\nhost = ""', "server.host: must not be empty"),
            "whitespace host": (
                '[server]\nhost = "bad host"',
                "server.host: must not contain whitespace",
            ),
        }
        for name, (content, expected) in cases.items():
            with self.subTest(case=name):
                self.assert_config_error(content, expected)

    def test_queue_validation(self) -> None:
        cases = {
            "max total": ("max_pending_total = 0", "queue.max_pending_total: must be at least 1"),
            "max per printer": (
                "max_pending_per_printer = 0",
                "queue.max_pending_per_printer: must be at least 1",
            ),
            "max zpl": ("max_zpl_bytes = 0", "queue.max_zpl_bytes: must be at least 1"),
            "max request": (
                "max_request_bytes = 0",
                "queue.max_request_bytes: must be at least 1",
            ),
            "retained negative": ("retained_jobs = -1", "queue.retained_jobs: must be at least 0"),
            "retention zero": (
                "retention_seconds = 0",
                "queue.retention_seconds: must be a finite number greater than 0",
            ),
            "retention inf": (
                "retention_seconds = inf",
                "queue.retention_seconds: must be a finite number greater than 0",
            ),
            "retention string": (
                'retention_seconds = "3600"',
                "queue.retention_seconds: expected a number",
            ),
        }
        for name, (line, expected) in cases.items():
            with self.subTest(case=name):
                self.assert_config_error(f"[queue]\n{line}\n", expected)

    def test_required_printer_keys(self) -> None:
        cases = {
            "id": self.minimal_printer().replace('id = "shipping"\n', ""),
            "backend": self.minimal_printer().replace('backend = "usb"\n', ""),
            "vendor_id": self.minimal_printer().replace("vendor_id = 0x0a5f\n", ""),
            "product_id": self.minimal_printer().replace("product_id = 0x0084\n", ""),
        }
        for key, content in cases.items():
            with self.subTest(key=key):
                self.assert_config_error(content, f".{key}: missing required key")

    def test_printer_validation(self) -> None:
        cases = {
            "unsupported backend": (
                self.minimal_printer().replace('backend = "usb"', 'backend = "tcp"'),
                "unsupported backend 'tcp'",
            ),
            "invalid id": (
                self.minimal_printer().replace('id = "shipping"', 'id = "Shipping"'),
                "printers[0].id: must be 1-64 characters",
            ),
            "empty name": (
                self.minimal_printer('name = ""'),
                "printers[0].name: must not be empty",
            ),
            "blank name": (
                self.minimal_printer('name = "   "'),
                "printers[0].name: must not be blank",
            ),
            "vendor too large": (
                self.minimal_printer().replace("vendor_id = 0x0a5f", "vendor_id = 0x10000"),
                "printers[0].vendor_id: must be at most 65535",
            ),
            "vendor negative": (
                self.minimal_printer().replace("vendor_id = 0x0a5f", "vendor_id = -1"),
                "printers[0].vendor_id: must be at least 0",
            ),
            "vendor string": (
                self.minimal_printer().replace("vendor_id = 0x0a5f", 'vendor_id = "0a5f"'),
                "printers[0].vendor_id: expected an integer",
            ),
            "vendor bool": (
                self.minimal_printer().replace("vendor_id = 0x0a5f", "vendor_id = true"),
                "printers[0].vendor_id: expected an integer",
            ),
            "product too large": (
                self.minimal_printer().replace("product_id = 0x0084", "product_id = 0x10000"),
                "printers[0].product_id: must be at most 65535",
            ),
            "empty serial": (
                self.minimal_printer('serial = ""'),
                "printers[0].serial: must not be empty",
            ),
            "serial whitespace": (
                self.minimal_printer('serial = " abc"'),
                "printers[0].serial: must not have leading or trailing whitespace",
            ),
            "serial control char": (
                self.minimal_printer('serial = "abc\\u0001"'),
                "printers[0].serial: must be 1-256 printable characters",
            ),
            "serial too long": (
                self.minimal_printer(f'serial = "{"a" * 257}"'),
                "printers[0].serial: must be 1-256 printable characters",
            ),
            "invalid usb port": (
                self.minimal_printer('usb_port = "usb0"'),
                "printers[0].usb_port: expected a USB port path",
            ),
            "poll interval zero": (
                self.minimal_printer("poll_interval_seconds = 0"),
                "printers[0].poll_interval_seconds: must be a finite number greater than 0",
            ),
            "poll interval nan": (
                self.minimal_printer("poll_interval_seconds = nan"),
                "printers[0].poll_interval_seconds: must be a finite number greater than 0",
            ),
            "write timeout negative": (
                self.minimal_printer("write_timeout_seconds = -1"),
                "printers[0].write_timeout_seconds: must be a finite number greater than 0",
            ),
            "write timeout string": (
                self.minimal_printer('write_timeout_seconds = "30"'),
                "printers[0].write_timeout_seconds: expected a number",
            ),
        }
        for name, (content, expected) in cases.items():
            with self.subTest(case=name):
                self.assert_config_error(content, expected)

    def test_duplicate_printer_ids_are_rejected(self) -> None:
        content = self.minimal_printer() + self.minimal_printer()
        self.assert_config_error(content, "duplicate printer id 'shipping'")

    def test_multiple_printers(self) -> None:
        second = self.minimal_printer().replace('id = "shipping"', 'id = "returns"')
        path = self.write_config(self.minimal_printer() + second)
        config = load_config(path)
        self.assertEqual([printer.id for printer in config.printers], ["shipping", "returns"])


if __name__ == "__main__":
    unittest.main()
