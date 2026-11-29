"""p1-login (owner plan 2026-11-29): the redesigned login page and its help pages.
Display only - the login itself is unchanged. Made-up accounts only."""

import re
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from employees.models import Employee

PASSWORD = "Made-up-pass-1"
LOGIN = "/hris/login/"


class LoginPageTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("demo_nurse", password=PASSWORD)
        Employee.objects.create(user=self.user, employee_id="DEMO-001", surname="Demo", first_name="Nurse")

    def page(self, resp=None):
        return (resp or self.client.get(LOGIN)).content.decode()

    def test_reference_text_and_title(self):
        html = self.page()
        self.assertIn("<title>Log in - BDH HRMS</title>", html)
        self.assertIn("BATARAZA DISTRICT HOSPITAL", html)
        self.assertIn("Human Resource Management System (HRMS)", html)
        self.assertIn(">LOGIN<", html)
        self.assertIn("Employee ID / Username", html)
        self.assertIn('placeholder="Enter your ID or username"', html)
        self.assertIn('placeholder="Enter your password"', html)
        self.assertIn("Remember me", html)
        self.assertIn("Forgot password?", html)
        self.assertIn(">Log In<", html)
        self.assertIn("Barangay Marangas, Bataraza, Palawan", html)

    def test_fields_labels_autocomplete_and_focus(self):
        html = self.page()
        for field in ("id_username", "id_password", "id_remember_me"):
            self.assertIn(f'for="{field}"', html)
        self.assertRegex(html, r'id="id_username"[^>]*autocomplete="username"[^>]*autofocus')
        self.assertIn('autocomplete="current-password"', html)

    def test_standalone_page_ignores_the_theme_and_loads_only_local_files(self):
        html = self.page()
        self.assertNotIn("css/app.css", html)  # the dark-mode stylesheet is never loaded here
        self.assertIn('<html lang="en" data-theme="light">', html)  # fixed, never the user's setting
        urls = re.findall(r'(?:src|href)="([^"]+)"', html) + re.findall(r'url\("([^"]+)"\)', html)
        for u in urls:
            self.assertFalse(u.startswith(("http://", "https://", "//")), u)

    def test_csrf_and_next_kept(self):
        html = self.page(self.client.get(LOGIN + "?next=/leave/mine/"))
        self.assertIn("csrfmiddlewaretoken", html)
        self.assertIn('name="next" value="/leave/mine/"', html)
        r = self.client.post(LOGIN, {"username": "DEMO-001", "password": PASSWORD, "next": "/leave/mine/"})
        self.assertRedirects(r, "/leave/mine/", fetch_redirect_response=False)

    def test_failed_login_keeps_id_drops_password_and_message_is_generic(self):
        r = self.client.post(LOGIN, {"username": "DEMO-001", "password": "wrong-one"})
        html = self.page(r)
        self.assertIn("Invalid Employee ID / username or password.", html)
        self.assertIn('value="DEMO-001"', html)
        self.assertNotIn("wrong-one", html)
        pw = re.search(r'<input[^>]*id="id_password"[^>]*>', html).group(0)
        self.assertNotIn("value=", pw)
        self.assertIn('type="password"', pw)
        self.assertLess(html.index("login-errors"), html.index("<form"))  # message above the form

    def test_eye_button_and_double_submit_guard(self):
        html = self.page()
        btn = re.search(r'<button type="button" class="password-toggle".*?>', html, re.S).group(0)
        for attr in ('aria-label="Show password"', 'aria-pressed="false"', 'aria-controls="id_password"'):
            self.assertIn(attr, btn)
        self.assertIn('@submit="submitting = true"', html)
        self.assertIn(':disabled="submitting"', html)
        self.assertIn("Logging in&hellip;", html)
        self.assertIn('@pageshow.window="submitting = false; showPassword = false"', html)

    def test_remember_me_unchanged(self):
        self.client.post(LOGIN, {"username": "demo_nurse", "password": PASSWORD})
        self.assertTrue(self.client.session.get_expire_at_browser_close())
        other = Client()
        other.post(LOGIN, {"username": "demo_nurse", "password": PASSWORD, "remember_me": "on"})
        self.assertFalse(other.session.get_expire_at_browser_close())
        self.assertEqual(other.session.get_expiry_age(), 60 * 60 * 24 * 14)

    def test_forgot_note_is_the_existing_text(self):
        self.assertIn("contact your HR Administrator or\n            System Administrator", self.page())

    def test_help_pages_open_without_login(self):
        it = self.client.get(reverse("help_it_support"))
        privacy = self.client.get(reverse("help_privacy"))
        self.assertContains(it, "[IT Support contact to be confirmed by ICTU]")
        self.assertContains(privacy, "[Privacy notice text to be provided by the hospital's Data Protection Officer]")
        html = self.page()
        self.assertIn(f'href="{reverse("help_it_support")}">IT Support', html)
        self.assertIn(f'href="{reverse("help_privacy")}">Privacy Notice', html)

    def test_session_expired_and_continue_messages_unchanged(self):
        self.client.cookies["sessionid"] = "stale"
        self.assertContains(self.client.get(LOGIN), "Session expired. Please log in again.")
        fresh = Client()
        self.assertContains(fresh.get(LOGIN + "?next=/leave/mine/"), "Please log in to continue.")

    @override_settings(TEST_SYSTEM=True)
    def test_test_system_bar_kept(self):
        for url in (LOGIN, reverse("help_it_support")):
            html = self.client.get(url).content.decode()
            self.assertIn("TEST SYSTEM", html)
            self.assertIn("<title>[TEST] ", html)

    def test_background_photo_is_small_and_clean(self):
        from PIL import Image

        path = Path(settings.BASE_DIR) / "static/images/login-bg.jpg"
        self.assertLess(path.stat().st_size, 250 * 1024)
        with Image.open(path) as im:
            self.assertEqual(len(im.getexif()), 0)  # no EXIF / GPS
        seal = Path(settings.BASE_DIR) / "static/images/bdh-seal-192.png"
        self.assertLess(seal.stat().st_size, 100 * 1024)
