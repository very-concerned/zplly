"""Command-line interface for zplly."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from collections.abc import Sequence
from pathlib import Path

import uvicorn

from zplly import __version__
from zplly.api.app import create_app
from zplly.config import Config, PrinterConfig, load_config
from zplly.errors import ConfigError, TemplateError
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
        command_parser.add_argument(
            "--config",
            type=Path,
            default=_DEFAULT_CONFIG_PATH,
            help="path to the TOML config file (default: ./zplly.toml)",
        )

    return parser


def _load_config_and_templates(config_path: Path) -> tuple[Config, dict[str, Template]] | None:
    try:
        config = load_config(config_path)
        templates = load_templates(config.templates.directory)
    except (ConfigError, TemplateError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return None
    return config, templates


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
