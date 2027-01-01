"""Typed validation helpers for data returned by :mod:`tomllib`."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping

_ID_PATTERN = re.compile(r"[a-z0-9][a-z0-9_-]*")


class TomlValueError(ValueError):
    """A parsed TOML value did not have the expected shape or value."""


def expect_table(value: object, path: str) -> dict[str, object]:
    """Return a copy of a TOML table with typed keys and unknown values erased to object."""
    if not isinstance(value, Mapping):
        raise TomlValueError(f"{path}: expected a table")

    result: dict[str, object] = {}
    for key, item in value.items():
        if not isinstance(key, str):
            raise TomlValueError(f"{path}: table keys must be strings")
        item_value: object = item
        result[key] = item_value
    return result


def reject_unknown_keys(table: Mapping[str, object], allowed: frozenset[str], path: str) -> None:
    unknown = sorted(set(table) - allowed)
    if unknown:
        names = ", ".join(repr(name) for name in unknown)
        raise TomlValueError(f"{path}: unknown key(s): {names}")


def require_key(table: Mapping[str, object], key: str, path: str) -> object:
    if key not in table:
        raise TomlValueError(f"{path}.{key}: missing required key")
    return table[key]


def expect_str(value: object, path: str) -> str:
    if not isinstance(value, str):
        raise TomlValueError(f"{path}: expected a string")
    return value


def expect_bool(value: object, path: str) -> bool:
    if not isinstance(value, bool):
        raise TomlValueError(f"{path}: expected a boolean")
    return value


def expect_nonempty_str(value: object, path: str) -> str:
    text = expect_str(value, path)
    if not text:
        raise TomlValueError(f"{path}: must not be empty")
    return text


def expect_id(value: object, path: str) -> str:
    text = expect_nonempty_str(value, path)
    if len(text) > 64 or _ID_PATTERN.fullmatch(text) is None:
        raise TomlValueError(
            f"{path}: must be 1-64 characters of lowercase letters, digits, '-' or '_'"
        )
    return text


def expect_int(
    value: object,
    path: str,
    *,
    minimum: int | None = None,
    maximum: int | None = None,
) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TomlValueError(f"{path}: expected an integer")
    if minimum is not None and value < minimum:
        raise TomlValueError(f"{path}: must be at least {minimum}")
    if maximum is not None and value > maximum:
        raise TomlValueError(f"{path}: must be at most {maximum}")
    return value


def _expect_number(value: object, path: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise TomlValueError(f"{path}: expected a number")
    return float(value)


def expect_positive_float(value: object, path: str) -> float:
    number = _expect_number(value, path)
    if not math.isfinite(number) or number <= 0:
        raise TomlValueError(f"{path}: must be a finite number greater than 0")
    return number


def expect_nonnegative_float(value: object, path: str) -> float:
    number = _expect_number(value, path)
    if not math.isfinite(number) or number < 0:
        raise TomlValueError(f"{path}: must be a finite number greater than or equal to 0")
    return number
