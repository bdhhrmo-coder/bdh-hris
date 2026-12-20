"""fix-r5 item 1 (owner 2026-12-17): welcome 2.5 s, thank-you 3 s, both from settings. Made-up accounts."""
from django.conf import settings
from django.test import Client, TestCase, override_settings

from accounts.test_login_extras import LOGIN, PASSWORD, make_user


class OverlayTimeTests(TestCase):
    def setUp(self):
        make_user()

    def login(self, c):
        return c.post(LOGIN, {"username": "demo_welcome", "password": PASSWORD}, follow=True)

    def test_defaults_are_the_owners_times(self):
        self.assertEqual(settings.KG_OVERLAY_SECONDS, {"welcome": 2.5, "goodbye": 3.0})

    def test_welcome_shows_for_2_5_seconds(self):
        r = self.login(self.client)
        self.assertContains(r, 'data-ms="2500" style="--kg-ov-delay: 2500ms"')

    def test_thank_you_shows_for_3_seconds_and_the_form_is_usable(self):
        self.login(self.client)
        r = self.client.post("/logout/", follow=True)
        self.assertContains(r, 'data-ms="3000" style="--kg-ov-delay: 3000ms"')
        self.assertContains(r, 'data-let-keys-through="1"')  # typing goes on into the form
        self.assertContains(r, 'id="id_username"')

    @override_settings(KG_OVERLAY_SECONDS={"welcome": 4, "goodbye": 1.2})
    def test_times_come_from_settings_not_the_code(self):
        c = Client()
        self.assertContains(self.login(c), 'data-ms="4000"')
        self.assertContains(c.post("/logout/", follow=True), 'data-ms="1200"')

    def test_timeout_shows_the_inactivity_message_not_the_thank_you(self):
        c = Client()
        c.cookies[settings.SESSION_COOKIE_NAME] = "expired-session"
        r = c.get(LOGIN)
        self.assertContains(r, "Session expired. Please log in again.")
        self.assertNotContains(r, "kg-overlay")

    def test_no_fixed_time_left_in_the_css_or_script(self):
        css = (settings.BASE_DIR / "static" / "css" / "kg-overlay.css").read_text()
        js = (settings.BASE_DIR / "static" / "js" / "kg-overlay.js").read_text()
        self.assertNotIn("1.5s", css)
        self.assertIn("var(--kg-ov-delay", css)
        self.assertIn("@media (prefers-reduced-motion: reduce)", css)  # no movement, same time
        self.assertNotIn("1500", js)
        self.assertIn('getAttribute("data-ms")', js)
        self.assertIn('o.addEventListener("click", close)', js)  # click / tap / key still skip
        self.assertIn('document.addEventListener("keydown", onKey, true)', js)
