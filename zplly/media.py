"""ZPL generation for media calibration and built-in test prints."""

from __future__ import annotations

from zplly.config import MediaConfig, MediaTracking, PrinterConfig
from zplly.errors import MediaProfileMissingError
from zplly.rendering import compile_zpl, render_zpl

_TRACKING_CODES = {
    MediaTracking.GAP: "Y",
    MediaTracking.MARK: "M",
    MediaTracking.CONTINUOUS: "N",
}
_TEST_CHARS = "^~_\\"
_TEST_FONT_FACTORS = (0.17, 0.14, 0.12, 0.11)
_TEST_FONT_CAPS = (72, 56, 44, 36)


def media_dimensions_dots(media: MediaConfig) -> tuple[int, int]:
    """Return the declared media width and height rounded to whole dots."""
    width_dots = max(1, round(media.width_mm * media.dpmm))
    height_dots = max(1, round(media.height_mm * media.dpmm))
    return width_dots, height_dots


def build_calibration_zpl(printer: PrinterConfig) -> bytes:
    """Build a calibration/setup payload for a printer's media profile.

    The payload applies media tracking, print width, optional label-top and
    left-shift offsets, runs ``~JC`` media calibration (which feeds a few blank
    labels), and saves the resulting settings with ``^JUS``.
    """
    media = _require_media(printer)
    width_dots, height_dots = media_dimensions_dots(media)

    commands = [
        "^XA",
        "^PW" + str(width_dots),
        "^MN" + _TRACKING_CODES[media.tracking],
    ]
    if media.tracking is MediaTracking.CONTINUOUS:
        commands.append(f"^LL{height_dots}")
    commands.extend(_alignment_commands(media))
    commands.extend(["~JC", "^XZ", "^XA", "^JUS", "^XZ"])
    return ("\n".join(commands) + "\n").encode("utf-8")


def build_test_label_zpl(printer: PrinterConfig) -> bytes:
    """Build a small built-in test label sized to the configured media profile."""
    media = _require_media(printer)
    width_dots, height_dots = media_dimensions_dots(media)

    x_margin = max(12, round(width_dots * 0.05))
    media_text = (
        f"{media.width_mm:g}x{media.height_mm:g} mm {media.tracking.value} {media.dpmm}dpmm"
    )
    template_texts = [
        "zplly test print",
        "Printer: ${printer}",
        media_text,
        "Chars: ${special}",
    ]
    rendered_texts = [
        "zplly test print",
        f"Printer: {printer.id}",
        media_text,
        f"Chars: {_TEST_CHARS}",
    ]
    y_positions, font_sizes = _test_layout(
        width_dots=width_dots,
        height_dots=height_dots,
        x_margin=x_margin,
        rendered_texts=rendered_texts,
    )

    commands = [
        "^XA",
        "^CI28",
        f"^PW{width_dots}",
        "^MN" + _TRACKING_CODES[media.tracking],
    ]
    if media.tracking is MediaTracking.CONTINUOUS:
        commands.append(f"^LL{height_dots}")
    commands.extend(_alignment_commands(media))
    commands.extend(["^MMT", "^LH0,0"])
    for y_position, font_size, text in zip(y_positions, font_sizes, template_texts, strict=True):
        commands.append(f"^FO{x_margin},{y_position}^A0N,{font_size},{font_size}^FD{text}^FS")
    commands.append("^XZ")

    compiled = compile_zpl("\n".join(commands) + "\n")
    return render_zpl(
        compiled,
        {
            "printer": printer.id,
            "special": _TEST_CHARS,
        },
    )


def _require_media(printer: PrinterConfig) -> MediaConfig:
    if printer.media is None:
        raise MediaProfileMissingError(printer.id)
    return printer.media


def _alignment_commands(media: MediaConfig) -> list[str]:
    commands: list[str] = []
    if media.label_top_dots is not None:
        commands.append(f"^LT{media.label_top_dots}")
    if media.left_shift_dots is not None:
        commands.append(f"^LS{media.left_shift_dots}")
    return commands


def _test_layout(
    *,
    width_dots: int,
    height_dots: int,
    x_margin: int,
    rendered_texts: list[str],
) -> tuple[list[int], list[int]]:
    top_margin = max(8, round(height_dots * 0.10))
    available_width = max(1, width_dots - 2 * x_margin)

    font_sizes: list[int] = []
    for text, factor, cap in zip(rendered_texts, _TEST_FONT_FACTORS, _TEST_FONT_CAPS, strict=True):
        desired = round(height_dots * factor)
        width_limit = max(8, int(available_width / max(1, len(text) * 0.6)))
        font_sizes.append(max(8, min(desired, cap, width_limit)))

    content_height = sum(font_sizes)
    available_height = max(0, height_dots - 2 * top_margin)
    gap = max(4, min(24, (available_height - content_height) // 3))

    y_positions: list[int] = []
    current_y = top_margin
    for font_size in font_sizes:
        y_positions.append(current_y)
        current_y += font_size + gap
    return y_positions, font_sizes
