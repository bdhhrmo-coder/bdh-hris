"""Round 1 issue 7 (2026-12-02): the six times are three in/out pairs, each field at least 130 px."""
import re
from pathlib import Path

from django.conf import settings
from django.test import TestCase
from django.urls import reverse

from homepage.test_role_cards import person


class TimeLayoutTests(TestCase):
    def test_three_pairs_in_the_editor(self):
        e = person("tlemp")
        self.client.force_login(e.user)
        html = self.client.get(reverse("attendance:formal_correction_apply")).content.decode()
        self.assertEqual(html.count('class="time-pair"'), 3)
        for field in ("time_in", "am_out", "pm_in", "time_out", "ot_in", "ot_out"):
            self.assertIn(f"-{field}'", html)

    def test_css_gives_each_time_field_130px(self):
        css = Path(settings.BASE_DIR, "static/css/app.css").read_text()
        self.assertIn('input[type="time"] { min-width: 130px; }', css)
        self.assertNotIn("repeat(6, minmax(0, 1fr))", css)
