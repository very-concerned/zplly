"""Load, validate, and persist ZPL templates stored as TOML files."""

from __future__ import annotations

import contextlib
import os
import re
import tempfile
import threading
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from zplly._toml import (
    TomlValueError,
    expect_id,
    expect_nonnegative_float,
    expect_positive_float,
    expect_str,
    expect_table,
    reject_unknown_keys,
    require_key,
)
from zplly.errors import (
    TemplateError,
    TemplateExistsError,
    TemplateNotFoundError,
    TemplateStorageError,
    TemplateValidationError,
    ZplSyntaxError,
)
from zplly.rendering import CompiledZpl, compile_zpl

_TEMPLATE_KEYS = frozenset({"name", "description", "zpl", "width_mm", "height_mm", "gap_mm"})
_TEMPLATE_FILENAME_PATTERN = re.compile(r"[a-z0-9][a-z0-9_-]*")


@dataclass(frozen=True, slots=True)
class Template:
    """A validated ZPL template loaded from a TOML file or the API."""

    id: str
    name: str
    description: str | None
    zpl: str
    compiled: CompiledZpl
    source_path: Path
    width_mm: float | None = None
    height_mm: float | None = None
    gap_mm: float | None = None


def load_templates(directory: Path) -> dict[str, Template]:
    """Load every top-level ``*.toml`` template in ``directory``, ordered by ID.

    Hidden files and non-TOML files are ignored.

    Raises:
        TemplateError: if the directory is missing/invalid or any template is
            invalid.
    """
    directory = directory.expanduser()
    if not directory.exists():
        raise TemplateError(f"{directory}: templates directory does not exist")
    if not directory.is_dir():
        raise TemplateError(f"{directory}: templates path is not a directory")

    try:
        paths = sorted(
            path
            for path in directory.iterdir()
            if path.is_file() and path.suffix == ".toml" and not path.name.startswith(".")
        )
    except OSError as exc:
        detail = exc.strerror or str(exc)
        raise TemplateError(f"{directory}: cannot list templates directory: {detail}") from exc

    templates: dict[str, Template] = {}
    for path in paths:
        template = load_template(path)
        if template.id in templates:
            raise TemplateError(f"{path}: duplicate template id {template.id!r}")
        templates[template.id] = template
    return templates


def load_template(path: Path) -> Template:
    """Read and validate a single template TOML file."""
    path = path.expanduser()
    try:
        raw_bytes = path.read_bytes()
    except OSError as exc:
        detail = exc.strerror or str(exc)
        raise TemplateError(f"{path}: cannot read template: {detail}") from exc

    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise TemplateError(f"{path}: template file is not valid UTF-8") from exc

    try:
        parsed: object = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise TemplateError(f"{path}: invalid TOML: {exc}") from exc

    try:
        return _parse_template(parsed, path)
    except TomlValueError as exc:
        raise TemplateError(f"{path}: {exc}") from exc


def _parse_template(parsed: object, path: Path) -> Template:
    table = expect_table(parsed, "template")
    reject_unknown_keys(table, _TEMPLATE_KEYS, "template")

    template_id = _template_id_from_filename(path)
    return _build_template(
        template_id,
        name=table.get("name", template_id),
        description=table.get("description"),
        zpl=require_key(table, "zpl", "template"),
        width_mm=table.get("width_mm"),
        height_mm=table.get("height_mm"),
        gap_mm=table.get("gap_mm"),
        source_path=path.resolve(),
    )


def _build_template(
    template_id: str,
    *,
    name: object,
    description: object,
    zpl: object,
    width_mm: object,
    height_mm: object,
    gap_mm: object,
    source_path: Path,
) -> Template:
    validated_id = expect_id(template_id, "template id")
    resolved_name = validated_id if name is None else name
    template_name = expect_str(resolved_name, "template.name")
    if not template_name.strip():
        raise TomlValueError("template.name: must not be blank")

    template_description: str | None = None
    if description is not None:
        template_description = expect_str(description, "template.description")

    width: float | None = None
    if width_mm is not None:
        width = expect_positive_float(width_mm, "template.width_mm")
    height: float | None = None
    if height_mm is not None:
        height = expect_positive_float(height_mm, "template.height_mm")
    gap: float | None = None
    if gap_mm is not None:
        gap = expect_nonnegative_float(gap_mm, "template.gap_mm")

    template_zpl = expect_str(zpl, "template.zpl")
    if not template_zpl.strip():
        raise TomlValueError("template.zpl: must not be empty")

    xa_index = template_zpl.find("^XA")
    xz_index = template_zpl.find("^XZ", xa_index + 3) if xa_index != -1 else -1
    if xa_index == -1 or xz_index == -1:
        raise TomlValueError("template.zpl: must contain a ^XA ... ^XZ label")

    try:
        compiled = compile_zpl(template_zpl)
    except ZplSyntaxError as exc:
        raise TomlValueError(f"template.zpl: {exc}") from exc

    return Template(
        id=validated_id,
        name=template_name,
        description=template_description,
        zpl=template_zpl,
        compiled=compiled,
        source_path=source_path,
        width_mm=width,
        height_mm=height,
        gap_mm=gap,
    )


class TemplateStore:
    """Thread-safe in-memory template map backed by TOML files for mutations."""

    def __init__(
        self,
        directory: Path,
        templates: Mapping[str, Template] | None = None,
    ) -> None:
        self.directory = directory.expanduser().resolve()
        self._templates: dict[str, Template] = dict(templates or {})
        self._lock = threading.RLock()

    def list_templates(self) -> list[Template]:
        with self._lock:
            return sorted(self._templates.values(), key=lambda item: item.id)

    def get(self, template_id: str) -> Template | None:
        with self._lock:
            return self._templates.get(template_id)

    def snapshot(self) -> Mapping[str, Template]:
        with self._lock:
            return dict(self._templates)

    def create_template(
        self,
        template_id: str,
        *,
        name: str | None = None,
        description: str | None = None,
        zpl: str,
        width_mm: float | None = None,
        height_mm: float | None = None,
        gap_mm: float | None = None,
    ) -> Template:
        with self._lock:
            validated_id = _validate_template_id(template_id)
            if validated_id in self._templates:
                raise TemplateExistsError(validated_id)
            template = self._validated_template(
                validated_id,
                name=name,
                description=description,
                zpl=zpl,
                width_mm=width_mm,
                height_mm=height_mm,
                gap_mm=gap_mm,
            )
            _write_template_file(self._template_path(validated_id), template)
            self._templates[validated_id] = template
            return template

    def update_template(
        self,
        template_id: str,
        *,
        name: str | None = None,
        description: str | None = None,
        zpl: str,
        width_mm: float | None = None,
        height_mm: float | None = None,
        gap_mm: float | None = None,
    ) -> Template:
        with self._lock:
            if template_id not in self._templates:
                raise TemplateNotFoundError(template_id)
            template = self._validated_template(
                template_id,
                name=name,
                description=description,
                zpl=zpl,
                width_mm=width_mm,
                height_mm=height_mm,
                gap_mm=gap_mm,
            )
            _write_template_file(self._template_path(template_id), template)
            self._templates[template_id] = template
            return template

    def delete_template(self, template_id: str) -> None:
        with self._lock:
            if template_id not in self._templates:
                raise TemplateNotFoundError(template_id)
            path = self._template_path(template_id)
            try:
                path.unlink(missing_ok=True)
            except OSError as exc:
                detail = exc.strerror or str(exc)
                raise TemplateStorageError(f"{path}: cannot remove template: {detail}") from exc
            del self._templates[template_id]

    def _template_path(self, template_id: str) -> Path:
        return self.directory / f"{template_id}.toml"

    def _validated_template(
        self,
        template_id: str,
        *,
        name: str | None,
        description: str | None,
        zpl: str,
        width_mm: float | None,
        height_mm: float | None,
        gap_mm: float | None,
    ) -> Template:
        try:
            return _build_template(
                template_id,
                name=name,
                description=description,
                zpl=zpl,
                width_mm=width_mm,
                height_mm=height_mm,
                gap_mm=gap_mm,
                source_path=self._template_path(template_id).resolve(),
            )
        except TomlValueError as exc:
            raise TemplateValidationError(str(exc)) from exc


def _validate_template_id(template_id: str) -> str:
    try:
        return expect_id(template_id, "template id")
    except TomlValueError as exc:
        raise TemplateValidationError(str(exc)) from exc


def _write_template_file(path: Path, template: Template) -> None:
    directory = path.parent
    if not directory.is_dir():
        raise TemplateStorageError(f"{directory}: templates directory does not exist")

    content = _serialize_template(template)
    try:
        mode = path.stat().st_mode & 0o777
    except OSError:
        mode = 0o644

    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=directory,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temp_file:
            temp_path = Path(temp_file.name)
            temp_file.write(content)
            temp_file.flush()
            os.fsync(temp_file.fileno())
        temp_path.chmod(mode)
        temp_path.replace(path)
        temp_path = None
    except OSError as exc:
        detail = exc.strerror or str(exc)
        raise TemplateStorageError(f"{path}: cannot write template: {detail}") from exc
    finally:
        if temp_path is not None:
            with contextlib.suppress(OSError):
                temp_path.unlink(missing_ok=True)


def _serialize_template(template: Template) -> str:
    lines = [f"name = {_toml_string(template.name)}"]
    if template.description is not None:
        lines.append(f"description = {_toml_string(template.description)}")
    if template.width_mm is not None:
        lines.append(f"width_mm = {template.width_mm!r}")
    if template.height_mm is not None:
        lines.append(f"height_mm = {template.height_mm!r}")
    if template.gap_mm is not None:
        lines.append(f"gap_mm = {template.gap_mm!r}")
    lines.append(f"zpl = {_toml_zpl(template.zpl)}")
    return "\n".join(lines) + "\n"


def _toml_string(text: str) -> str:
    escaped: list[str] = []
    for char in text:
        code = ord(char)
        if char == "\\":
            escaped.append("\\\\")
        elif char == '"':
            escaped.append('\\"')
        elif char == "\b":
            escaped.append("\\b")
        elif char == "\t":
            escaped.append("\\t")
        elif char == "\n":
            escaped.append("\\n")
        elif char == "\f":
            escaped.append("\\f")
        elif char == "\r":
            escaped.append("\\r")
        elif code < 0x20 or code == 0x7F:
            escaped.append(f"\\u{code:04X}")
        else:
            escaped.append(char)
    return '"' + "".join(escaped) + '"'


def _toml_zpl(zpl: str) -> str:
    if (
        "\n" in zpl
        and "\r" not in zpl
        and "'''" not in zpl
        and not zpl.endswith("'")
        and all(
            char in {"\n", "\t"} or (0x20 <= ord(char) < 0x7F) or ord(char) >= 0xA0 for char in zpl
        )
    ):
        return "'''\n" + zpl + "'''"
    return _toml_string(zpl)


def _template_id_from_filename(path: Path) -> str:
    template_id = path.stem
    if _TEMPLATE_FILENAME_PATTERN.fullmatch(template_id) is None:
        raise TomlValueError(
            f"template filename {path.name!r}: ID must match "
            "[a-z0-9][a-z0-9_-]* (for example 'shipping.toml')"
        )
    try:
        return expect_id(template_id, "template id")
    except TomlValueError as exc:
        raise TomlValueError(f"template filename {path.name!r}: {exc}") from exc
