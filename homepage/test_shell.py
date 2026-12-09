"""Homepage plan Stage 1 (owner, 2026-12-06): top bar, sidebar bottom group, Settings, Help & Support and the
bell's short list. Made-up data only."""

import re
from datetime import date
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import RoleAssignment as R
from employees.models import Employee
from notifications.models import Notification
from orgstructure.models import Section


def person(username, role=None, **kw):
    user = User.objects.create_user(username, password="x")
    e = Employee.objects.create(user=user, employee_id=username.upper(), surname="Made", first_name=username.title(),
                                date_hired=date(2024, 1, 1), employment_status="REGULAR")
    if role:
        R.objects.create(employee=e, role=role, **kw)
    return e


def part(html, start, end):
    return html.split(start, 1)[1].split(end, 1)[0]


class TopBarTests(TestCase):
    def setUp(self):
        self.lab = Section.objects.get(name="Laboratory Section")
        self.me = person("shsup", R.SUPERVISOR, section=self.lab)
        self.client.force_login(self.me.user)
        self.html = self.client.get(reverse("homepage:home")).content.decode()
        self.top = part(self.html, '<header class="app-topbar">', "</header>")

    def test_removed_from_the_top_bar(self):
        for text in ("Change password", "header-date", "theme-toggle", "Good morning", "Good afternoon",
                     "Good evening", "user-chip"):
            self.assertNotIn(text, self.top, text)

    def test_brand_page_jump_bell_and_account_menu(self):
        self.assertIn("Kaagapay", self.top)
        self.assertIn('id="nav-jump-input-top"', self.top)
        self.assertIn(reverse("notifications:latest"), self.top)
        self.assertIn("Made, Shsup", self.top)                 # full name in the account menu
        self.assertIn("Supervisor — Laboratory Section", self.top)  # roles
        self.assertIn(reverse("employees:my_profile_edit_request"), self.top)
        self.assertIn(reverse("settings_page"), self.top)
        self.assertRegex(self.top, r'<form method="post" action="%s">\s*<input type="hidden" name="csrfmiddlewaretoken"'
                         % re.escape(reverse("logout")))

    def test_page_jump_has_two_copies_with_their_own_ids(self):
        self.assertEqual(self.html.count('id="nav-jump-input-top"'), 1)
        self.assertEqual(self.html.count('id="nav-jump-input-side"'), 1)


class SidebarBottomTests(TestCase):
    def setUp(self):
        self.me = person("shemp")
        self.client.force_login(self.me.user)

    def test_bottom_group_order_and_secure_logout(self):
        html = self.client.get(reverse("homepage:home")).content.decode()
        bottom = part(html, '<nav class="nav-bottom"', "</nav>")
        labels = re.findall(r"<span>([^<]+)</span>", bottom)
        self.assertEqual(labels, ["Settings", "Notifications", "Help &amp; Support", "Log out"])
        self.assertIn('method="post" action="%s"' % reverse("logout"), bottom)
        self.assertIn("csrfmiddlewaretoken", bottom)

    def test_settings_and_help_are_not_marked_as_home(self):
        for name in ("settings_page", "help_support"):
            html = self.client.get(reverse(name)).content.decode()
            main = part(html, '<nav class="nav-main">', "</nav>")
            self.assertNotIn("is-current", main, name)
            self.assertIn("is-current", part(html, '<nav class="nav-bottom"', "</nav>"), name)

    def test_logout_still_works_by_post(self):
        self.client.post(reverse("logout"))
        self.assertEqual(self.client.get(reverse("homepage:home")).status_code, 302)


class SettingsPageTests(TestCase):
    def setUp(self):
        self.me = person("shset")
        self.client.force_login(self.me.user)

    def test_three_things_only(self):
        page = self.client.get(reverse("settings_page"))
        self.assertContains(page, "Appearance")
        self.assertContains(page, "Same as my device")
        self.assertContains(page, reverse("password_change"))
        self.assertContains(page, reverse("employees:my_photo"))

    def test_theme_saved_from_settings_returns_to_settings(self):
        resp = self.client.post(reverse("set_theme"), {"theme": "dark", "next": reverse("settings_page")})
        self.assertRedirects(resp, reverse("settings_page"))

    def test_photo_form_returns_to_settings_but_never_to_another_site(self):
        resp = self.client.post(reverse("employees:my_photo"), {"remove": "1", "next": reverse("settings_page")})
        self.assertRedirects(resp, reverse("settings_page"))
        resp = self.client.post(reverse("employees:my_photo"), {"remove": "1", "next": "https://example.org/"})
        self.assertRedirects(resp, reverse("employees:my_profile_edit_request"))

    def test_login_required(self):
        self.client.logout()
        for name in ("settings_page", "help_support", "notifications:latest"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 302, name)


class HelpSupportTests(TestCase):
    @override_settings(HELP_CONTACTS={"hr_email": "", "hr_phone": "", "ictu_email": ""})
    def test_two_blocks_blank_contacts_say_to_be_confirmed(self):
        me = person("shhelp")
        self.client.force_login(me.user)
        page = self.client.get(reverse("help_support"))
        self.assertContains(page, "HR assistance")
        self.assertContains(page, "IT Support")
        self.assertContains(page, "[to be confirmed]", count=3)

    @override_settings(HELP_CONTACTS={"hr_email": "hr@example.test", "hr_phone": "", "ictu_email": "it@example.test"})
    def test_contacts_come_from_settings(self):
        me = person("shhelp2")
        self.client.force_login(me.user)
        page = self.client.get(reverse("help_support"))
        self.assertContains(page, "mailto:hr@example.test")
        self.assertContains(page, "mailto:it@example.test")


class BellListTests(TestCase):
    def test_latest_five_own_only(self):
        me, other = person("shbell"), person("shother")
        for i in range(7):
            Notification.objects.create(recipient=me, message=f"Mine {i}")
        Notification.objects.create(recipient=other, message="Not mine")
        self.client.force_login(me.user)
        html = self.client.get(reverse("notifications:latest")).content.decode()
        self.assertEqual(html.count('class="is-unread"'), 5)
        self.assertNotIn("Not mine", html)
        self.assertIn(reverse("notifications:open", args=[Notification.objects.filter(recipient=me).first().pk]), html)


class OneCountPerPageTests(TestCase):
    def test_waiting_counts_worked_out_once_on_home(self):
        lab = Section.objects.get(name="Laboratory Section")
        me = person("shonce", R.SUPERVISOR, section=lab)
        self.client.force_login(me.user)
        from homepage import kpis

        with mock.patch.object(kpis, "waiting_for_me", wraps=kpis.waiting_for_me) as spy:
            self.client.get(reverse("homepage:home"))
        self.assertEqual(spy.call_count, 1)
