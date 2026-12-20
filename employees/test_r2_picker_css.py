"""Round 2 item 4 (PK-1, 2026-12-03): the shared employee picker's list must close after a pick.

Cause found: the picker used the class "picker-list", which File for a Group already used with
"display: grid". That rule beat the list's hidden attribute, so the list stayed open after a pick (the pick
itself was saved), and the picker's "position: absolute" pushed File for a Group's employee list out of
sight. The picker's classes now start with "emp-"."""

from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

ROOT = Path(settings.BASE_DIR)


class PickerClassTests(SimpleTestCase):
    def test_picker_uses_its_own_classes(self):
        js = (ROOT / "static/js/picker.js").read_text(encoding="utf-8")
        for cls in ("emp-picker", "emp-picker-input", "emp-picker-list", "emp-picker-option", "emp-picker-note"):
            self.assertIn(f'"{cls}"', js)
        self.assertNotIn('"picker-list"', js)

    def test_hidden_list_is_not_shown(self):
        css = (ROOT / "static/css/app.css").read_text(encoding="utf-8")
        self.assertIn(".emp-picker-list[hidden] { display: none; }", css)
        old = css[css.index(".picker-list {"):]
        old = old[:old.index("}")]
        self.assertNotIn("position: absolute", old)  # File for a Group's list stays in the page

    def test_file_for_a_group_keeps_its_list(self):
        tpl = (ROOT / "official_requests/templates/official_requests/batch_form.html").read_text(encoding="utf-8")
        self.assertIn('class="picker-list"', tpl)
