"""Load ZPL templates from TOML files."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from zplly._toml import (
    TomlValueError,
    expect_id,
    expect_str,
    expect_table,
    reject_unknown_keys,
    require_key,
)
from zplly.errors import TemplateError, ZplSyntaxError
from zplly.rendering import CompiledZpl, compile_zpl

_TEMPLATE_KEYS = frozenset({"name", "description", "zpl"})
_TEMPLATE_FILENAME_PATTERN = re.compile(r"[a-z0-9][a-z0-9_-]*")


@dataclass(frozen=True, slots=True)
class Template:
    """A validated ZPL template loaded from a TOML file."""

    id: str
    name: str
    description: str | None
    zpl: str
    compiled: CompiledZpl
    source_path: Path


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
    name = expect_str(table.get("name", template_id), "template.name")
    if not name.strip():
        raise TomlValueError("template.name: must not be blank")

    description: str | None = None
    if "description" in table:
        description = expect_str(table["description"], "template.description")

    zpl = expect_str(require_key(table, "zpl", "template"), "template.zpl")
    if not zpl.strip():
        raise TomlValueError("template.zpl: must not be empty")

    xa_index = zpl.find("^XA")
    xz_index = zpl.find("^XZ", xa_index + 3) if xa_index != -1 else -1
    if xa_index == -1 or xz_index == -1:
        raise TomlValueError("template.zpl: must contain a ^XA ... ^XZ label")

    try:
        compiled = compile_zpl(zpl)
    except ZplSyntaxError as exc:
        raise TomlValueError(f"template.zpl: {exc}") from exc

    return Template(
        id=template_id,
        name=name,
        description=description,
        zpl=zpl,
        compiled=compiled,
        source_path=path.resolve(),
    )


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
