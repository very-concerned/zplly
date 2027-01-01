"""TOML configuration loading and validation."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Literal

from zplly._toml import (
    TomlValueError,
    expect_bool,
    expect_id,
    expect_int,
    expect_nonempty_str,
    expect_nonnegative_float,
    expect_positive_float,
    expect_table,
    reject_unknown_keys,
    require_key,
)
from zplly.errors import ConfigError

type BackendName = Literal["usb"]

_TOP_LEVEL_KEYS = frozenset({"server", "templates", "queue", "auth", "printers"})
_SERVER_KEYS = frozenset({"host", "port"})
_TEMPLATES_KEYS = frozenset({"directory"})
_AUTH_KEYS = frozenset({"keys_file"})
_QUEUE_KEYS = frozenset(
    {
        "max_pending_total",
        "max_pending_per_printer",
        "max_zpl_bytes",
        "max_request_bytes",
        "retained_jobs",
        "retention_seconds",
    }
)
_PRINTER_KEYS = frozenset(
    {
        "id",
        "name",
        "backend",
        "vendor_id",
        "product_id",
        "serial",
        "usb_port",
        "poll_interval_seconds",
        "write_timeout_seconds",
        "media",
        "cutter",
    }
)
_CUTTER_KEYS = frozenset({"enabled"})
_MEDIA_KEYS = frozenset(
    {
        "tracking",
        "width_mm",
        "height_mm",
        "dpmm",
        "gap_mm",
        "label_top_dots",
        "left_shift_dots",
    }
)
_USB_PORT_PATTERN = re.compile(r"[0-9]+-[0-9]+(?:\.[0-9]+)*")
_SERIAL_MAX_LENGTH = 256


@dataclass(frozen=True, slots=True)
class ServerConfig:
    host: str = "127.0.0.1"
    port: int = 8000


@dataclass(frozen=True, slots=True)
class TemplatesConfig:
    directory: Path


@dataclass(frozen=True, slots=True)
class QueueConfig:
    max_pending_total: int = 1000
    max_pending_per_printer: int = 100
    max_zpl_bytes: int = 131_072
    max_request_bytes: int = 1_048_576
    retained_jobs: int = 10_000
    retention_seconds: float = 3600.0


@dataclass(frozen=True, slots=True)
class AuthConfig:
    """Location of the hashed API-key file."""

    keys_file: Path


class MediaTracking(StrEnum):
    GAP = "gap"
    MARK = "mark"
    CONTINUOUS = "continuous"


@dataclass(frozen=True, slots=True)
class MediaConfig:
    """Loaded media and optional fine-alignment settings for one printer."""

    tracking: MediaTracking
    width_mm: float
    height_mm: float
    dpmm: int
    gap_mm: float | None = None
    label_top_dots: int | None = None
    left_shift_dots: int | None = None


@dataclass(frozen=True, slots=True)
class CutterConfig:
    """Cutter capability for a configured printer."""

    enabled: bool


@dataclass(frozen=True, slots=True)
class PrinterConfig:
    id: str
    name: str
    backend: BackendName
    vendor_id: int
    product_id: int
    serial: str | None
    usb_port: str | None
    poll_interval_seconds: float
    write_timeout_seconds: float
    media: MediaConfig | None = None
    cutter: CutterConfig | None = None

    @property
    def cutter_enabled(self) -> bool:
        return self.cutter is not None and self.cutter.enabled


@dataclass(frozen=True, slots=True)
class Config:
    source_path: Path
    server: ServerConfig
    templates: TemplatesConfig
    queue: QueueConfig
    auth: AuthConfig
    printers: tuple[PrinterConfig, ...]


def load_config(path: str | Path) -> Config:
    """Read and validate a TOML configuration file.

    Relative paths inside the file are resolved against the directory
    containing the config file.

    Raises:
        ConfigError: if the file cannot be read, is not valid TOML, or fails
            validation.
    """
    config_path = Path(path).expanduser()
    try:
        raw_bytes = config_path.read_bytes()
    except OSError as exc:
        detail = exc.strerror or str(exc)
        raise ConfigError(f"{config_path}: cannot read config file: {detail}") from exc

    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ConfigError(f"{config_path}: config file is not valid UTF-8") from exc

    try:
        parsed: object = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{config_path}: invalid TOML: {exc}") from exc

    try:
        return _parse_config(parsed, config_path)
    except TomlValueError as exc:
        raise ConfigError(f"{config_path}: {exc}") from exc


def _parse_config(parsed: object, config_path: Path) -> Config:
    root = expect_table(parsed, "config")
    reject_unknown_keys(root, _TOP_LEVEL_KEYS, "config")

    source_path = config_path.resolve()
    return Config(
        source_path=source_path,
        server=_parse_server(root),
        templates=_parse_templates(root, source_path.parent),
        queue=_parse_queue(root),
        auth=_parse_auth(root, source_path.parent),
        printers=_parse_printers(root),
    )


def _section(root: dict[str, object], name: str) -> dict[str, object]:
    if name not in root:
        return {}
    return expect_table(root[name], name)


def _parse_server(root: dict[str, object]) -> ServerConfig:
    table = _section(root, "server")
    reject_unknown_keys(table, _SERVER_KEYS, "server")

    host = expect_nonempty_str(table.get("host", "127.0.0.1"), "server.host")
    if any(char.isspace() for char in host):
        raise TomlValueError("server.host: must not contain whitespace")
    port = expect_int(table.get("port", 8000), "server.port", minimum=1, maximum=65535)
    return ServerConfig(host=host, port=port)


def _parse_templates(root: dict[str, object], config_dir: Path) -> TemplatesConfig:
    table = _section(root, "templates")
    reject_unknown_keys(table, _TEMPLATES_KEYS, "templates")

    raw_directory = expect_nonempty_str(table.get("directory", "templates"), "templates.directory")
    directory = Path(raw_directory).expanduser()
    if not directory.is_absolute():
        directory = config_dir / directory
    return TemplatesConfig(directory=directory.resolve())


def _parse_queue(root: dict[str, object]) -> QueueConfig:
    table = _section(root, "queue")
    reject_unknown_keys(table, _QUEUE_KEYS, "queue")

    return QueueConfig(
        max_pending_total=expect_int(
            table.get("max_pending_total", 1000), "queue.max_pending_total", minimum=1
        ),
        max_pending_per_printer=expect_int(
            table.get("max_pending_per_printer", 100),
            "queue.max_pending_per_printer",
            minimum=1,
        ),
        max_zpl_bytes=expect_int(
            table.get("max_zpl_bytes", 131_072), "queue.max_zpl_bytes", minimum=1
        ),
        max_request_bytes=expect_int(
            table.get("max_request_bytes", 1_048_576),
            "queue.max_request_bytes",
            minimum=1,
        ),
        retained_jobs=expect_int(
            table.get("retained_jobs", 10_000), "queue.retained_jobs", minimum=0
        ),
        retention_seconds=expect_positive_float(
            table.get("retention_seconds", 3600.0), "queue.retention_seconds"
        ),
    )


def _parse_auth(root: dict[str, object], config_dir: Path) -> AuthConfig:
    table = _section(root, "auth")
    reject_unknown_keys(table, _AUTH_KEYS, "auth")

    raw_path = expect_nonempty_str(table.get("keys_file", "api_keys.toml"), "auth.keys_file")
    keys_file = Path(raw_path).expanduser()
    if not keys_file.is_absolute():
        keys_file = config_dir / keys_file
    return AuthConfig(keys_file=keys_file.resolve())


def _parse_printers(root: dict[str, object]) -> tuple[PrinterConfig, ...]:
    raw_printers = root.get("printers", [])
    if not isinstance(raw_printers, list):
        raise TomlValueError("printers: expected an array of tables")

    printers: list[PrinterConfig] = []
    seen_ids: set[str] = set()

    for index, item in enumerate(raw_printers):
        path = f"printers[{index}]"
        table = expect_table(item, path)
        reject_unknown_keys(table, _PRINTER_KEYS, path)

        printer_id = expect_id(require_key(table, "id", path), f"{path}.id")
        if printer_id in seen_ids:
            raise TomlValueError(f"{path}.id: duplicate printer id {printer_id!r}")
        seen_ids.add(printer_id)

        name = expect_nonempty_str(table.get("name", printer_id), f"{path}.name")
        if not name.strip():
            raise TomlValueError(f"{path}.name: must not be blank")

        backend_value = expect_nonempty_str(require_key(table, "backend", path), f"{path}.backend")
        if backend_value != "usb":
            raise TomlValueError(
                f"{path}.backend: unsupported backend {backend_value!r}; only 'usb' is available"
            )
        backend: BackendName = "usb"

        vendor_id = expect_int(
            require_key(table, "vendor_id", path),
            f"{path}.vendor_id",
            minimum=0,
            maximum=0xFFFF,
        )
        product_id = expect_int(
            require_key(table, "product_id", path),
            f"{path}.product_id",
            minimum=0,
            maximum=0xFFFF,
        )

        serial: str | None = None
        if "serial" in table:
            serial = expect_nonempty_str(table["serial"], f"{path}.serial")
            if serial != serial.strip():
                raise TomlValueError(f"{path}.serial: must not have leading or trailing whitespace")
            if len(serial) > _SERIAL_MAX_LENGTH or any(
                ord(char) < 0x20 or ord(char) == 0x7F for char in serial
            ):
                raise TomlValueError(
                    f"{path}.serial: must be 1-{_SERIAL_MAX_LENGTH} printable characters"
                )

        usb_port: str | None = None
        if "usb_port" in table:
            usb_port = expect_nonempty_str(table["usb_port"], f"{path}.usb_port")
            if _USB_PORT_PATTERN.fullmatch(usb_port) is None:
                raise TomlValueError(
                    f"{path}.usb_port: expected a USB port path such as '3-4' or '1-1.4'"
                )

        poll_interval_seconds = expect_positive_float(
            table.get("poll_interval_seconds", 2.0), f"{path}.poll_interval_seconds"
        )
        write_timeout_seconds = expect_positive_float(
            table.get("write_timeout_seconds", 30.0), f"{path}.write_timeout_seconds"
        )
        media = _parse_media(table, path) if "media" in table else None
        cutter = _parse_cutter(table, path) if "cutter" in table else None

        printers.append(
            PrinterConfig(
                id=printer_id,
                name=name,
                backend=backend,
                vendor_id=vendor_id,
                product_id=product_id,
                serial=serial,
                usb_port=usb_port,
                poll_interval_seconds=poll_interval_seconds,
                write_timeout_seconds=write_timeout_seconds,
                media=media,
                cutter=cutter,
            )
        )

    return tuple(printers)


def _parse_cutter(printer_table: dict[str, object], printer_path: str) -> CutterConfig:
    path = f"{printer_path}.cutter"
    table = expect_table(printer_table["cutter"], path)
    reject_unknown_keys(table, _CUTTER_KEYS, path)
    enabled = expect_bool(require_key(table, "enabled", path), f"{path}.enabled")
    return CutterConfig(enabled=enabled)


def _parse_media(printer_table: dict[str, object], printer_path: str) -> MediaConfig:
    path = f"{printer_path}.media"
    table = expect_table(printer_table["media"], path)
    reject_unknown_keys(table, _MEDIA_KEYS, path)

    tracking_text = expect_nonempty_str(require_key(table, "tracking", path), f"{path}.tracking")
    try:
        tracking = MediaTracking(tracking_text)
    except ValueError as exc:
        raise TomlValueError(
            f"{path}.tracking: expected one of 'gap', 'mark', or 'continuous'"
        ) from exc

    width_mm = expect_positive_float(require_key(table, "width_mm", path), f"{path}.width_mm")
    height_mm = expect_positive_float(require_key(table, "height_mm", path), f"{path}.height_mm")
    dpmm = expect_int(require_key(table, "dpmm", path), f"{path}.dpmm", minimum=1, maximum=64)

    gap_mm: float | None = None
    if "gap_mm" in table:
        gap_mm = expect_nonnegative_float(table["gap_mm"], f"{path}.gap_mm")

    label_top_dots: int | None = None
    if "label_top_dots" in table:
        label_top_dots = expect_int(
            table["label_top_dots"],
            f"{path}.label_top_dots",
            minimum=-120,
            maximum=120,
        )

    left_shift_dots: int | None = None
    if "left_shift_dots" in table:
        left_shift_dots = expect_int(
            table["left_shift_dots"],
            f"{path}.left_shift_dots",
            minimum=-9999,
            maximum=9999,
        )

    return MediaConfig(
        tracking=tracking,
        width_mm=width_mm,
        height_mm=height_mm,
        dpmm=dpmm,
        gap_mm=gap_mm,
        label_top_dots=label_top_dots,
        left_shift_dots=left_shift_dots,
    )
