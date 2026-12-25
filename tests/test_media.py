from __future__ import annotations

import unittest
from dataclasses import replace

from tests.helpers import make_media, make_printer
from zplly.config import MediaTracking
from zplly.errors import MediaProfileMissingError
from zplly.media import (
    build_calibration_zpl,
    build_test_label_zpl,
    media_dimensions_dots,
)


class MediaTests(unittest.TestCase):
    def test_media_dimensions_convert_mm_to_dots(self) -> None:
        media = make_media(width_mm=50.8, height_mm=25.4, dpmm=8)
        self.assertEqual(media_dimensions_dots(media), (406, 203))

    def test_calibration_payload_gap_with_offsets(self) -> None:
        printer = make_printer("shipping", media=make_media())
        expected = b"^XA\n^PW406\n^MNY\n^LT0\n^LS0\n~JC\n^XZ\n^XA\n^JUS\n^XZ\n"
        self.assertEqual(build_calibration_zpl(printer), expected)

    def test_calibration_payload_without_optional_offsets(self) -> None:
        printer = make_printer(
            "shipping",
            media=make_media(label_top_dots=None, left_shift_dots=None),
        )
        self.assertEqual(
            build_calibration_zpl(printer),
            b"^XA\n^PW406\n^MNY\n~JC\n^XZ\n^XA\n^JUS\n^XZ\n",
        )

    def test_calibration_payload_mark_and_continuous(self) -> None:
        mark = make_printer(
            "shipping",
            media=make_media(tracking=MediaTracking.MARK),
        )
        self.assertEqual(
            build_calibration_zpl(mark),
            b"^XA\n^PW406\n^MNM\n^LT0\n^LS0\n~JC\n^XZ\n^XA\n^JUS\n^XZ\n",
        )

        continuous = make_printer(
            "shipping",
            media=make_media(
                tracking=MediaTracking.CONTINUOUS,
                label_top_dots=None,
                left_shift_dots=None,
            ),
        )
        self.assertEqual(
            build_calibration_zpl(continuous),
            b"^XA\n^PW406\n^MNN\n^LL203\n~JC\n^XZ\n^XA\n^JUS\n^XZ\n",
        )

    def test_calibration_payload_uses_configured_offsets(self) -> None:
        printer = make_printer(
            "shipping",
            media=make_media(label_top_dots=-10, left_shift_dots=25),
        )
        text = build_calibration_zpl(printer).decode()
        self.assertIn("^LT-10\n", text)
        self.assertIn("^LS25\n", text)

    def test_calibration_requires_media_profile(self) -> None:
        with self.assertRaises(MediaProfileMissingError) as caught:
            build_calibration_zpl(make_printer("shipping"))
        self.assertEqual(caught.exception.printer_id, "shipping")

    def test_test_label_for_2x1_gapped_stock(self) -> None:
        printer = make_printer("shipping", media=make_media())
        text = build_test_label_zpl(printer).decode()

        self.assertTrue(text.startswith("^XA\n^CI28\n"))
        self.assertIn("^PW406\n", text)
        self.assertIn("^MNY\n", text)
        self.assertNotIn("^LL", text)
        self.assertIn("^LT0\n", text)
        self.assertIn("^LS0\n", text)
        self.assertIn("^MMT\n", text)
        self.assertIn("^LH0,0\n", text)
        self.assertIn("zplly test print", text)
        self.assertIn("^FH_^FDPrinter: shipping^FS", text)
        self.assertIn("50.8x25.4 mm gap 8dpmm", text)
        self.assertIn("^FH_^FDChars: _5E_7E_5F_5C^FS", text)
        self.assertNotIn("Chars: ^", text)
        self.assertNotIn("~", text)

    def test_test_label_renders_printer_id_with_underscore_safely(self) -> None:
        printer = replace(
            make_printer("shipping_2", media=make_media()),
            id="shipping_2",
        )
        text = build_test_label_zpl(printer).decode()
        self.assertIn("^FH_^FDPrinter: shipping_5F2^FS", text)

    def test_test_label_omits_optional_offsets(self) -> None:
        printer = make_printer(
            "shipping",
            media=make_media(label_top_dots=None, left_shift_dots=None),
        )
        text = build_test_label_zpl(printer).decode()
        self.assertNotIn("^LT", text)
        self.assertNotIn("^LS", text)

    def test_test_label_mark_and_continuous(self) -> None:
        mark = make_printer(
            "shipping",
            media=make_media(tracking=MediaTracking.MARK),
        )
        mark_text = build_test_label_zpl(mark).decode()
        self.assertIn("^MNM\n", mark_text)
        self.assertNotIn("^LL", mark_text)

        continuous = make_printer(
            "shipping",
            media=make_media(tracking=MediaTracking.CONTINUOUS),
        )
        continuous_text = build_test_label_zpl(continuous).decode()
        self.assertIn("^MNN\n", continuous_text)
        self.assertIn("^LL203\n", continuous_text)

    def test_test_label_on_narrow_stock_still_builds(self) -> None:
        printer = make_printer(
            "shipping",
            media=make_media(width_mm=25.4, height_mm=25.4, dpmm=8),
        )
        text = build_test_label_zpl(printer).decode()
        self.assertIn("^PW203\n", text)
        self.assertIn("zplly test print", text)

    def test_test_label_requires_media_profile(self) -> None:
        with self.assertRaises(MediaProfileMissingError):
            build_test_label_zpl(make_printer("shipping"))


if __name__ == "__main__":
    unittest.main()
