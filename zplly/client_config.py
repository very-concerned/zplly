"""Load CLI client defaults from the XDG config directory."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from zplly._toml import (
    TomlValueError,
    expect_nonempty_str,
    expect_table,
    reject_unknown_keys,
)
from zplly.errors import ClientConfigError

_CLIENT_KEYS = frozenset({"server", "printer", "api_key"})
_ROOT_KEYS = frozenset({"client"})


@dataclass(frozen=True, slots=True)
class ClientConfig:
    """Defaults for CLI commands that talk to a running zplly server."""

    server: str | None = None
    printer: str | None = None
    api_key: str | None = None
    source_path: Path | None = None


def default_client_config_path() -> Path:
    """Return ``$XDG_CONFIG_HOME/zplly/config.toml`` or the ~/.config fallback."""
    xdg_config_home = os.environ.get("XDG_CONFIG_HOME")
    if xdg_config_home:
        base = Path(xdg_config_home).expanduser()
        if base.is_absolute():
            return base / "zplly" / "config.toml"
    return Path.home() / ".config" / "zplly" / "config.toml"


def normalize_server_url(value: str) -> str:
    """Validate an http(s) server URL and strip trailing slashes."""
    if not value or any(char.isspace() for char in value):
        raise ValueError("must be a non-empty URL without whitespace")
    parts = urlsplit(value)
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        raise ValueError("must be an http:// or https:// URL with a host")
    if parts.query or parts.fragment:
        raise ValueError("must not include a query string or fragment")
    return value.rstrip("/")


def load_client_config(path: Path | None = None) -> ClientConfig:
    """Load client defaults from an explicit path or the default XDG location.

    The default XDG file is optional: if it does not exist, an empty
    :class:`ClientConfig` is returned. An explicitly supplied path must exist.
    """
    explicit = path is not None
    config_path = path.expanduser() if path is not None else default_client_config_path()

    try:
        raw_bytes = config_path.read_bytes()
    except FileNotFoundError as exc:
        if explicit:
            raise ClientConfigError(f"{config_path}: client config file does not exist") from exc
        return ClientConfig()
    except OSError as exc:
        detail = exc.strerror or str(exc)
        raise ClientConfigError(f"{config_path}: cannot read client config: {detail}") from exc

    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ClientConfigError(f"{config_path}: client config is not valid UTF-8") from exc

    try:
        parsed: object = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ClientConfigError(f"{config_path}: invalid TOML: {exc}") from exc

    try:
        return _parse_client_config(parsed, config_path.resolve())
    except TomlValueError as exc:
        raise ClientConfigError(f"{config_path}: {exc}") from exc


def _parse_client_config(parsed: object, source_path: Path) -> ClientConfig:
    root = expect_table(parsed, "config")
    reject_unknown_keys(root, _ROOT_KEYS, "config")
    if "client" not in root:
        return ClientConfig(source_path=source_path)

    table = expect_table(root["client"], "client")
    reject_unknown_keys(table, _CLIENT_KEYS, "client")

    server: str | None = None
    if "server" in table:
        raw_server = expect_nonempty_str(table["server"], "client.server")
        try:
            server = normalize_server_url(raw_server)
        except ValueError as exc:
            raise TomlValueError(f"client.server: {exc}") from exc

    printer: str | None = None
    if "printer" in table:
        printer = expect_nonempty_str(table["printer"], "client.printer")

    api_key: str | None = None
    if "api_key" in table:
        api_key = expect_nonempty_str(table["api_key"], "client.api_key")
        if any(char.isspace() for char in api_key):
            raise TomlValueError("client.api_key: must not contain whitespace")

    return ClientConfig(
        server=server,
        printer=printer,
        api_key=api_key,
        source_path=source_path,
    )
