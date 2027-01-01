"""ZPL wrapping for cutter-enabled printers and batches.

Cutter-enabled printers are managed entirely through commands inside rendered
labels, with no standalone setup/restore format. Regular jobs explicitly select
tear-off mode. A batch can either select tear-off mode on every label, or (when
cutting is requested) select cutter mode on its first label, suppress cutting on
all but the final label, and let the final label trigger the single cut. This
keeps print mode deterministic per job, including after a partial or failed
batch write.
"""

from __future__ import annotations

from collections.abc import Sequence

from zplly.errors import CutterTemplateError

_MANAGED_COMMANDS = (b"^MM", b"^XB", b"^PQ", b"^CN", b"~JK")
_TEAR_OFF = b"\n^MMT,N"
_CUTTER = b"\n^MMC,N"
_SUPPRESS_CUT = b"\n^XB"


def prepare_standard_zpl(zpl: bytes) -> bytes:
    """Make a regular label explicitly tear-off on a cutter-enabled printer."""
    _reject_managed_commands(zpl, "template")
    if b"^XA" not in zpl:
        raise CutterTemplateError("template must contain a ^XA label")
    return zpl.replace(b"^XA", b"^XA" + _TEAR_OFF)


def combine_batch_zpl(items: Sequence[bytes], *, cut: bool) -> bytes:
    """Combine single-label ZPL items into one batch stream.

    With ``cut=True`` the last label triggers a single cutter cycle; with
    ``cut=False`` every label selects tear-off mode and no cut is triggered.
    """
    if not items:
        raise CutterTemplateError("batch must contain at least one label")

    output = bytearray()
    last_index = len(items) - 1
    for index, item in enumerate(items):
        context = f"batch item {index + 1}"
        _reject_managed_commands(item, context)

        xa_index = item.find(b"^XA")
        xz_index = item.find(b"^XZ")
        if (
            xa_index == -1
            or xz_index == -1
            or xa_index > xz_index
            or item.count(b"^XA") != 1
            or item.count(b"^XZ") != 1
        ):
            raise CutterTemplateError(
                f"{context}: template must render to exactly one ^XA ... ^XZ label"
            )

        if cut:
            if index == 0:
                item = item[: xa_index + 3] + _CUTTER + item[xa_index + 3 :]
                xz_index += len(_CUTTER)
            if index < last_index:
                item = item[:xz_index] + _SUPPRESS_CUT + item[xz_index:]
        else:
            item = item[: xa_index + 3] + _TEAR_OFF + item[xa_index + 3 :]

        output += item
        if not item.endswith(b"\n"):
            output += b"\n"

    return bytes(output)


def _reject_managed_commands(zpl: bytes, context: str) -> None:
    for command in _MANAGED_COMMANDS:
        if command in zpl:
            raise CutterTemplateError(
                f"{context}: template must not contain {command.decode()}; "
                "print mode and cutter commands are managed by the server "
                "for cutter-enabled printers"
            )
