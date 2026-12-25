"""stk's own pages, and the page `stk new` writes, work without a mouse."""

import re
import unittest
from pathlib import Path

import stk
from stk.scaffold.templates import render_page_js

ROOT = Path(stk.__file__).parent
TAG = re.compile(r"<([\w-]+)((?:[^>\"]|\"[^\"]*\")*)>")
FIELD = re.compile(r"<v-(?:text-field|textarea|select|otp-input)\b(?![^>]*readonly)")


def sources():
    yield "stk new", render_page_js("demo_item")
    files = [
        *(ROOT / "templates").rglob("*.html"),
        *(ROOT / "static/js/components").glob("*.js"),
    ]
    for path in files:
        yield path.relative_to(ROOT).as_posix(), path.read_text()


class KeyboardControlsTest(unittest.TestCase):
    def test_clickable_elements_take_the_keyboard(self):
        found = [
            f"{name}: <{tag}{attrs}>"
            for name, text in sources()
            for tag, attrs in TAG.findall(text)
            if tag in {"v-icon", "i", "div", "span", "li", "tr", "td"}
            and re.search(r"@click(?:\.\w+)*=", attrs)
            and "@keydown.enter" not in attrs
        ]
        self.assertEqual(found, [])

    def test_row_actions_have_names(self):
        # The icon font's glyph would win over a title.
        found = [
            f"{name}: {attrs}"
            for name, text in sources()
            for tag, attrs in TAG.findall(text)
            if tag == "v-btn"
            and "icon=" in attrs
            and "(item)" in attrs
            and "aria-label=" not in attrs
        ]
        self.assertEqual(found, [])

    def test_dialog_fields_sit_in_a_form_with_a_submit_button(self):
        dialogs = [
            (name, dialog)
            for name, text in sources()
            for dialog in re.findall(r"<stk-dialog.*?</stk-dialog>", text, re.S)
            if FIELD.search(dialog)
        ]
        self.assertGreaterEqual(len(dialogs), 5)
        for name, dialog in dialogs:
            with self.subTest(name):
                self.assertIn("@submit=", dialog)
                self.assertIn(' action="', dialog)

    def test_pages_leave_layout_to_the_shared_components(self):
        for name, text in sources():
            if name.startswith("static"):
                continue
            for own in ('class="stk-page"', 'class="stk-head"', "<v-dialog"):
                with self.subTest(name, own=own):
                    self.assertNotIn(own, text)

    def test_every_posting_form_with_fields_has_a_submit_button(self):
        for name, text in sources():
            for form in re.findall(r"<(?:v-)?form\b.*?</(?:v-)?form>", text, re.S):
                if FIELD.search(form) and "v-otp-input" not in form:
                    with self.subTest(name):
                        self.assertIn('type="submit"', form)


if __name__ == "__main__":
    unittest.main()
