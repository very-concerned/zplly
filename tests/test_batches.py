from __future__ import annotations

import unittest

from zplly.batches import combine_batch_zpl, prepare_standard_zpl
from zplly.errors import CutterTemplateError


def label(text: str, *, trailing_newline: bool = True) -> bytes:
    body = f"^XA\n^FD{text}^FS\n^XZ"
    if trailing_newline:
        body += "\n"
    return body.encode()


class CutterWrapperTests(unittest.TestCase):
    def test_prepare_standard_zpl_selects_tear_off(self) -> None:
        result = prepare_standard_zpl(label("hello"))
        self.assertEqual(result, b"^XA\n^MMT,N\n^FDhello^FS\n^XZ\n")

    def test_prepare_standard_zpl_handles_multiple_labels(self) -> None:
        zpl = b"^XA\n^FDone^FS\n^XZ\n^XA\n^FDtwo^FS\n^XZ\n"
        result = prepare_standard_zpl(zpl)
        self.assertEqual(result.count(b"^MMT,N"), 2)
        self.assertNotIn(b"^MMC", result)
        self.assertNotIn(b"^XB", result)

    def test_prepare_standard_zpl_rejects_managed_commands(self) -> None:
        for command, marker in [
            (b"^MMT,N", b"^MM"),
            (b"^MMC,N", b"^MM"),
            (b"^XB", b"^XB"),
            (b"^PQ1", b"^PQ"),
            (b"^CN1", b"^CN"),
            (b"~JK", b"~JK"),
        ]:
            with self.subTest(command=command):
                zpl = b"^XA\n" + command + b"\n^FDhello^FS\n^XZ\n"
                with self.assertRaises(CutterTemplateError) as caught:
                    prepare_standard_zpl(zpl)
                self.assertIn(marker.decode(), str(caught.exception))
                self.assertIn("managed by the server", str(caught.exception))

    def test_prepare_standard_zpl_requires_xa(self) -> None:
        with self.assertRaises(CutterTemplateError):
            prepare_standard_zpl(b"^FDhello^FS^XZ")

    def test_combine_batch_wraps_first_and_non_final_labels(self) -> None:
        result = combine_batch_zpl(
            [label("one"), label("two"), label("three")],
            cut=True,
        )
        self.assertEqual(result.count(b"^XA"), 3)
        self.assertEqual(result.count(b"^XZ"), 3)
        self.assertEqual(result.count(b"^MMC,N"), 1)
        self.assertEqual(result.count(b"^XB"), 2)
        self.assertNotIn(b"^MMT", result)
        self.assertLess(result.index(b"^MMC,N"), result.index(b"^FDone"))
        self.assertLess(result.index(b"^XB"), result.index(b"^FDtwo"))
        self.assertLess(result.index(b"^XB", result.index(b"^FDtwo")), result.index(b"^FDthree"))
        last_label = result[result.index(b"^FDthree") :]
        self.assertNotIn(b"^XB", last_label)

    def test_combine_batch_single_item_cuts_after_it(self) -> None:
        result = combine_batch_zpl([label("only")], cut=True)
        self.assertIn(b"^MMC,N", result)
        self.assertNotIn(b"^XB", result)
        self.assertNotIn(b"^MMT", result)
        self.assertEqual(result.count(b"^XA"), 1)

    def test_combine_batch_without_cut_selects_tear_off(self) -> None:
        result = combine_batch_zpl([label("one"), label("two")], cut=False)
        self.assertEqual(result.count(b"^MMT,N"), 2)
        self.assertNotIn(b"^MMC", result)
        self.assertNotIn(b"^XB", result)
        self.assertEqual(result.count(b"^XA"), 2)

    def test_combine_batch_adds_newline_between_concatenated_labels(self) -> None:
        result = combine_batch_zpl(
            [
                label("one", trailing_newline=False),
                label("two", trailing_newline=False),
            ],
            cut=True,
        )
        self.assertIn(b"^XZ\n^XA", result)
        self.assertNotIn(b"\n^MMT", result)

    def test_combine_batch_rejects_empty(self) -> None:
        with self.assertRaises(CutterTemplateError):
            combine_batch_zpl([], cut=True)

    def test_combine_batch_requires_exactly_one_label_per_item(self) -> None:
        multi = b"^XA\n^FDone^FS\n^XZ\n^XA\n^FDtwo^FS\n^XZ\n"
        with self.assertRaises(CutterTemplateError) as caught:
            combine_batch_zpl([multi], cut=True)
        self.assertIn("batch item 1", str(caught.exception))
        self.assertIn("exactly one", str(caught.exception))

        with self.assertRaises(CutterTemplateError):
            combine_batch_zpl([b"^FDno markers^FS"], cut=False)
        with self.assertRaises(CutterTemplateError):
            combine_batch_zpl([b"^XZ^XA"], cut=False)

    def test_combine_batch_rejects_managed_commands_with_item_context(self) -> None:
        bad = b"^XA\n^FDbad^FS\n^MMT,N\n^XZ\n"
        with self.assertRaises(CutterTemplateError) as caught:
            combine_batch_zpl([label("ok"), bad], cut=True)
        self.assertIn("batch item 2", str(caught.exception))
        self.assertIn("^MM", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
