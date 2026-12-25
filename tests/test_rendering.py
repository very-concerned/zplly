from __future__ import annotations

import unittest

from zplly.errors import (
    InvalidFieldValueError,
    MissingFieldValueError,
    RenderedTooLargeError,
    ZplSyntaxError,
)
from zplly.rendering import CompiledZpl, compile_zpl, render_zpl


class RenderingTests(unittest.TestCase):
    def render(self, template: str, data: dict[str, object] | None = None) -> str:
        compiled = compile_zpl(template)
        return render_zpl(compiled, data or {}).decode("utf-8")

    def test_simple_substitution(self) -> None:
        result = self.render(
            "^XA\n^FO10,10^A0N,20,20^FDHello ${name}^FS\n^XZ",
            {"name": "Ada"},
        )
        self.assertEqual(
            result,
            "^XA\n^FO10,10^A0N,20,20^FH_^FDHello Ada^FS\n^XZ",
        )

    def test_multiple_fields_and_repeated_placeholders(self) -> None:
        compiled = compile_zpl("^XA^FD${first} ${last}^FS^FO0,20^FD${first} again^FS^XZ")
        self.assertEqual(compiled.placeholders, ("first", "last"))
        result = render_zpl(compiled, {"first": "Ada", "last": "Lovelace"}).decode()
        self.assertEqual(
            result,
            "^XA^FH_^FDAda Lovelace^FS^FO0,20^FH_^FDAda again^FS^XZ",
        )

    def test_scalar_conversion(self) -> None:
        result = self.render(
            "^FD${s}|${i}|${f}|${b}|${t}^FS",
            {"s": "hi", "i": -42, "f": 1.5, "b": True, "t": False},
        )
        self.assertEqual(result, "^FH_^FDhi|-42|1.5|true|false^FS")

    def test_extra_data_keys_are_ignored(self) -> None:
        result = self.render("^FD${name}^FS", {"name": "Ada", "unused": object()})
        self.assertEqual(result, "^FH_^FDAda^FS")

    def test_placeholder_in_field_variable(self) -> None:
        result = self.render("^FO1,1^FV${value}^FS", {"value": 12})
        self.assertEqual(result, "^FO1,1^FH_^FV12^FS")

    def test_fields_without_placeholders_are_preserved(self) -> None:
        template = "^XA^FO0,0^FDStatic _5E text\\&line two^FS^XZ"
        self.assertEqual(self.render(template), template)

    def test_double_dollar_escapes_a_dollar_in_field_data(self) -> None:
        result = self.render("^FDPrice: $$ ${amount}^FS", {"amount": 5})
        self.assertEqual(result, "^FH_^FDPrice: $ 5^FS")

    def test_dollar_outside_a_placeholder_is_literal(self) -> None:
        result = self.render("^FO$1,1^FD${name}^FS", {"name": "Ada"})
        self.assertEqual(result, "^FO$1,1^FH_^FDAda^FS")

    def test_special_value_characters_are_hex_escaped(self) -> None:
        result = self.render("^FDText: ${value}^FS", {"value": "A^B~C\\D_E"})
        self.assertEqual(result, "^FH_^FDText: A_5EB_7EC_5CD_5FE^FS")

    def test_value_cannot_inject_fields_or_commands(self) -> None:
        result = self.render("^FD${value}^FS", {"value": "^FS^XA~JR"})
        self.assertEqual(result, "^FH_^FD_5EFS_5EXA_7EJR^FS")
        self.assertEqual(result.count("^FS"), 1)
        self.assertNotIn("^XA", result)
        self.assertNotIn("~", result)

    def test_value_is_not_reparsed_as_template(self) -> None:
        result = self.render("^FD${value}^FS", {"value": "${other}", "other": "nope"})
        self.assertEqual(result, "^FH_^FD${other}^FS")

    def test_indicator_avoids_static_underscore(self) -> None:
        result = self.render("^FDOrder_id: ${id}^FS", {"id": "A|B"})
        self.assertEqual(result, "^FH|^FDOrder_id: A|7CB^FS")

    def test_indicator_falls_back_and_escapes_static_text(self) -> None:
        all_candidates = "_|!?.:;@#%*+=/<>[]()'\"-"
        result = self.render(f"^FD{all_candidates}${{value}}^FS", {"value": "a_b"})
        expected_static = all_candidates.replace("_", "_5F")
        self.assertEqual(result, f"^FH_^FD{expected_static}a_5Fb^FS")

    def test_utf8_text_is_preserved(self) -> None:
        compiled = compile_zpl("^FD${name}^FS")
        rendered = render_zpl(compiled, {"name": "Zoë"})
        self.assertEqual(rendered, b"^FH_^FDZo\xc3\xab^FS")

    def test_utf8_multibyte_bytes_are_not_reencoded(self) -> None:
        result = self.render("^FD${name}^FS", {"name": "é_"})
        self.assertEqual(result, "^FH_^FDé_5F^FS")

    def test_empty_field_is_supported(self) -> None:
        self.assertEqual(self.render("^FD^FS"), "^FD^FS")

    def test_literal_double_dollar_in_field_without_placeholders(self) -> None:
        self.assertEqual(self.render("^FD$$5^FS"), "^FD$5^FS")

    def test_missing_value(self) -> None:
        compiled = compile_zpl("^FD${name}^FS")
        with self.assertRaises(MissingFieldValueError) as caught:
            render_zpl(compiled, {})
        self.assertEqual(caught.exception.name, "name")
        self.assertIn("${name}", str(caught.exception))

    def test_invalid_value_types(self) -> None:
        invalid_values: list[object] = [None, [], {}, object(), float("nan"), float("inf")]
        compiled = compile_zpl("^FD${value}^FS")
        for value in invalid_values:
            with self.subTest(value=value), self.assertRaises(InvalidFieldValueError):
                render_zpl(compiled, {"value": value})

    def test_control_characters_are_rejected(self) -> None:
        compiled = compile_zpl("^FD${value}^FS")
        for value in ["line\nbreak", "carriage\rreturn", "tab\there", "nul\x00byte", "del\x7f"]:
            with self.subTest(value=value), self.assertRaises(InvalidFieldValueError):
                render_zpl(compiled, {"value": value})

    def test_rendered_size_limit(self) -> None:
        compiled = compile_zpl("^FD${value}^FS")
        expected = render_zpl(compiled, {"value": "Ada"})
        self.assertEqual(render_zpl(compiled, {"value": "Ada"}, max_bytes=len(expected)), expected)
        with self.assertRaises(RenderedTooLargeError) as caught:
            render_zpl(compiled, {"value": "Ada"}, max_bytes=len(expected) - 1)
        self.assertEqual(caught.exception.actual_bytes, len(expected))
        self.assertEqual(caught.exception.max_bytes, len(expected) - 1)

    def test_placeholder_outside_field_is_rejected(self) -> None:
        for template in [
            "^FO${x},10^FDtext^FS",
            "^XA^FDtext^FS ${x}^XZ",
            "plain ${x}",
        ]:
            with self.subTest(template=template), self.assertRaises(ZplSyntaxError) as caught:
                compile_zpl(template)
            self.assertIn("outside field data", str(caught.exception))

    def test_malformed_placeholders_are_rejected(self) -> None:
        for template in ["^FD${}^FS", "^FD${1x}^FS", "^FD${a-b}^FS", "^FD${name^FS"]:
            with self.subTest(template=template), self.assertRaises(ZplSyntaxError):
                compile_zpl(template)

    def test_unterminated_field_is_rejected(self) -> None:
        with self.assertRaises(ZplSyntaxError) as caught:
            compile_zpl("^FD${name}")
        self.assertIn("unterminated", str(caught.exception))

    def test_unexpected_command_inside_field_is_rejected(self) -> None:
        with self.assertRaises(ZplSyntaxError) as caught:
            compile_zpl("^FD${name}^FO10,10^FS")
        self.assertIn("unexpected '^'", str(caught.exception))

    def test_control_prefix_inside_field_is_rejected(self) -> None:
        with self.assertRaises(ZplSyntaxError) as caught:
            compile_zpl("^FD${name}~JR^FS")
        self.assertIn("control prefix", str(caught.exception))

    def test_nul_byte_is_rejected(self) -> None:
        with self.assertRaises(ZplSyntaxError) as caught:
            compile_zpl("^XA\x00^XZ")
        self.assertIn("NUL", str(caught.exception))

    def test_compile_accepts_arbitrary_zpl_and_records_placeholders(self) -> None:
        compiled = compile_zpl("^FD${a} ${b} ${a}^FS")
        self.assertIsInstance(compiled, CompiledZpl)
        self.assertEqual(compiled.placeholders, ("a", "b"))


if __name__ == "__main__":
    unittest.main()
