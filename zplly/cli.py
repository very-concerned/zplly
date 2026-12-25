"""Command-line interface for zplly."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
import time
from collections.abc import Sequence
from pathlib import Path

import uvicorn

from zplly import __version__
from zplly.api.app import create_app
from zplly.client import ServerClient, ServerClientError
from zplly.config import Config, PrinterConfig, load_config
from zplly.errors import ConfigError, MediaProfileMissingError, TemplateError
from zplly.jobs import JobStatus
from zplly.manager import PrintManager
from zplly.printers.base import DeviceProbe, PrinterStatus
from zplly.printers.usb import UsbBackend
from zplly.templates import Template, load_templates

_DEFAULT_CONFIG_PATH = Path("zplly.toml")
logger = logging.getLogger(__name__)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the zplly CLI and return a process exit code."""
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "version":
        print(f"zplly {__version__}")
        return 0
    if args.command == "validate-config":
        return _validate_config(args.config)
    if args.command == "doctor":
        return _doctor_command(args.config)
    if args.command == "calibrate":
        return _calibrate_command(args.config, args.printer)
    if args.command == "test-print":
        return _test_print_command(args.config, args.printer, args.timeout)
    if args.command == "serve":
        return _serve(args.config)

    parser.error(f"unknown command: {args.command}")
    return 2


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="zplly",
        description="Render ZPL templates and print them to local USB label printers.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("version", help="print the zplly version")

    for name, help_text in [
        ("validate-config", "validate the configuration and all templates, then exit"),
        ("doctor", "check configuration, templates, and USB printer visibility without printing"),
        ("serve", "start the REST server (single process)"),
    ]:
        command_parser = subparsers.add_parser(name, help=help_text)
        _add_config_argument(command_parser)

    calibrate_parser = subparsers.add_parser(
        "calibrate",
        help="apply the media profile and calibrate gap/mark sensors via the running server",
    )
    _add_config_argument(calibrate_parser)
    calibrate_parser.add_argument(
        "--printer",
        required=True,
        help="configured printer ID to calibrate",
    )

    test_print_parser = subparsers.add_parser(
        "test-print",
        help="print a built-in test label via the running server",
    )
    _add_config_argument(test_print_parser)
    test_print_parser.add_argument(
        "--printer",
        required=True,
        help="configured printer ID to test",
    )
    test_print_parser.add_argument(
        "--timeout",
        type=float,
        default=30.0,
        help="seconds to wait for the test job to finish (default: 30)",
    )

    return parser


def _add_config_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--config",
        type=Path,
        default=_DEFAULT_CONFIG_PATH,
        help="path to the TOML config file (default: ./zplly.toml)",
    )


def _load_config_and_templates(config_path: Path) -> tuple[Config, dict[str, Template]] | None:
    try:
        config = load_config(config_path)
        templates = load_templates(config.templates.directory)
    except (ConfigError, TemplateError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return None
    return config, templates


def _load_config_only(config_path: Path) -> Config | None:
    try:
        return load_config(config_path)
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return None


def _validate_config(config_path: Path) -> int:
    loaded = _load_config_and_templates(config_path)
    if loaded is None:
        return 1
    config, templates = loaded
    printer_word = "printer" if len(config.printers) == 1 else "printers"
    template_word = "template" if len(templates) == 1 else "templates"
    print(
        f"configuration is valid: {len(config.printers)} {printer_word}, "
        f"{len(templates)} {template_word}"
    )
    return 0


def _doctor_command(config_path: Path) -> int:
    loaded = _load_config_and_templates(config_path)
    if loaded is None:
        return 1
    config, templates = loaded
    return _run_doctor(config, templates, UsbBackend())


def _run_doctor(config: Config, templates: dict[str, Template], backend: UsbBackend) -> int:
    printer_word = "printer" if len(config.printers) == 1 else "printers"
    template_word = "template" if len(templates) == 1 else "templates"
    print(
        f"configuration: OK ({len(config.printers)} {printer_word}, "
        f"{len(templates)} {template_word})"
    )

    try:
        devices = backend.discover_devices()
    except OSError as exc:
        print(f"USB devices visible via usblp: error: {exc}")
        devices = ()
    print(f"USB devices visible via usblp: {len(devices)}")
    for device in devices:
        serial = device.serial if device.serial is not None else "-"
        description = " ".join(
            part for part in (device.manufacturer, device.product) if part is not None
        )
        if not description:
            description = "(no description)"
        print(
            f"  - {device.node_path}: {device.vendor_id:04x}:{device.product_id:04x} "
            f"serial={serial!r} usb_port={device.usb_port!r} {description}"
        )

    probes = asyncio.run(_probe_printers(backend, config))
    all_online = True
    for printer, probe in probes:
        if printer.media is not None:
            media = printer.media
            gap = "" if media.gap_mm is None else f", gap {media.gap_mm:g} mm"
            offsets: list[str] = []
            if media.label_top_dots is not None:
                offsets.append(f"label_top {media.label_top_dots} dots")
            if media.left_shift_dots is not None:
                offsets.append(f"left_shift {media.left_shift_dots} dots")
            offset_text = f"; {', '.join(offsets)}" if offsets else ""
            print(
                f"  media: {media.width_mm:g} x {media.height_mm:g} mm, "
                f"{media.tracking.value}{gap}, {media.dpmm} dpmm{offset_text}"
            )
        if probe.status is PrinterStatus.ONLINE and probe.device is not None:
            print(f"printer {printer.id!r} ({printer.name}): ONLINE {probe.device.path}")
            continue
        all_online = False
        error = probe.error
        if error is None:
            print(f"printer {printer.id!r} ({printer.name}): {probe.status.value.upper()}")
        else:
            print(
                f"printer {printer.id!r} ({printer.name}): {probe.status.value.upper()} "
                f"[{error.code}] {error.message}"
            )
    return 0 if all_online else 1


def _server_base_url(config: Config) -> str:
    host = config.server.host
    if host == "0.0.0.0":
        host = "127.0.0.1"
    elif host in {"::", "[::]"}:
        host = "::1"
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"http://{host}:{config.server.port}"


def _find_printer(config: Config, printer_id: str) -> PrinterConfig | None:
    for printer in config.printers:
        if printer.id == printer_id:
            return printer
    return None


def _require_cli_printer(config: Config, printer_id: str) -> PrinterConfig | None:
    printer = _find_printer(config, printer_id)
    if printer is None:
        print(f"error: unknown printer {printer_id!r}", file=sys.stderr)
        return None
    if printer.media is None:
        print(f"error: {MediaProfileMissingError(printer_id)}", file=sys.stderr)
        return None
    return printer


def _calibrate_command(config_path: Path, printer_id: str) -> int:
    config = _load_config_only(config_path)
    if config is None:
        return 1
    if _require_cli_printer(config, printer_id) is None:
        return 1

    client = ServerClient(_server_base_url(config))
    try:
        result = client.calibrate(printer_id)
    except ServerClientError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(f"printer {result.printer!r}: {result.message} ({result.bytes_written} bytes written)")
    return 0


def _test_print_command(config_path: Path, printer_id: str, timeout: float) -> int:
    config = _load_config_only(config_path)
    if config is None:
        return 1
    if _require_cli_printer(config, printer_id) is None:
        return 1
    if timeout <= 0:
        print("error: --timeout must be greater than 0", file=sys.stderr)
        return 1

    client = ServerClient(_server_base_url(config))
    try:
        job = client.test_print(printer_id)
    except ServerClientError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(f"test print job {job.id} accepted (status: {job.status.value})")
    deadline = time.monotonic() + timeout
    while True:
        if job.status.is_terminal:
            if job.status is JobStatus.COMPLETED:
                print(f"test print job {job.id} completed")
                return 0
            detail = "" if job.error is None else f": {job.error.code}: {job.error.message}"
            print(
                f"error: test print job {job.id} ended with status {job.status.value}{detail}",
                file=sys.stderr,
            )
            return 1
        if time.monotonic() >= deadline:
            reason = "" if job.blocked_reason is None else f" (blocked: {job.blocked_reason.value})"
            print(
                f"error: test print job {job.id} is still {job.status.value}{reason} "
                f"after {timeout:g}s; is the printer online?",
                file=sys.stderr,
            )
            return 1
        time.sleep(0.2)
        try:
            job = client.get_job(job.id)
        except ServerClientError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1


async def _probe_printers(
    backend: UsbBackend,
    config: Config,
) -> list[tuple[PrinterConfig, DeviceProbe]]:
    results: list[tuple[PrinterConfig, DeviceProbe]] = []
    for printer in config.printers:
        results.append((printer, await backend.probe(printer)))
    return results


def _serve(config_path: Path) -> int:
    loaded = _load_config_and_templates(config_path)
    if loaded is None:
        return 1
    config, templates = loaded

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    manager = PrintManager(config, templates, {"usb": UsbBackend()})
    app = create_app(manager)
    logger.info(
        "starting zplly on %s:%d with %d printer(s)",
        config.server.host,
        config.server.port,
        len(config.printers),
    )

    uvicorn.run(
        app,
        host=config.server.host,
        port=config.server.port,
        log_level="info",
    )
    return 0
