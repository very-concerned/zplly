"""API key generation, hashing, storage, and verification."""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import os
import re
import secrets
import tempfile
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from zplly._toml import (
    TomlValueError,
    expect_nonempty_str,
    expect_table,
    reject_unknown_keys,
    require_key,
)
from zplly.errors import AuthConfigError

_KEY_NAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_HASH_PATTERN = re.compile(r"sha256\$[0-9a-f]{64}")
_KEY_PREFIX = "zplly_"
_HASH_PREFIX = "sha256$"
_ROOT_KEYS = frozenset({"keys"})
_RECORD_KEYS = frozenset({"name", "hash", "scopes"})


class Scope(StrEnum):
    PRINT = "print"
    READ = "read"
    ADMIN = "admin"


@dataclass(frozen=True, slots=True)
class ApiKeyRecord:
    """A stored API key; only the hash of the token is kept."""

    name: str
    key_hash: str
    scopes: tuple[Scope, ...]


@dataclass(frozen=True, slots=True)
class ApiKeyIdentity:
    """The authenticated key identity attached to a request."""

    name: str
    scopes: frozenset[Scope]

    def allows(self, scope: Scope) -> bool:
        return Scope.ADMIN in self.scopes or scope in self.scopes


class ApiKeyStore:
    """In-memory lookup table of hashed API keys."""

    def __init__(self, records: Sequence[ApiKeyRecord] = ()) -> None:
        self._records = tuple(records)

    def __len__(self) -> int:
        return len(self._records)

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(record.name for record in self._records)

    def authenticate(self, token: str) -> ApiKeyIdentity | None:
        if not token:
            return None
        presented_hash = hash_api_key(token)
        matched: ApiKeyRecord | None = None
        # Compare against every record so timing does not reveal key order.
        for record in self._records:
            if hmac.compare_digest(record.key_hash, presented_hash):
                matched = record
        if matched is None:
            return None
        return ApiKeyIdentity(name=matched.name, scopes=frozenset(matched.scopes))


def generate_api_key() -> str:
    """Generate a high-entropy bearer token."""
    return _KEY_PREFIX + secrets.token_urlsafe(32)


def hash_api_key(token: str) -> str:
    """Return the stored form of an API token."""
    return _HASH_PREFIX + hashlib.sha256(token.encode("utf-8")).hexdigest()


def validate_key_name(name: str) -> str:
    if len(name) > 64 or _KEY_NAME_PATTERN.fullmatch(name) is None:
        raise ValueError("key name must be 1-64 characters of letters, digits, '.', '-' or '_'")
    return name


def create_key_record(
    name: str,
    scopes: Sequence[Scope],
) -> tuple[ApiKeyRecord, str]:
    """Create a new key record and its one-time plaintext token."""
    validated_name = validate_key_name(name)
    unique_scopes = tuple(dict.fromkeys(scopes))
    if not unique_scopes:
        raise ValueError("at least one scope is required")
    token = generate_api_key()
    record = ApiKeyRecord(
        name=validated_name,
        key_hash=hash_api_key(token),
        scopes=unique_scopes,
    )
    return record, token


def load_key_records(path: Path, *, missing_ok: bool = False) -> tuple[ApiKeyRecord, ...]:
    """Read and validate the hashed API-key file."""
    config_path = path.expanduser()
    try:
        raw_bytes = config_path.read_bytes()
    except FileNotFoundError as exc:
        if missing_ok:
            return ()
        raise AuthConfigError(
            f"{config_path}: API keys file does not exist; create a key with "
            "`zplly apikey create --config <server-config>`"
        ) from exc
    except OSError as exc:
        detail = exc.strerror or str(exc)
        raise AuthConfigError(f"{config_path}: cannot read API keys file: {detail}") from exc

    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise AuthConfigError(f"{config_path}: API keys file is not valid UTF-8") from exc

    try:
        parsed: object = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise AuthConfigError(f"{config_path}: invalid TOML: {exc}") from exc

    try:
        return _parse_key_records(parsed)
    except TomlValueError as exc:
        raise AuthConfigError(f"{config_path}: {exc}") from exc


def load_key_store(path: Path) -> ApiKeyStore:
    return ApiKeyStore(load_key_records(path))


def write_key_records(path: Path, records: Sequence[ApiKeyRecord]) -> None:
    """Atomically write records as a 0600 TOML key file."""
    destination = path.expanduser()
    for record in records:
        validate_key_name(record.name)
        if _HASH_PATTERN.fullmatch(record.key_hash) is None:
            raise ValueError(f"invalid stored hash for key {record.name!r}")
        if not record.scopes:
            raise ValueError(f"key {record.name!r} must have at least one scope")

    lines = [
        "# Hashed API keys managed by `zplly apikey`.",
        "# Keep this file readable only by the zplly service user (mode 0600).",
        "",
    ]
    for record in records:
        scopes = ", ".join(f'"{scope.value}"' for scope in record.scopes)
        lines.extend(
            [
                "[[keys]]",
                f'name = "{record.name}"',
                f'hash = "{record.key_hash}"',
                f"scopes = [{scopes}]",
                "",
            ]
        )
    content = "\n".join(lines)

    if not destination.parent.is_dir():
        raise AuthConfigError(f"{destination}: parent directory does not exist")

    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=destination.parent,
            prefix=f".{destination.name}.",
            suffix=".tmp",
            delete=False,
        ) as temp_file:
            temp_path = Path(temp_file.name)
            temp_file.write(content)
            temp_file.flush()
            os.fsync(temp_file.fileno())
        temp_path.chmod(0o600)
        temp_path.replace(destination)
        temp_path = None
    except OSError as exc:
        detail = exc.strerror or str(exc)
        raise AuthConfigError(f"{destination}: cannot write API keys file: {detail}") from exc
    finally:
        if temp_path is not None:
            with contextlib.suppress(OSError):
                temp_path.unlink(missing_ok=True)


def _parse_key_records(parsed: object) -> tuple[ApiKeyRecord, ...]:
    root = expect_table(parsed, "api_keys")
    reject_unknown_keys(root, _ROOT_KEYS, "api_keys")
    raw_keys = root.get("keys", [])
    if not isinstance(raw_keys, list):
        raise TomlValueError("keys: expected an array of tables")

    records: list[ApiKeyRecord] = []
    seen_names: set[str] = set()
    for index, item in enumerate(raw_keys):
        path = f"keys[{index}]"
        table = expect_table(item, path)
        reject_unknown_keys(table, _RECORD_KEYS, path)

        name = expect_nonempty_str(require_key(table, "name", path), f"{path}.name")
        try:
            validate_key_name(name)
        except ValueError as exc:
            raise TomlValueError(f"{path}.name: {exc}") from exc
        if name in seen_names:
            raise TomlValueError(f"{path}.name: duplicate key name {name!r}")
        seen_names.add(name)

        key_hash = expect_nonempty_str(require_key(table, "hash", path), f"{path}.hash")
        if _HASH_PATTERN.fullmatch(key_hash) is None:
            raise TomlValueError(
                f"{path}.hash: expected sha256$ followed by 64 lowercase hex characters"
            )

        scopes = _parse_scopes(require_key(table, "scopes", path), f"{path}.scopes")
        records.append(ApiKeyRecord(name=name, key_hash=key_hash, scopes=scopes))

    return tuple(records)


def _parse_scopes(value: object, path: str) -> tuple[Scope, ...]:
    if not isinstance(value, list):
        raise TomlValueError(f"{path}: expected an array of scopes")
    if not value:
        raise TomlValueError(f"{path}: must contain at least one scope")

    scopes: list[Scope] = []
    for index, item in enumerate(value):
        text = expect_nonempty_str(item, f"{path}[{index}]")
        try:
            scope = Scope(text)
        except ValueError as exc:
            raise TomlValueError(
                f"{path}[{index}]: unknown scope {text!r}; expected print, read, or admin"
            ) from exc
        if scope in scopes:
            raise TomlValueError(f"{path}: duplicate scope {text!r}")
        scopes.append(scope)
    return tuple(scopes)
