"""HR Admin console B (owner choice 2026-12-15): sidebar section labels, Ctrl K hint, and the HR Administrator
tab's quick HR actions and "Waiting longest" list. Made-up people only."""

from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import RoleAssignment as R
from leave.models import LeaveApplication
from orgstructure.models import Section

from . import role_tabs
from .tests import cto, emp, leave


class HrConsoleTests(TestCase):
    def setUp(self):
        self.lab = Section.objects.get(name="Laboratory Section")
        self.hra = emp("hcadmin", role=R.HR_ADMINISTRATOR)
        self.staff = emp("hcstaff", self.lab)
        self.sup = emp("hcsup", self.lab, R.SUPERVISOR)

    def home(self, who):
        self.client.force_login(who.user)
        return self.client.get(reverse("homepage:home")).content.decode()

    def test_hr_admin_sidebar_has_three_section_labels_in_order(self):
        html = self.home(self.hra)
        labels = ['class="nav-section-label">My work<', 'class="nav-section-label">Services<',
                  'class="nav-section-label">HR management<']
        positions = [html.find(x) for x in labels]
        self.assertTrue(all(p > 0 for p in positions), positions)
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(html.count('class="nav-section-label">My work<'), 1)

    def test_employee_without_hr_admin_never_sees_hr_management_label(self):
        html = self.home(self.staff)
        self.assertIn('class="nav-section-label">My work<', html)
        self.assertNotIn("HR management", html)

    def test_go_to_page_shows_ctrl_k(self):
        html = self.home(self.staff)
        self.assertIn("Go to a page... (Ctrl K)", html)
        self.assertIn('aria-keyshortcuts="Control+K"', html)

    def test_waiting_longest_is_oldest_first_with_role_tags(self):
        new = leave(self.staff, "VL", LeaveApplication.SUBMITTED)
        old = cto(self.sup, "SUBMITTED")
        LeaveApplication.objects.filter(pk=new.pk).update(submitted_at=timezone.now() - timedelta(days=1))
        type(old).objects.filter(pk=old.pk).update(submitted_at=timezone.now() - timedelta(days=6))
        rows = role_tabs.urgent_rows()
        self.assertEqual([r["type"] for r in rows], ["CTO", "Leave"])
        self.assertEqual([r["tag"] for r in rows], ["SUPV", "EMP"])
        self.assertEqual(rows[0]["level"], "late")
        self.assertEqual(rows[1]["level"], "")
        self.assertTrue(rows[0]["stage"])

    def test_finished_requests_are_not_listed_and_limit_is_kept(self):
        leave(self.staff, "VL", LeaveApplication.APPROVED)
        self.assertEqual(role_tabs.urgent_rows(), [])
        for _ in range(4):
            leave(self.staff, "VL", LeaveApplication.SUBMITTED)
        self.assertEqual(len(role_tabs.urgent_rows(limit=3)), 3)

    def test_hr_admin_tab_shows_quick_actions_and_list(self):
        leave(self.staff, "VL", LeaveApplication.SUBMITTED)
        self.client.force_login(self.hra.user)
        r = self.client.get(reverse("homepage:role_tab", args=["hr_admin"]))
        self.assertEqual(r.status_code, 200)
        for text in ("Quick HR actions", "Import biometric attendance", "Post approved corrections",
                     "Waiting longest", "role-tag-emp", reverse("homepage:pending_applications_list")):
            self.assertContains(r, text)

    def test_other_roles_still_cannot_open_the_hr_admin_tab(self):
        self.client.force_login(self.sup.user)
        self.assertEqual(self.client.get(reverse("homepage:role_tab", args=["hr_admin"])).status_code, 403)
