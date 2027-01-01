"""Command-line interface for zplly."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import math
import os
import stat
import sys
import time
from collections.abc import Sequence
from pathlib import Path

from zplly import __version__
from zplly.auth import Scope, create_key_record, load_key_records, write_key_records
from zplly.client import (
    BatchItemInput,
    JobInfo,
    Scalar,
    ServerClient,
    ServerClientError,
)
from zplly.client_config import (
    ClientConfig,
    default_client_config_path,
    load_client_config,
    normalize_server_url,
)
from zplly.config import Config, PrinterConfig, load_config
from zplly.errors import (
    AuthConfigError,
    ClientConfigError,
    ConfigError,
    MediaProfileMissingError,
    TemplateError,
)
from zplly.jobs import JobStatus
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
        return _calibrate_command(
            args.config,
            args.printer,
            args.api_key,
            args.client_config,
        )
    if args.command == "test-print":
        return _test_print_command(
            args.config,
            args.printer,
            args.timeout,
            args.api_key,
            args.client_config,
        )
    if args.command == "print":
        return _print_command(args)
    if args.command == "print-batch":
        return _print_batch_command(args)
    if args.command == "apikey":
        if args.apikey_command == "create":
            return _apikey_create(args.config, args.name, args.scope)
        if args.apikey_command == "list":
            return _apikey_list(args.config)
        if args.apikey_command == "revoke":
            return _apikey_revoke(args.config, args.name)
    if args.command == "serve":
        return _serve(args.config)
    if args.command == "openapi":
        return _openapi_command(args.output, args.check)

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

    openapi_parser = subparsers.add_parser(
        "openapi",
        help="export or check the deterministic OpenAPI schema for the frontend contract",
    )
    openapi_group = openapi_parser.add_mutually_exclusive_group()
    openapi_group.add_argument(
        "--output",
        type=Path,
        default=None,
        help="write the OpenAPI schema JSON to PATH (default: standard output)",
    )
    openapi_group.add_argument(
        "--check",
        type=Path,
        default=None,
        metavar="PATH",
        help="verify PATH matches the generated schema and exit non-zero on drift",
    )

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
    _add_api_key_argument(calibrate_parser)
    _add_client_config_argument(calibrate_parser)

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
    _add_api_key_argument(test_print_parser)
    _add_client_config_argument(test_print_parser)

    apikey_parser = subparsers.add_parser(
        "apikey",
        help="create, list, or revoke API keys in the server config's key file",
    )
    apikey_subparsers = apikey_parser.add_subparsers(
        dest="apikey_command",
        required=True,
    )
    apikey_create_parser = apikey_subparsers.add_parser(
        "create",
        help="create an API key and print the token once",
    )
    _add_config_argument(apikey_create_parser)
    apikey_create_parser.add_argument(
        "--name",
        required=True,
        help="unique name for the key",
    )
    apikey_create_parser.add_argument(
        "--scope",
        action="append",
        choices=[scope.value for scope in Scope],
        required=True,
        help="permission scope; repeatable (admin implies all scopes)",
    )
    apikey_list_parser = apikey_subparsers.add_parser(
        "list",
        help="list API key names and scopes",
    )
    _add_config_argument(apikey_list_parser)
    apikey_revoke_parser = apikey_subparsers.add_parser(
        "revoke",
        help="remove an API key by name",
    )
    _add_config_argument(apikey_revoke_parser)
    apikey_revoke_parser.add_argument(
        "--name",
        required=True,
        help="name of the key to remove",
    )

    print_parser = subparsers.add_parser(
        "print",
        help="submit a print job to a zplly server",
    )
    _add_connection_arguments(print_parser)
    print_parser.add_argument(
        "--template",
        required=True,
        help="template ID",
    )
    print_parser.add_argument(
        "--data",
        default=None,
        help="JSON object with template values",
    )
    print_parser.add_argument(
        "--data-file",
        type=Path,
        default=None,
        help="JSON file with template values ('-' reads standard input)",
    )
    print_parser.add_argument(
        "-d",
        "--data-item",
        "--set",
        dest="data_items",
        action="append",
        default=None,
        metavar="KEY=VALUE",
        help="string template value (repeatable; cannot be combined with --data/--data-file)",
    )
    print_parser.add_argument(
        "--cut",
        action="store_true",
        help="cut once after the label (requires cutter-enabled printer and single-label template)",
    )
    print_parser.add_argument(
        "--reference",
        default=None,
        help="optional client reference stored with the job",
    )
    print_parser.add_argument(
        "--wait",
        action="store_true",
        help="wait for the job to finish (exit non-zero unless completed)",
    )
    print_parser.add_argument(
        "--timeout",
        type=float,
        default=30.0,
        help="seconds to wait with --wait (default: 30)",
    )

    batch_parser = subparsers.add_parser(
        "print-batch",
        help="submit an ordered batch of labels to a zplly server",
    )
    _add_connection_arguments(batch_parser)
    batch_parser.add_argument(
        "--file",
        type=Path,
        required=True,
        help="JSON array of {template, data} items ('-' reads standard input)",
    )
    batch_parser.add_argument(
        "--cut",
        action="store_true",
        help="cut once after the final label (requires a cutter-enabled printer)",
    )
    batch_parser.add_argument(
        "--reference",
        default=None,
        help="optional client reference stored with the job",
    )
    batch_parser.add_argument(
        "--wait",
        action="store_true",
        help="wait for the job to finish (exit non-zero unless completed)",
    )
    batch_parser.add_argument(
        "--timeout",
        type=float,
        default=30.0,
        help="seconds to wait with --wait (default: 30)",
    )

    return parser


def _add_config_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--config",
        type=Path,
        default=_DEFAULT_CONFIG_PATH,
        help="path to the TOML config file (default: ./zplly.toml)",
    )


def _add_api_key_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--api-key",
        default=None,
        help=(
            "API key (default: ZPLLY_API_KEY environment variable, then the client config api_key)"
        ),
    )


def _add_client_config_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--client-config",
        type=Path,
        default=None,
        help="client config file (default: $XDG_CONFIG_HOME/zplly/config.toml if present)",
    )


def _add_connection_arguments(parser: argparse.ArgumentParser) -> None:
    _add_client_config_argument(parser)
    parser.add_argument(
        "--server",
        default=None,
        help="zplly server URL (overrides client config)",
    )
    parser.add_argument(
        "--printer",
        default=None,
        help="printer ID (overrides client config)",
    )
    _add_api_key_argument(parser)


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


def _resolve_api_key(
    explicit: str | None,
    fallback: str | None = None,
) -> tuple[str | None, str | None]:
    if explicit is not None:
        if not explicit or any(char.isspace() for char in explicit):
            return None, "--api-key must be a non-empty token without whitespace"
        return explicit, None
    env_key = os.environ.get("ZPLLY_API_KEY")
    if env_key:
        if any(char.isspace() for char in env_key):
            return None, "ZPLLY_API_KEY must not contain whitespace"
        return env_key, None
    return fallback, None


def _warn_if_api_key_exposed(config: ClientConfig) -> None:
    if config.api_key is None or config.source_path is None:
        return
    try:
        mode = stat.S_IMODE(config.source_path.stat().st_mode)
    except OSError:
        return
    if mode & 0o077:
        print(
            f"warning: {config.source_path} contains an api_key but is accessible "
            f"by group/others; run `chmod 600 {config.source_path}`",
            file=sys.stderr,
        )


def _resolve_command_api_key(
    explicit: str | None,
    client_config_path: Path | None,
) -> tuple[str | None, str | None]:
    key, error = _resolve_api_key(explicit)
    if error is not None or key is not None:
        return key, error
    try:
        client_config = load_client_config(client_config_path)
    except ClientConfigError as exc:
        return None, str(exc)
    _warn_if_api_key_exposed(client_config)
    return client_config.api_key, None


def _calibrate_command(
    config_path: Path,
    printer_id: str,
    api_key: str | None,
    client_config_path: Path | None,
) -> int:
    config = _load_config_only(config_path)
    if config is None:
        return 1
    if _require_cli_printer(config, printer_id) is None:
        return 1
    resolved_key, key_error = _resolve_command_api_key(api_key, client_config_path)
    if key_error is not None:
        print(f"error: {key_error}", file=sys.stderr)
        return 1

    client = ServerClient(_server_base_url(config), api_key=resolved_key)
    try:
        result = client.calibrate(printer_id)
    except ServerClientError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(f"printer {result.printer!r}: {result.message} ({result.bytes_written} bytes written)")
    return 0


def _test_print_command(
    config_path: Path,
    printer_id: str,
    timeout: float,
    api_key: str | None,
    client_config_path: Path | None,
) -> int:
    config = _load_config_only(config_path)
    if config is None:
        return 1
    if _require_cli_printer(config, printer_id) is None:
        return 1
    if timeout <= 0:
        print("error: --timeout must be greater than 0", file=sys.stderr)
        return 1
    resolved_key, key_error = _resolve_command_api_key(api_key, client_config_path)
    if key_error is not None:
        print(f"error: {key_error}", file=sys.stderr)
        return 1

    client = ServerClient(_server_base_url(config), api_key=resolved_key)
    try:
        job = client.test_print(printer_id)
    except ServerClientError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(_accepted_message("test print job", job))
    return _wait_for_job(client, job, timeout=timeout, description="test print job")


def _accepted_message(description: str, job: JobInfo) -> str:
    blocked = "" if job.blocked_reason is None else f", blocked: {job.blocked_reason.value}"
    return f"{description} {job.id} accepted (status: {job.status.value}{blocked})"


def _wait_for_job(
    client: ServerClient,
    job: JobInfo,
    *,
    timeout: float,
    description: str,
) -> int:
    deadline = time.monotonic() + timeout
    while True:
        if job.status.is_terminal:
            if job.status is JobStatus.COMPLETED:
                print(f"{description} {job.id} completed")
                return 0
            detail = "" if job.error is None else f": {job.error.code}: {job.error.message}"
            print(
                f"error: {description} {job.id} ended with status {job.status.value}{detail}",
                file=sys.stderr,
            )
            return 1
        if time.monotonic() >= deadline:
            reason = "" if job.blocked_reason is None else f" (blocked: {job.blocked_reason.value})"
            print(
                f"error: {description} {job.id} is still {job.status.value}{reason} "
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


def _resolve_client_connection(
    args: argparse.Namespace,
) -> tuple[str, str, ClientConfig] | None:
    try:
        client_config = load_client_config(args.client_config)
    except ClientConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return None
    _warn_if_api_key_exposed(client_config)

    server_url: str | None = args.server
    if server_url is not None:
        try:
            server_url = normalize_server_url(server_url)
        except ValueError as exc:
            print(f"error: --server: {exc}", file=sys.stderr)
            return None
    elif client_config.server is not None:
        server_url = client_config.server

    config_hint = client_config.source_path or default_client_config_path()
    if server_url is None:
        print(
            f"error: no server configured; pass --server or set [client] server in {config_hint}",
            file=sys.stderr,
        )
        return None

    printer: str | None = args.printer if args.printer is not None else client_config.printer
    if printer is None:
        print(
            "error: no printer configured; pass --printer or set [client] printer "
            f"in {config_hint}",
            file=sys.stderr,
        )
        return None
    if not printer:
        print("error: --printer must not be empty", file=sys.stderr)
        return None
    return server_url, printer, client_config


def _print_command(args: argparse.Namespace) -> int:
    connection = _resolve_client_connection(args)
    if connection is None:
        return 1
    server_url, printer, client_config = connection

    if args.timeout <= 0:
        print("error: --timeout must be greater than 0", file=sys.stderr)
        return 1

    data = _parse_print_data(args.data, args.data_file, args.data_items or [])
    if data is None:
        return 1

    resolved_key, key_error = _resolve_api_key(args.api_key, client_config.api_key)
    if key_error is not None:
        print(f"error: {key_error}", file=sys.stderr)
        return 1

    client = ServerClient(server_url, api_key=resolved_key)
    try:
        job = client.submit_print(
            printer=printer,
            template=args.template,
            data=data,
            cut=args.cut,
            reference=args.reference,
        )
    except ServerClientError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(_accepted_message("print job", job))
    if not args.wait:
        return 0
    return _wait_for_job(client, job, timeout=args.timeout, description="print job")


def _print_batch_command(args: argparse.Namespace) -> int:
    connection = _resolve_client_connection(args)
    if connection is None:
        return 1
    server_url, printer, client_config = connection

    if args.timeout <= 0:
        print("error: --timeout must be greater than 0", file=sys.stderr)
        return 1

    items = _parse_batch_file(args.file)
    if items is None:
        return 1

    resolved_key, key_error = _resolve_api_key(args.api_key, client_config.api_key)
    if key_error is not None:
        print(f"error: {key_error}", file=sys.stderr)
        return 1

    client = ServerClient(server_url, api_key=resolved_key)
    try:
        job = client.submit_batch(
            printer=printer,
            items=items,
            cut=args.cut,
            reference=args.reference,
        )
    except ServerClientError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(_accepted_message("print batch job", job))
    if not args.wait:
        return 0
    return _wait_for_job(
        client,
        job,
        timeout=args.timeout,
        description="print batch job",
    )


def _parse_batch_file(path: Path) -> list[BatchItemInput] | None:
    try:
        text = sys.stdin.read() if str(path) == "-" else path.read_text(encoding="utf-8")
    except OSError as exc:
        print(
            f"error: cannot read {path}: {exc.strerror or exc}",
            file=sys.stderr,
        )
        return None
    try:
        parsed: object = json.loads(text)
    except json.JSONDecodeError as exc:
        print(f"error: invalid JSON in {path}: {exc.msg}", file=sys.stderr)
        return None
    if not isinstance(parsed, list):
        print(f"error: {path} must contain a JSON array of items", file=sys.stderr)
        return None
    if not 1 <= len(parsed) <= 100:
        print(
            f"error: {path} must contain between 1 and 100 items",
            file=sys.stderr,
        )
        return None

    items: list[BatchItemInput] = []
    for index, raw_item in enumerate(parsed, start=1):
        if not isinstance(raw_item, dict):
            print(f"error: item {index} must be a JSON object", file=sys.stderr)
            return None
        item: dict[str, object] = {}
        for key, value in raw_item.items():
            if not isinstance(key, str):
                print(f"error: item {index}: keys must be strings", file=sys.stderr)
                return None
            item_value: object = value
            item[key] = item_value
        unknown = sorted(set(item) - {"template", "data"})
        if unknown:
            names = ", ".join(repr(name) for name in unknown)
            print(f"error: item {index}: unknown key(s): {names}", file=sys.stderr)
            return None
        template = item.get("template")
        if not isinstance(template, str) or not template:
            print(
                f"error: item {index}: template must be a non-empty string",
                file=sys.stderr,
            )
            return None
        raw_data = item.get("data", {})
        data = _parse_scalar_mapping(raw_data, f"item {index} data")
        if data is None:
            return None
        items.append(BatchItemInput(template=template, data=data))
    return items


def _parse_print_data(
    data_json: str | None,
    data_file: Path | None,
    data_items: Sequence[str],
) -> dict[str, Scalar] | None:
    if data_json is not None and data_file is not None:
        print("error: use only one of --data or --data-file", file=sys.stderr)
        return None
    if data_items and (data_json is not None or data_file is not None):
        print(
            "error: -d/--data-item cannot be combined with --data or --data-file",
            file=sys.stderr,
        )
        return None

    if data_json is not None:
        return _parse_data_json(data_json, "--data")
    if data_file is not None:
        try:
            text = (
                sys.stdin.read() if str(data_file) == "-" else data_file.read_text(encoding="utf-8")
            )
        except OSError as exc:
            print(
                f"error: cannot read {data_file}: {exc.strerror or exc}",
                file=sys.stderr,
            )
            return None
        return _parse_data_json(text, str(data_file))
    if data_items:
        result: dict[str, Scalar] = {}
        for item in data_items:
            key, separator, value = item.partition("=")
            if not separator or not key:
                print(
                    f"error: -d/--data-item expects KEY=VALUE, got {item!r}",
                    file=sys.stderr,
                )
                return None
            if key in result:
                print(
                    f"error: duplicate data item key {key!r}",
                    file=sys.stderr,
                )
                return None
            result[key] = value
        return result
    return {}


def _parse_data_json(text: str, source: str) -> dict[str, Scalar] | None:
    try:
        parsed: object = json.loads(text)
    except json.JSONDecodeError as exc:
        print(f"error: invalid JSON in {source}: {exc.msg}", file=sys.stderr)
        return None
    return _parse_scalar_mapping(parsed, source)


def _parse_scalar_mapping(parsed: object, source: str) -> dict[str, Scalar] | None:
    if not isinstance(parsed, dict):
        print(f"error: {source} must contain a JSON object", file=sys.stderr)
        return None

    result: dict[str, Scalar] = {}
    for key, value in parsed.items():
        if not isinstance(key, str):
            print(f"error: {source} keys must be strings", file=sys.stderr)
            return None
        item: object = value
        if isinstance(item, str | bool | int):
            result[key] = item
        elif isinstance(item, float):
            if not math.isfinite(item):
                print(
                    f"error: {source} value for {key!r} must be a finite number",
                    file=sys.stderr,
                )
                return None
            result[key] = item
        else:
            print(
                f"error: {source} value for {key!r} must be a string, number, or boolean",
                file=sys.stderr,
            )
            return None
    return result


def _apikey_create(config_path: Path, name: str, scope_names: Sequence[str]) -> int:
    config = _load_config_only(config_path)
    if config is None:
        return 1

    scopes: list[Scope] = []
    try:
        for scope_name in scope_names:
            scopes.append(Scope(scope_name))
    except ValueError:
        print(f"error: unknown scope {scope_name!r}", file=sys.stderr)
        return 1

    try:
        record, token = create_key_record(name, scopes)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    keys_file = config.auth.keys_file
    try:
        records = list(load_key_records(keys_file, missing_ok=True))
    except AuthConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if any(existing.name == record.name for existing in records):
        print(f"error: API key {record.name!r} already exists", file=sys.stderr)
        return 1
    records.append(record)

    try:
        write_key_records(keys_file, records)
    except AuthConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(
        f"created API key {record.name!r} with scopes: "
        f"{', '.join(scope.value for scope in record.scopes)}"
    )
    print(f"key: {token}")
    print(f"stored hash in {keys_file}; this is the only time the key will be shown")
    print("restart zplly to load the new key")
    return 0


def _apikey_list(config_path: Path) -> int:
    config = _load_config_only(config_path)
    if config is None:
        return 1
    try:
        records = load_key_records(config.auth.keys_file, missing_ok=True)
    except AuthConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if not records:
        print("no API keys configured")
        return 0
    for record in records:
        scopes = ", ".join(scope.value for scope in record.scopes)
        print(f"{record.name}: {scopes}")
    return 0


def _apikey_revoke(config_path: Path, name: str) -> int:
    config = _load_config_only(config_path)
    if config is None:
        return 1
    keys_file = config.auth.keys_file
    try:
        records = list(load_key_records(keys_file, missing_ok=True))
    except AuthConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    remaining = [record for record in records if record.name != name]
    if len(remaining) == len(records):
        print(f"error: unknown API key {name!r}", file=sys.stderr)
        return 1
    try:
        write_key_records(keys_file, remaining)
    except AuthConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"revoked API key {name!r}; restart zplly to apply the change")
    return 0


def _openapi_command(output: Path | None, check: Path | None) -> int:
    try:
        from zplly.api.app import build_openapi_schema
    except ModuleNotFoundError as exc:
        print(
            f"error: server dependencies are missing ({exc.name}); "
            "install with `pip install 'zplly[server]'`",
            file=sys.stderr,
        )
        return 1

    rendered = json.dumps(build_openapi_schema(), indent=2, sort_keys=True) + "\n"
    if check is not None:
        try:
            existing = check.read_text(encoding="utf-8")
        except OSError as exc:
            print(
                f"error: cannot read {check}: {exc.strerror or exc}",
                file=sys.stderr,
            )
            return 1
        if existing != rendered:
            print(
                f"error: {check} is out of date; run `zplly openapi --output {check}`",
                file=sys.stderr,
            )
            return 1
        return 0
    if output is not None:
        try:
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(rendered, encoding="utf-8")
        except OSError as exc:
            print(
                f"error: cannot write {output}: {exc.strerror or exc}",
                file=sys.stderr,
            )
            return 1
        return 0
    sys.stdout.write(rendered)
    return 0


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

    try:
        import uvicorn

        from zplly.api.app import create_app
        from zplly.manager import PrintManager
    except ModuleNotFoundError as exc:
        print(
            f"error: server dependencies are missing ({exc.name}); "
            "install with `pip install 'zplly[server]'`",
            file=sys.stderr,
        )
        return 1

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    manager = PrintManager(config, templates, {"usb": UsbBackend()})
    try:
        app = create_app(manager)
    except AuthConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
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
