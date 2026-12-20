"""Part 1c (owner plan 2026-11-29): light / dark mode. Display only. Made-up data only."""

import re
from datetime import date
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from accounts.models import UserPreference
from employees.models import Employee

CSS = (Path(settings.BASE_DIR) / "static" / "css" / "app.css").read_text()


def person(username):
    user = User.objects.create_user(username, password="x")
    Employee.objects.create(user=user, employee_id=username.upper(), surname="Reyes", first_name="Lia",
                            date_hired=date(2024, 1, 1), employment_status="REGULAR")
    return user


def _lum(h):
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (1, 3, 5))
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def contrast(a, b):
    hi, lo = sorted((_lum(a), _lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def dark_vars():
    block = CSS.split('html[data-theme="dark"] {', 1)[1].split("}", 1)[0]
    return dict(re.findall(r"(--[a-z0-9-]+):\s*(#[0-9a-f]{6})", block))


class ThemeTests(TestCase):
    def setUp(self):
        self.user = person("th_user")
        self.client.force_login(self.user)

    def html_theme(self, path="/hris/home/"):
        return re.search(r'<html lang="en" data-theme="([a-z]+)"', self.client.get(path).content.decode()).group(1)

    def test_light_by_default(self):
        self.assertEqual(self.html_theme(), "light")

    def test_choose_dark_device_and_back(self):
        for value in ("dark", "device", "light"):
            self.client.post(reverse("set_theme"), {"theme": value})
            self.assertEqual(UserPreference.objects.get(user=self.user).theme, value)
            self.assertEqual(self.html_theme(), value)

    def test_unknown_value_ignored_and_outside_next_refused(self):
        r = self.client.post(reverse("set_theme"), {"theme": "neon", "next": "https://example.com/"})
        self.assertFalse(UserPreference.objects.filter(user=self.user).exists())
        self.assertEqual(r["Location"], reverse("homepage:home"))
        r = self.client.post(reverse("set_theme"), {"theme": "dark", "next": "/leave/mine/"})
        self.assertEqual(r["Location"], "/leave/mine/")

    def test_needs_login_and_post(self):
        self.assertEqual(self.client.get(reverse("set_theme")).status_code, 405)
        self.client.logout()
        self.assertEqual(self.client.post(reverse("set_theme"), {"theme": "dark"}).status_code, 302)
        self.assertFalse(UserPreference.objects.exists())

    def test_one_users_choice_never_changes_anothers(self):
        self.client.post(reverse("set_theme"), {"theme": "dark"})
        other = person("th_other")
        self.client.force_login(other)
        self.assertEqual(self.html_theme(), "light")

    def test_login_page_always_light(self):
        self.client.post(reverse("set_theme"), {"theme": "dark"})
        self.client.logout()
        self.assertEqual(self.html_theme(reverse("login")), "light")

    def test_choice_on_profile_and_settings_not_in_the_top_bar(self):
        # Homepage plan Stage 1 (owner, 2026-12-06): the light/dark switch left the top bar for Settings.
        page = self.client.get(reverse("employees:my_profile_edit_request"))
        self.assertNotContains(page, 'class="theme-toggle"')
        self.assertContains(page, "Same as my device")
        self.assertContains(self.client.get(reverse("settings_page")), "Same as my device")


class DarkCssTests(TestCase):
    def test_dark_colours_only_on_screen_so_printouts_stay_light(self):
        start = CSS.index('html[data-theme="dark"] {')
        self.assertIn("@media screen {", CSS[start - 200:start])

    def test_every_converted_colour_has_a_dark_value(self):
        used = set(re.findall(r"var\((--(?:bg|text|border)-[0-9a-f]{6})\)", CSS))
        root = CSS.split(":root {", 1)[1].split("}", 1)[0]
        self.assertTrue(used)
        for name in used:
            self.assertIn(name + ":", root, name)
            self.assertIn(name, dark_vars(), name)

    def test_contrast_at_least_4_5_to_1(self):
        d = dark_vars()
        pairs = [("--gray-900", "--surface"), ("--gray-600", "--surface"), ("--gray-600", "--gray-50"),
                 ("--navy-700", "--surface"), ("--navy-900", "--gray-50"), ("--amber-600", "--amber-100"),
                 ("--green-700", "--green-100"), ("--red-700", "--red-100"), ("--red-700", "--surface")]
        for fg, bg in pairs:
            self.assertGreaterEqual(contrast(d[fg], d[bg]), 4.5, (fg, bg))
        self.assertGreaterEqual(contrast("#ffffff", d["--btn-bg"]), 4.5)
        for name, value in d.items():  # converted text colours read on a dark panel
            if name.startswith("--text-"):
                self.assertGreaterEqual(contrast(value, d["--surface"]), 4.5, name)
