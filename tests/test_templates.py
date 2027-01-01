from __future__ import annotations

import tempfile
import textwrap
import unittest
from pathlib import Path

from zplly.errors import (
    TemplateError,
    TemplateExistsError,
    TemplateNotFoundError,
    TemplateStorageError,
    TemplateValidationError,
)
from zplly.templates import TemplateStore, load_template, load_templates


class TemplateTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp_dir.cleanup)
        self.directory = Path(self._temp_dir.name)
        self.templates_dir = self.directory / "templates"
        self.templates_dir.mkdir()

    def write_file(self, name: str, content: str) -> Path:
        path = self.templates_dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(content), encoding="utf-8")
        return path

    def valid_template(self, name: str = "shipping.toml", extra: str = "") -> Path:
        return self.write_file(
            name,
            f"""
            name = "Shipping label"
            description = "A test label"
            {extra}
            zpl = '''
            ^XA
            ^FO10,10^A0N,20,20^FDHello ${{name}}^FS
            ^XZ
            '''
            """,
        )

    def assert_template_error(self, path: Path, expected: str) -> None:
        with self.assertRaises(TemplateError) as caught:
            load_template(path)
        self.assertIn(str(path), str(caught.exception))
        self.assertIn(expected, str(caught.exception))

    def test_load_template(self) -> None:
        path = self.valid_template()
        template = load_template(path)

        self.assertEqual(template.id, "shipping")
        self.assertEqual(template.name, "Shipping label")
        self.assertEqual(template.description, "A test label")
        self.assertEqual(template.source_path, path.resolve())
        self.assertEqual(template.compiled.placeholders, ("name",))
        self.assertTrue(template.zpl.startswith("^XA\n"))

    def test_name_defaults_to_id_and_description_is_optional(self) -> None:
        path = self.write_file(
            "plain.toml",
            """
            zpl = '''
            ^XA
            ^FDStatic^FS
            ^XZ
            '''
            """,
        )
        template = load_template(path)
        self.assertEqual(template.name, "plain")
        self.assertIsNone(template.description)
        self.assertEqual(template.compiled.placeholders, ())

    def test_load_templates_orders_by_id_and_ignores_other_files(self) -> None:
        self.valid_template("b.toml")
        self.valid_template("a.toml")
        self.write_file("notes.txt", "not a template")
        self.write_file(".hidden.toml", "not a template")

        templates = load_templates(self.templates_dir)
        self.assertEqual(list(templates), ["a", "b"])
        self.assertEqual([template.id for template in templates.values()], ["a", "b"])

    def test_empty_templates_directory(self) -> None:
        self.assertEqual(load_templates(self.templates_dir), {})

    def test_missing_templates_directory(self) -> None:
        missing = self.directory / "missing"
        with self.assertRaises(TemplateError) as caught:
            load_templates(missing)
        self.assertIn("does not exist", str(caught.exception))

    def test_templates_path_must_be_a_directory(self) -> None:
        path = self.directory / "templates-file"
        path.write_text("x", encoding="utf-8")
        with self.assertRaises(TemplateError) as caught:
            load_templates(path)
        self.assertIn("not a directory", str(caught.exception))

    def test_load_templates_reports_invalid_template_path(self) -> None:
        bad = self.write_file("bad.toml", "not = [valid")
        self.valid_template("good.toml")
        with self.assertRaises(TemplateError) as caught:
            load_templates(self.templates_dir)
        self.assertIn(str(bad), str(caught.exception))

    def test_invalid_toml(self) -> None:
        path = self.write_file("bad.toml", "zpl = [\n")
        self.assert_template_error(path, "invalid TOML")

    def test_missing_template_file(self) -> None:
        path = self.templates_dir / "missing.toml"
        with self.assertRaises(TemplateError) as caught:
            load_template(path)
        self.assertIn(str(path), str(caught.exception))
        self.assertIn("cannot read template", str(caught.exception))

    def test_invalid_utf8(self) -> None:
        path = self.templates_dir / "bad.toml"
        path.write_bytes(b"\xff\xfe")
        self.assert_template_error(path, "not valid UTF-8")

    def test_template_must_be_a_table(self) -> None:
        path = self.templates_dir / "bad.toml"
        path.write_text('zpl = "x"\n[extra]\na = 1\n', encoding="utf-8")
        self.assert_template_error(path, "unknown key")

    def test_unknown_key(self) -> None:
        path = self.valid_template(extra="unknown = 1")
        self.assert_template_error(path, "unknown key")

    def test_missing_zpl(self) -> None:
        path = self.write_file("shipping.toml", 'name = "Shipping"\n')
        self.assert_template_error(path, "template.zpl: missing required key")

    def test_zpl_must_be_a_string(self) -> None:
        path = self.write_file("shipping.toml", "zpl = 42\n")
        self.assert_template_error(path, "template.zpl: expected a string")

    def test_empty_zpl(self) -> None:
        path = self.write_file("shipping.toml", 'zpl = "   "\n')
        self.assert_template_error(path, "template.zpl: must not be empty")

    def test_zpl_requires_label_markers(self) -> None:
        cases = {
            "missing xz": "^XA\n^FDText^FS\n",
            "missing xa": "^FDText^FS\n^XZ\n",
            "xz before xa": "^XZ\n^XA\n",
        }
        for name, zpl in cases.items():
            with self.subTest(case=name):
                path = self.write_file("shipping.toml", f"zpl = '''{zpl}'''\n")
                self.assert_template_error(path, "must contain a ^XA ... ^XZ label")

    def test_placeholder_outside_field_is_rejected_at_load(self) -> None:
        path = self.write_file(
            "shipping.toml",
            "zpl = '''^XA^FO${x},10^FDText^FS^XZ'''\n",
        )
        self.assert_template_error(path, "placeholder outside field data")

    def test_field_syntax_is_validated_at_load(self) -> None:
        path = self.write_file("shipping.toml", "zpl = '''^XA^XZ^FD${x}'''\n")
        self.assert_template_error(path, "unterminated ^FD field data")

    def test_nul_byte_is_rejected_at_load(self) -> None:
        path = self.write_file("shipping.toml", 'zpl = """^XA^FD\\u0000^FS^XZ"""\n')
        self.assert_template_error(path, "NUL")

    def test_blank_name_is_rejected(self) -> None:
        path = self.write_file(
            "shipping.toml",
            "name = '   '\nzpl = '''^XA^XZ'''\n",
        )
        self.assert_template_error(path, "template.name: must not be blank")

    def test_name_and_description_must_be_strings(self) -> None:
        cases = {
            "name": ("name = 1\nzpl = '''^XA^XZ'''\n", "template.name: expected a string"),
            "description": (
                "description = 1\nzpl = '''^XA^XZ'''\n",
                "template.description: expected a string",
            ),
        }
        for name, (content, expected) in cases.items():
            with self.subTest(field=name):
                path = self.write_file("shipping.toml", content)
                self.assert_template_error(path, expected)

    def test_invalid_template_filenames(self) -> None:
        names = ["Bad.toml", "bad.name.toml", "-bad.toml", f"{'a' * 65}.toml", "bad name.toml"]
        for name in names:
            with self.subTest(name=name):
                path = self.write_file(name, "zpl = '''^XA^XZ'''\n")
                self.assert_template_error(path, "template filename")

    def test_template_metadata_is_optional_and_validated(self) -> None:
        path = self.write_file(
            "shipping.toml",
            """
            name = "Shipping label"
            width_mm = 101.6
            height_mm = 152.4
            gap_mm = 3
            zpl = '''^XA^FDStatic^FS^XZ'''
            """,
        )
        template = load_template(path)
        self.assertEqual(template.width_mm, 101.6)
        self.assertEqual(template.height_mm, 152.4)
        self.assertEqual(template.gap_mm, 3.0)

    def test_template_metadata_rejects_invalid_values(self) -> None:
        cases = {
            "width zero": ("width_mm = 0.0", "template.width_mm"),
            "height negative": ("height_mm = -1.0", "template.height_mm"),
            "gap negative": ("gap_mm = -0.5", "template.gap_mm"),
            "width wrong type": ('width_mm = "50"', "template.width_mm: expected a number"),
            "height nan": ("height_mm = nan", "template.height_mm"),
            "gap inf": ("gap_mm = inf", "template.gap_mm"),
        }
        for name, (extra, expected) in cases.items():
            with self.subTest(case=name):
                path = self.write_file(
                    "shipping.toml",
                    f"{extra}\nzpl = '''^XA^XZ'''\n",
                )
                self.assert_template_error(path, expected)

    def test_example_style_template_loads(self) -> None:
        path = self.write_file(
            "shipping.toml",
            """
            name = "Shipping label"
            description = "4 x 6 inch shipping label"
            zpl = '''
            ^XA
            ^CI28
            ^FO40,40^A0N,40,40^FDOrder: ${order_id}^FS
            ^FO40,100^A0N,40,40^FDName: ${customer_name}^FS
            ^XZ
            '''
            """,
        )
        template = load_template(path)
        self.assertEqual(template.compiled.placeholders, ("order_id", "customer_name"))


class TemplateStoreTests(unittest.TestCase):
    ZPL = "^XA\n^FO10,10^A0N,20,20^FDHello ${name}^FS\n^XZ\n"

    def setUp(self) -> None:
        self._temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp_dir.cleanup)
        self.directory = Path(self._temp_dir.name) / "templates"
        self.directory.mkdir()

    def test_create_update_and_delete_persist_toml_files(self) -> None:
        store = TemplateStore(self.directory)
        created = store.create_template(
            "shipping",
            name="Shipping label",
            description="4 x 6 label",
            width_mm=101.6,
            height_mm=152.4,
            gap_mm=3.0,
            zpl=self.ZPL,
        )
        path = self.directory / "shipping.toml"
        self.assertEqual(created.source_path, path.resolve())
        self.assertTrue(path.is_file())
        loaded = load_template(path)
        self.assertEqual(loaded.name, "Shipping label")
        self.assertEqual(loaded.description, "4 x 6 label")
        self.assertEqual(loaded.width_mm, 101.6)
        self.assertEqual(loaded.height_mm, 152.4)
        self.assertEqual(loaded.gap_mm, 3.0)
        self.assertEqual(loaded.zpl, self.ZPL)
        self.assertEqual(loaded.compiled.placeholders, ("name",))
        self.assertEqual(store.get("shipping"), created)
        self.assertEqual(store.list_templates(), [created])
        self.assertEqual(store.snapshot(), {"shipping": created})

        updated = store.update_template(
            "shipping",
            description=None,
            height_mm=50.8,
            zpl="^XA^FDUpdated^FS^XZ",
        )
        self.assertEqual(updated.name, "shipping")
        self.assertIsNone(updated.description)
        self.assertIsNone(updated.width_mm)
        self.assertEqual(updated.height_mm, 50.8)
        self.assertIsNone(updated.gap_mm)
        loaded_update = load_template(path)
        self.assertEqual(loaded_update, updated)
        self.assertEqual(load_templates(self.directory), {"shipping": updated})

        store.delete_template("shipping")
        self.assertIsNone(store.get("shipping"))
        self.assertEqual(store.list_templates(), [])
        self.assertFalse(path.exists())
        self.assertEqual(load_templates(self.directory), {})

    def test_create_rejects_duplicates_and_missing_updates(self) -> None:
        store = TemplateStore(self.directory)
        store.create_template("shipping", zpl="^XA^FDOne^FS^XZ")

        with self.assertRaises(TemplateExistsError):
            store.create_template("shipping", zpl="^XA^FDTwo^FS^XZ")
        self.assertEqual(
            load_template(self.directory / "shipping.toml").zpl,
            "^XA^FDOne^FS^XZ",
        )
        with self.assertRaises(TemplateNotFoundError):
            store.update_template("missing", zpl="^XA^XZ")
        with self.assertRaises(TemplateNotFoundError):
            store.delete_template("missing")

    def test_invalid_create_or_update_leaves_existing_file_untouched(self) -> None:
        store = TemplateStore(self.directory)
        original = "^XA^FDOriginal^FS^XZ"
        store.create_template("shipping", zpl=original)
        path = self.directory / "shipping.toml"
        before = path.read_bytes()

        with self.assertRaises(TemplateValidationError):
            store.create_template("bad", zpl="not zpl")
        self.assertFalse((self.directory / "bad.toml").exists())
        with self.assertRaises(TemplateValidationError):
            store.create_template("bad-width", width_mm=0.0, zpl="^XA^XZ")
        with self.assertRaises(TemplateValidationError):
            store.create_template("../escape", zpl="^XA^XZ")

        with self.assertRaises(TemplateValidationError):
            store.update_template("shipping", zpl="^XA^FDUnterminated")
        self.assertEqual(path.read_bytes(), before)
        unchanged = store.get("shipping")
        assert unchanged is not None
        self.assertEqual(unchanged.zpl, original)

    def test_missing_templates_directory_is_a_storage_error(self) -> None:
        store = TemplateStore(self.directory / "missing")
        with self.assertRaises(TemplateStorageError):
            store.create_template("shipping", zpl="^XA^XZ")

    def test_serialization_round_trips_tricky_text(self) -> None:
        store = TemplateStore(self.directory)
        description = 'Quotes " and \\ backslash\nand tab\tand control \x01'
        zpl = "^XA\n^FDIt's got ''' quotes^FS\n^XZ\n"
        created = store.create_template(
            "tricky",
            name='A "quoted" name',
            description=description,
            zpl=zpl,
        )
        loaded = load_template(self.directory / "tricky.toml")
        self.assertEqual(loaded, created)
        self.assertEqual(loaded.description, description)
        self.assertEqual(loaded.zpl, zpl)

        single_line = store.update_template(
            "tricky",
            zpl="^XA^FDOne line ending '^FS^XZ",
        )
        self.assertEqual(load_template(self.directory / "tricky.toml"), single_line)


if __name__ == "__main__":
    unittest.main()
