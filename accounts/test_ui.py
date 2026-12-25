"""Batch 3 screen polish: the shared files are loaded and wired in."""

import re

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.messages import get_messages  # noqa: F401
from django.test import TestCase
from django.urls import reverse

from employees.models import Employee

from .test_theme import contrast

PASSWORD = "testpass123"


class SharedUiTests(TestCase):
    def setUp(self):
        user = User.objects.create_user("uiuser", password=PASSWORD)
        Employee.objects.create(user=user, employee_id="UI-1", surname="Ui", first_name="Test")
        self.client.login(username="uiuser", password=PASSWORD)

    def test_pages_load_one_shared_stylesheet_and_script(self):
        html = self.client.get(reverse("notifications:notification_list")).content.decode()
        self.assertIn("css/animations.css", html)
        self.assertEqual(html.count("js/ui.js"), 1)

    def test_django_messages_become_toasts(self):
        r = self.client.post(reverse("password_change"), {
            "old_password": PASSWORD, "new_password1": "N3w-Passw0rd!x", "new_password2": "N3w-Passw0rd!x"}, follow=True)
        html = r.content.decode()
        self.assertIn('data-toast="success"', html)
        self.assertIn("Your password has been changed.", html)


class MotionStandardTests(TestCase):
    """Owner 2026-12-24 (CLAUDE.md §36): one confirmation box; pages, tables and charts do not animate."""

    def test_no_template_uses_the_browser_pop_up(self):
        used = [str(p) for p in settings.BASE_DIR.glob("*/templates/**/*.html") if "return confirm(" in p.read_text(encoding="utf-8")]
        self.assertEqual(used, [])

    def test_charts_pages_and_confirm_icon_do_not_animate(self):
        css = settings.BASE_DIR / "static" / "css"
        animations = (css / "animations.css").read_text(encoding="utf-8")
        for gone in ("bar-grow", "line-draw", "pie-sweep", "icon-shake"):
            self.assertNotIn(gone, animations)
        self.assertNotIn("animation: fade-in", (css / "app.css").read_text(encoding="utf-8"))


class ReadabilityTests(TestCase):
    """Readability pass (CLAUDE.md section 37): text colours that were too faint stay fixed."""

    def css(self):
        return (settings.BASE_DIR / "static" / "css" / "app.css").read_text(encoding="utf-8")

    def test_status_badges_reach_4_5_to_1_in_light_mode(self):
        root = self.css().split(":root {", 1)[1].split("\n}", 1)[0]
        light = dict(re.findall(r"(--[a-z0-9-]+):\s*(#[0-9a-f]{6})", root))
        for name in ("amber", "green", "red"):
            strong = light[f"--{name}-600"] if name == "amber" else light[f"--{name}-700"]
            minimum = 4.5 if name != "red" else 4.0  # brand Red, the owner's colour
            self.assertGreaterEqual(contrast(strong, light[f"--{name}-100"]), minimum, name)

    def test_approve_buttons_have_a_dark_enough_green_in_dark_mode(self):
        self.assertIn('html[data-theme="dark"] .row-actions button[value="approve"] { background: #1f7a3d; }', self.css())
        self.assertGreaterEqual(contrast("#ffffff", "#1f7a3d"), 4.5)


class LoginEntranceTests(TestCase):
    def test_entrance_plays_on_page_load_but_not_after_a_failed_login(self):
        self.assertContains(self.client.get("/hris/login/"), 'class="login-card entrance"')
        failed = self.client.post("/hris/login/", {"username": "nobody", "password": "x"})
        self.assertContains(failed, 'class="login-card is-shaking"')  # one small shake (owner 2026-12-10)
        self.assertNotContains(failed, "login-card entrance")


class AccordionTests(TestCase):
    def setUp(self):
        from accounts.models import RoleAssignment

        user = User.objects.create_user("acc", password=PASSWORD)
        self.emp = Employee.objects.create(user=user, employee_id="ACC-1", surname="Acc", first_name="T")
        RoleAssignment.objects.create(employee=self.emp, role=RoleAssignment.HR_ADMINISTRATOR)
        other = Employee.objects.create(employee_id="ACC-2", surname="Other", first_name="T")
        self.other = other
        self.client.force_login(user)

    def test_profile_first_section_open_others_closed_with_aria(self):
        html = self.client.get(reverse("employees:employee_detail", args=[self.other.pk])).content.decode()
        self.assertEqual(html.count('class="card accordion"'), 3)
        self.assertIn('aria-controls="acc-details"', html)
        self.assertIn('id="acc-details" role="region"', html)
        self.assertEqual(html.count('aria-expanded="true"'), 1)
        self.assertEqual(html.count('aria-expanded="false"'), 2)

    def test_attendance_corrections_open_when_one_was_returned(self):
        from attendance.models import AttendanceCorrectionRequest

        url = reverse("attendance:my_attendance")
        self.assertIn('aria-expanded="false"', self.client.get(url).content.decode())
        AttendanceCorrectionRequest.objects.create(correction_type="FORMAL", employee=self.emp, validator="HR",
                                                  status="RETURNED", filed_by=self.emp.user)
        html = self.client.get(url).content.decode()
        self.assertNotIn('aria-expanded="false"', html)
