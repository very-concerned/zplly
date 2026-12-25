"""Compile ZPL templates and render placeholder data safely into field data.

Placeholders are only allowed inside ``^FD`` and ``^FV`` field-data payloads.
Fields that contain placeholders are rewritten to use ZPL's ``^FH`` hexadecimal
field escaping, so substituted values cannot terminate a field or introduce ZPL
commands.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from zplly.errors import (
    InvalidFieldValueError,
    MissingFieldValueError,
    RenderedTooLargeError,
    ZplSyntaxError,
)

type FieldCommand = Literal["^FD", "^FV"]

_IDENTIFIER_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_FIELD_COMMANDS: tuple[FieldCommand, FieldCommand] = ("^FD", "^FV")
_INDICATOR_CANDIDATES = (
    "_",
    "|",
    "!",
    "?",
    ":",
    ";",
    "@",
    "#",
    "%",
    "*",
    "+",
    "=",
    "/",
    "<",
    ">",
    "[",
    "]",
    "(",
    ")",
    "'",
    '"',
    "-",
    ".",
)


@dataclass(frozen=True, slots=True)
class TextPiece:
    """Literal text inside a field-data payload."""

    text: str


@dataclass(frozen=True, slots=True)
class ValuePiece:
    """A placeholder inside a field-data payload."""

    name: str


type FieldPiece = TextPiece | ValuePiece


@dataclass(frozen=True, slots=True)
class Field:
    """A compiled ``^FD`` or ``^FV`` field."""

    command: FieldCommand
    pieces: tuple[FieldPiece, ...]
    has_placeholders: bool


@dataclass(frozen=True, slots=True)
class LiteralZpl:
    """Literal ZPL outside field-data payloads."""

    text: str


type ZplPart = LiteralZpl | Field


@dataclass(frozen=True, slots=True)
class CompiledZpl:
    """A parsed ZPL template ready to be rendered with request data."""

    parts: tuple[ZplPart, ...]
    placeholders: tuple[str, ...]


def compile_zpl(zpl: str) -> CompiledZpl:
    """Parse a template and validate placeholder syntax and placement.

    Raises:
        ZplSyntaxError: if the template contains NUL bytes, placeholders outside
            field data, malformed placeholders, or malformed field data.
    """
    nul_index = zpl.find("\x00")
    if nul_index != -1:
        raise ZplSyntaxError(f"NUL byte at {_location(zpl, nul_index)} is not allowed")

    parts: list[ZplPart] = []
    placeholders: list[str] = []
    seen: set[str] = set()
    literal_buffer: list[str] = []

    def flush_literal() -> None:
        if literal_buffer:
            parts.append(LiteralZpl("".join(literal_buffer)))
            literal_buffer.clear()

    index = 0
    length = len(zpl)
    while index < length:
        if zpl.startswith("${", index):
            raise ZplSyntaxError(
                f"placeholder outside field data at {_location(zpl, index)}; "
                "placeholders are only allowed inside ^FD or ^FV fields"
            )

        command = _field_command_at(zpl, index)
        if command is not None:
            flush_literal()
            field, index = _compile_field(zpl, index, command, seen, placeholders)
            parts.append(field)
            continue

        literal_buffer.append(zpl[index])
        index += 1

    flush_literal()
    return CompiledZpl(parts=tuple(parts), placeholders=tuple(placeholders))


def render_zpl(
    compiled: CompiledZpl,
    data: Mapping[str, object],
    *,
    max_bytes: int | None = None,
) -> bytes:
    """Render compiled ZPL with ``data`` and return UTF-8 bytes.

    Extra data keys are ignored. Values are converted to text, validated, and
    escaped inside the field data; they are never parsed as template syntax.

    Raises:
        MissingFieldValueError: if a placeholder has no value.
        InvalidFieldValueError: if a value is not a supported scalar, is not
            finite, or contains control characters.
        RenderedTooLargeError: if ``max_bytes`` is set and the result exceeds it.
    """
    output = bytearray()
    for part in compiled.parts:
        if isinstance(part, LiteralZpl):
            output += part.text.encode("utf-8")
        else:
            _render_field(part, data, output)

    if max_bytes is not None and len(output) > max_bytes:
        raise RenderedTooLargeError(len(output), max_bytes)
    return bytes(output)


def _field_command_at(zpl: str, index: int) -> FieldCommand | None:
    for command in _FIELD_COMMANDS:
        if zpl.startswith(command, index):
            return command
    return None


def _compile_field(
    zpl: str,
    start: int,
    command: FieldCommand,
    seen: set[str],
    placeholders: list[str],
) -> tuple[Field, int]:
    pieces: list[FieldPiece] = []
    text_buffer: list[str] = []
    has_placeholders = False
    index = start + len(command)
    length = len(zpl)

    def flush_text() -> None:
        if text_buffer:
            pieces.append(TextPiece("".join(text_buffer)))
            text_buffer.clear()

    while index < length:
        char = zpl[index]

        if char == "^":
            if zpl.startswith("^FS", index):
                flush_text()
                return (
                    Field(
                        command=command,
                        pieces=tuple(pieces),
                        has_placeholders=has_placeholders,
                    ),
                    index + 3,
                )
            raise ZplSyntaxError(
                f"unexpected '^' inside {command} field data at {_location(zpl, index)}; "
                "expected ^FS"
            )

        if char == "~":
            raise ZplSyntaxError(
                f"control prefix '~' inside {command} field data at {_location(zpl, index)} "
                "is not supported; escape it with ^FH in static template text"
            )

        if char == "$":
            if zpl.startswith("$$", index):
                text_buffer.append("$")
                index += 2
                continue
            if zpl.startswith("${", index):
                close_index = zpl.find("}", index + 2)
                if close_index == -1:
                    raise ZplSyntaxError(f"unterminated placeholder at {_location(zpl, index)}")
                name = zpl[index + 2 : close_index]
                if _IDENTIFIER_PATTERN.fullmatch(name) is None:
                    raise ZplSyntaxError(
                        f"invalid placeholder name {name!r} at {_location(zpl, index)}; "
                        "expected ${identifier}"
                    )
                flush_text()
                pieces.append(ValuePiece(name))
                has_placeholders = True
                if name not in seen:
                    seen.add(name)
                    placeholders.append(name)
                index = close_index + 1
                continue

        text_buffer.append(char)
        index += 1

    raise ZplSyntaxError(
        f"unterminated {command} field data starting at {_location(zpl, start)}; expected ^FS"
    )


def _render_field(field: Field, data: Mapping[str, object], output: bytearray) -> None:
    static_text = "".join(piece.text for piece in field.pieces if isinstance(piece, TextPiece))

    if not field.has_placeholders:
        output += field.command.encode("ascii")
        output += static_text.encode("utf-8")
        output += b"^FS"
        return

    indicator = next(
        (candidate for candidate in _INDICATOR_CANDIDATES if candidate not in static_text),
        None,
    )
    escape_static = indicator is None
    if indicator is None:
        indicator = "_"

    output += f"^FH{indicator}{field.command}".encode("ascii")

    for piece in field.pieces:
        if isinstance(piece, TextPiece):
            text = piece.text.replace(indicator, f"{indicator}5F") if escape_static else piece.text
            output += text.encode("utf-8")
            continue

        if piece.name not in data:
            raise MissingFieldValueError(piece.name)
        text = _format_scalar(piece.name, data[piece.name])
        output += _encode_field_value(text, indicator)

    output += b"^FS"


def _format_scalar(name: str, value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        if any(ord(char) < 0x20 or ord(char) == 0x7F for char in value):
            raise InvalidFieldValueError(
                name,
                "control characters (including newlines and tabs) are not supported",
            )
        return value
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise InvalidFieldValueError(name, "number must be finite")
        return str(value)
    raise InvalidFieldValueError(
        name,
        "expected a string, integer, finite number, or boolean",
    )


def _encode_field_value(value: str, indicator: str) -> bytes:
    indicator_byte = ord(indicator)
    special_bytes = {0x5E, 0x7E, 0x5C, indicator_byte}  # ^, ~, \, indicator
    encoded = bytearray()
    for byte in value.encode("utf-8"):
        if byte in special_bytes:
            encoded += f"{indicator}{byte:02X}".encode("ascii")
        else:
            encoded.append(byte)
    return bytes(encoded)


def _location(source: str, offset: int) -> str:
    line = source.count("\n", 0, offset) + 1
    last_newline = source.rfind("\n", 0, offset)
    column = offset - last_newline
    return f"line {line}, column {column}"
