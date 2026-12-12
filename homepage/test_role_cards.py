"""Batch 6 Step 3: Home cards per role (max 5, actions first) and the
Dashboard's top row + folding sections."""

import re
from datetime import date

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from accounts.models import RoleAssignment as R
from employees.models import Employee
from orgstructure.models import Section


def person(username, role=None, status="REGULAR", section=None):
    user = User.objects.create_user(username, password="x")
    e = Employee.objects.create(user=user, employee_id=username.upper(), surname=username.title(), first_name="T",
                                date_hired=date(2024, 1, 1), employment_status=status)
    if role:
        R.objects.create(employee=e, role=role, section=section)
    return e


def card_labels(html):
    """Homepage Stage 2 (owner, 2026-12-06; Image 3): the headings of the Home cards, in order."""
    return [re.sub(r"<[^>]+>|\s+", " ", h).strip().split("  ")[0].strip()
            for h in re.findall(r'<h2 id="h-[a-z]+" class="home-card-title">(.*?)</h2>', html, re.S)]


class HomeCardsTests(TestCase):
    def labels(self, employee):
        self.client.force_login(employee.user)
        return card_labels(self.client.get(reverse("homepage:home")).content.decode())

    def test_employee(self):
        self.assertEqual(self.labels(person("hcemp")),
                         ["My HR Summary", "Announcements", "My Pending Actions", "My Requests",
                          "My Duty Schedule", "My approved leave and CTO", "Calendar",
                          "Scheduled Activities", "HR Services"])

    def test_cosp_balances_show_cosp_leave_not_vacation(self):
        e = person("hccosp", status="COSP")
        self.client.force_login(e.user)
        r = self.client.get(reverse("homepage:home"))
        self.assertEqual([t["short"] for t in r.context["leave_tiles"]], ["COSP Leave"])
        self.assertContains(r, "COSP Leave")
        self.assertNotContains(r, "Vacation Leave")

    def test_supervisor(self):
        lab = Section.objects.get(name="Laboratory Section")
        self.assertEqual(self.labels(person("hcsup", R.SUPERVISOR, section=lab)),
                         ["My HR Summary", "Announcements", "My Pending Actions", "My Requests",
                          "My Duty Schedule", "For my role", "Calendar", "Scheduled Activities",
                          "HR Services"])

    def test_hr_ao_coh(self):
        for role in (R.HR_ADMINISTRATOR, R.ADMINISTRATIVE_OFFICER, R.CHIEF_OF_HOSPITAL):
            self.assertEqual(self.labels(person(f"hc{role[:8].lower()}", role)),
                             ["My HR Summary", "Announcements", "My Pending Actions", "My Requests",
                          "My Duty Schedule", "For my role", "Calendar", "Scheduled Activities",
                          "HR Services"])

    def test_ictu_and_system_admin(self):
        self.client.force_login(person("hcsys", R.SYSTEM_ADMINISTRATOR).user)
        # Stage 3b: the link sits in the System Administrator's role tab.
        html = self.client.get(reverse("homepage:home")).content.decode()
        self.assertIn(reverse("homepage:role_tab", args=["sysadmin"]), html)
        self.assertContains(self.client.get(reverse("homepage:role_tab", args=["sysadmin"])), "User accounts and roles")
        self.client.force_login(person("hcictu", R.ICTU_STAFF).user)
        self.assertNotIn(reverse("homepage:role_tab", args=["sysadmin"]),
                         self.client.get(reverse("homepage:home")).content.decode())


class DashboardLayoutTests(TestCase):
    def test_five_top_tiles_and_every_tile_kept(self):
        hr = person("dlhr", R.HR_ADMINISTRATOR)
        self.client.force_login(hr.user)
        html = self.client.get(reverse("dashboard:dashboard_home")).content.decode()
        top = html.split('class="kpi-grid dash-top"')[1].split("</div>\n</div>")[0]
        self.assertEqual(top.count('class="kpi-tile'), 5)
        self.assertEqual(html.count('class="kpi-tile'), 13)  # nothing removed or duplicated
        self.assertEqual(html.count('<details class="dash-section"'), 4)
