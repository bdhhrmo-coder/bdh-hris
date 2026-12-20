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
        self.assertIn("<title>Sign in | Kaagapay: BDH Integrated Administrative System</title>", html)
        # Centred-card login restored (owner, 2026-12-10: back to the design of the evening of Dec 9).
        self.assertIn('<p class="card-hospital">BATARAZA DISTRICT HOSPITAL</p>', html)
        self.assertIn('<h1 class="card-name">Kaagapay</h1>', html)
        self.assertIn('<p class="card-abbr"><span>BDH Integrated Administrative System</span></p>', html)
        self.assertIn("Use your Kaagapay account (same username and password as before).", html)
        self.assertIn("Formerly BDH HRMS", html)
        self.assertIn("Supporting Our People. Enabling Right Care.", html)  # owner decision 3A (v2)
        self.assertIn("<span>LOGIN</span>", html)
        self.assertIn("Employee ID / Username", html)  # the login accepts both (accounts.backends.EmployeeIDBackend)
        self.assertIn('placeholder="Enter your ID or username"', html)
        self.assertIn('placeholder="Enter your password"', html)
        self.assertIn("Remember me", html)
        self.assertIn("Forgot password?", html)
        self.assertIn(">Log In<", html)
        self.assertIn("<span>Marangas, Bataraza, Palawan</span>", html)
        self.assertIn("IT Support &amp; Privacy Notice", html)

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

    def test_csrf_kept_and_next_ignored(self):
        # Owner, 2026-12-06: every login lands on the homepage, whatever page asked for it.
        html = self.page(self.client.get(LOGIN + "?next=/leave/mine/"))
        self.assertIn("csrfmiddlewaretoken", html)
        self.assertIn('name="next" value=""', html)
        r = self.client.post(LOGIN, {"username": "DEMO-001", "password": PASSWORD, "next": "/leave/mine/"})
        self.assertRedirects(r, "/hris/home/", fetch_redirect_response=False)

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
        self.assertIn("Signing in&hellip;", html)
        self.assertIn('@pageshow.window="submitting = false; showPassword = false"', html)

    def test_remember_me_unchanged(self):
        self.client.post(LOGIN, {"username": "demo_nurse", "password": PASSWORD})
        self.assertTrue(self.client.session.get_expire_at_browser_close())
        other = Client()
        other.post(LOGIN, {"username": "demo_nurse", "password": PASSWORD, "remember_me": "on"})
        self.assertFalse(other.session.get_expire_at_browser_close())
        self.assertEqual(other.session.get_expiry_age(), 60 * 60 * 24 * 14)

    def test_forgot_note_is_the_existing_text(self):
        self.assertIn("Please contact ICTU (IT Support) to have your password reset.", self.page())  # Round 2, Decision 2A

    def test_help_page_opens_without_login_and_shows_the_owner_text(self):
        for name in ("help_it_support", "help_privacy"):
            r = self.client.get(reverse(name))
            self.assertContains(r, "Kaagapay: IT Support and Privacy Notice")
            self.assertContains(r, 'id="privacy"')
            self.assertContains(r, "Who to contact for what")
            self.assertContains(r, "Changes to records are logged.")  # owner decision 1A
            self.assertNotContains(r, "Access to records is logged")
            self.assertContains(r, "Supporting Our People. Enabling Right Care.")
        html = self.page()
        # v2: one footer link, as in the owner's reference image
        self.assertIn(f'href="{reverse("help_it_support")}">IT Support &amp; Privacy Notice</a>', html)

    @override_settings(HELP_CONTACTS={"dpo_name": "", "dpo_email": "", "ictu_email": "", "hr_email": "", "hr_phone": ""})
    def test_blank_contacts_show_to_be_confirmed(self):
        html = self.client.get(reverse("help_it_support")).content.decode()
        self.assertEqual(html.count("[to be confirmed]"), 5)
        self.assertNotIn("mailto:", html)

    @override_settings(HELP_CONTACTS={"dpo_name": "Test Officer", "dpo_email": "dpo@example.test",
                                      "ictu_email": "ictu@example.test", "hr_email": "hr@example.test",
                                      "hr_phone": "0900-000-0000"})
    def test_contacts_come_from_settings(self):
        html = self.client.get(reverse("help_it_support")).content.decode()
        for text in ("Test Officer", 'href="mailto:dpo@example.test"', 'href="mailto:ictu@example.test"',
                     'href="mailto:hr@example.test"', 'href="tel:09000000000"'):
            self.assertIn(text, html)
        self.assertNotIn("[to be confirmed]", html)

    def test_no_real_contact_is_written_in_the_code(self):
        # Owner decision 2A (2026-11-29): names, emails and phone numbers live in .env only.
        base = Path(settings.BASE_DIR)
        for rel in ("templates/registration/help_it_support.html", "templates/registration/help_privacy.html",
                    "templates/registration/help_base.html", "templates/registration/login.html"):
            text = (base / rel).read_text()
            self.assertNotRegex(text, r"[\w.+-]+@[\w-]+\.[\w.]+", rel)
            self.assertNotRegex(text, r"\b09\d{2}[- ]?\d{3}[- ]?\d{4}\b", rel)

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
        seal = Path(settings.BASE_DIR) / "static/images/bdh-seal-384.png"
        self.assertLess(seal.stat().st_size, 100 * 1024)

    def test_font_is_stored_locally_with_its_licence(self):
        # Owner decision 1B (v2, 2026-11-29): Montserrat kept in static/fonts, never from the internet.
        base = Path(settings.BASE_DIR)
        css = (base / "static/css/login.css").read_text()
        for u in re.findall(r'url\("([^"]+)"\)', css):
            self.assertFalse(u.startswith(("http://", "https://", "//")), u)
            self.assertTrue((base / "static/css" / u).resolve().exists(), u)
        self.assertTrue((base / "static/fonts/Montserrat-OFL.txt").exists())
        self.assertNotIn("@import", css)


class LoginV3Tests(TestCase):
    """Login v3 (owner's login prompt, 2026-12-09): presentation only. Made-up account."""

    def setUp(self):
        self.user = User.objects.create_user("demo_v3", password=PASSWORD)
        Employee.objects.create(user=self.user, employee_id="DEMO-V3", surname="Demo", first_name="Three")

    def test_correct_login_by_username_and_by_employee_id(self):
        for name in ("demo_v3", "DEMO-V3"):
            c = Client()
            r = c.post(LOGIN, {"username": name, "password": PASSWORD})
            self.assertRedirects(r, "/hris/home/", fetch_redirect_response=False)
            self.assertTrue(c.session.get("_auth_user_id"))

    def test_wrong_password_shows_the_error_with_an_icon(self):
        html = self.client.post(LOGIN, {"username": "demo_v3", "password": "not-it"}).content.decode()
        self.assertIn('class="login-msg login-msg-error" role="alert"', html)
        self.assertIn("Invalid Employee ID / username or password.", html)

    def test_help_link_goes_to_the_existing_help_page(self):
        html = self.client.get(LOGIN).content.decode()
        self.assertIn(f'<a href="{reverse("help_it_support")}">IT Support &amp; Privacy Notice</a>', html)
        self.assertEqual(self.client.get(reverse("help_it_support")).status_code, 200)
        self.assertNotIn("Need help?", html)

    def test_inter_is_stored_locally_with_its_licence(self):
        base = Path(settings.BASE_DIR) / "static" / "fonts"
        for f in ("inter-latin-400-normal.woff2", "inter-latin-500-normal.woff2", "inter-latin-600-normal.woff2",
                  "inter-latin-700-normal.woff2", "inter-latin-800-italic.woff2", "Inter-OFL.txt"):
            self.assertTrue((base / f).exists(), f)
        css = (Path(settings.BASE_DIR) / "static" / "css" / "login.css").read_text()
        self.assertIn("font-display: swap", css)
        self.assertIn("@media (prefers-reduced-motion: reduce)", css)

    def test_spinner_and_double_submit_guard(self):
        html = self.client.get(LOGIN).content.decode()
        self.assertIn(':disabled="submitting"', html)
        self.assertIn("Signing in&hellip;", html)
