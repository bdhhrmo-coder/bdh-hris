"""Homepage plan Stage 2 (owner, 2026-12-06; Image 3): quick-action tiles, My HR Summary, Announcements,
My Pending Actions, the employee's own approved leave and CTO (decision H6) and the "For my role" block
(decision H4). Made-up people only."""

from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import RoleAssignment as R
from announcements.models import Announcement
from employees.models import EmployeeProfileEditRequest
from orgstructure.models import Section

from . import kpis
from .tests import TODAY, cto, emp, leave


def tiles(client, who):
    client.force_login(who.user)
    return {t["label"]: t for t in client.get(reverse("homepage:home")).context["quick_actions"]}


class QuickActionTilesTests(TestCase):
    def test_five_tiles_in_image_3_order(self):
        e = emp("s2tiles")
        self.client.force_login(e.user)
        labels = [t["label"] for t in self.client.get(reverse("homepage:home")).context["quick_actions"]]
        self.assertEqual(labels, ["File Leave / CTO Request", "Request Exchange of Duty", "Submit HR Request",
                                  "Update My Profile", "HR Documents"])

    def test_tile_with_several_choices_opens_a_list_and_falls_back_to_the_first(self):
        t = tiles(self.client, emp("s2choice"))["Submit HR Request"]
        self.assertGreaterEqual(len(t["choices"]), 2)
        self.assertEqual(t["url"], t["choices"][0]["url"])
        self.assertNotIn("File for a group", [c["label"] for c in t["choices"]])   # an employee cannot file one

    def test_supervisor_gets_file_for_a_group(self):
        lab = Section.objects.get(name="Laboratory Section")
        t = tiles(self.client, emp("s2sup", lab, R.SUPERVISOR))["Submit HR Request"]
        self.assertIn("File for a group", [c["label"] for c in t["choices"]])

    def test_no_employee_record_no_tiles(self):
        from django.contrib.auth.models import User

        self.client.force_login(User.objects.create_user("s2noemp", password="x"))
        r = self.client.get(reverse("homepage:home"))
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, 'aria-label="Quick actions"')
        self.assertNotContains(r, "My HR Summary")


class SummaryTests(TestCase):
    def test_regular_sees_vl_and_sl_and_cto(self):
        self.client.force_login(emp("s2reg").user)
        r = self.client.get(reverse("homepage:home"))
        self.assertEqual([t["short"] for t in r.context["leave_tiles"]], ["VL", "SL"])
        self.assertIsNotNone(r.context["cto_tile"])
        self.assertContains(r, "Figures as of")

    def test_coh_cto_not_applicable(self):
        self.client.force_login(emp("s2coh", role=R.CHIEF_OF_HOSPITAL).user)
        r = self.client.get(reverse("homepage:home"))
        self.assertIsNone(r.context["cto_tile"])
        self.assertContains(r, "Not applicable")

    def test_returned_counts_only_own_requests(self):
        me, other = emp("s2ret"), emp("s2retother")
        leave(me, "VL", "RETURNED")
        leave(other, "VL", "RETURNED")
        cto(me, "RETURNED")
        rows = dict((label, n) for label, n, _ in kpis.returned_to_me(me, me.user))
        self.assertEqual(rows, {"Leave": 1, "CTO": 1})
        self.client.force_login(me.user)
        r = self.client.get(reverse("homepage:home"))
        self.assertEqual(r.context["returned_total"], 2)
        self.assertContains(r, "returned to you for correction")

    def test_pending_tile_counts_own_pending_only(self):
        me, other = emp("s2pen"), emp("s2penother")
        leave(me, "VL", "SUBMITTED")
        leave(other, "VL", "SUBMITTED")
        self.client.force_login(me.user)
        self.assertEqual(self.client.get(reverse("homepage:home")).context["my_pending"], 1)


class MyApprovedLeaveAndCtoTests(TestCase):
    """Decision H6: an employee sees only their own approved leave and CTO dates, never anyone else's."""

    def test_own_only_and_from_today_on(self):
        me, other = emp("s2up"), emp("s2upother")
        leave(me, "VL", "APPROVED", TODAY + timedelta(days=3), TODAY + timedelta(days=4))
        leave(me, "VL", "APPROVED", TODAY - timedelta(days=9), TODAY - timedelta(days=8))   # past: left out
        leave(me, "VL", "SUBMITTED", TODAY + timedelta(days=6), TODAY + timedelta(days=6))  # not approved
        cto(me, "APPROVED", TODAY + timedelta(days=10), TODAY + timedelta(days=10))
        leave(other, "SL", "APPROVED")
        self.client.force_login(me.user)
        r = self.client.get(reverse("homepage:home"))
        rows = r.context["my_upcoming"]
        self.assertEqual([x["kind"] for x in rows], ["Leave", "CTO"])
        self.assertNotContains(r, "S2Upother")
        self.assertContains(r, "My approved leave and CTO")


class AnnouncementsAndPendingActionsTests(TestCase):
    def test_latest_three_with_new_marker(self):
        hr = emp("s2annhr", role=R.HR_ADMINISTRATOR)
        now = timezone.now()
        for i in range(4):
            Announcement.objects.create(announcement_type=Announcement.POLICY, title=f"Made-up notice {i}",
                                        date_issued=TODAY, effective_date=TODAY, summary="x",
                                        status=Announcement.PUBLISHED, created_by=hr.user,
                                        published_at=now - timedelta(days=10 * i))
        self.client.force_login(emp("s2annstaff").user)
        r = self.client.get(reverse("homepage:home"))
        rows = r.context["announcements"]
        self.assertEqual(len(rows), 3)
        self.assertEqual(sum(1 for a in rows if a.is_new), 1)
        self.assertContains(r, reverse("announcements:list"))

    def test_profile_changes_wait_for_the_hr_administrator(self):
        hra, staff = emp("s2pchr", role=R.HR_ADMINISTRATOR), emp("s2pcstaff")
        EmployeeProfileEditRequest.objects.create(employee=staff, field_name="email", requested_value="a@b.test")
        EmployeeProfileEditRequest.objects.create(employee=hra, field_name="email", requested_value="c@d.test")
        self.client.force_login(hra.user)
        r = self.client.get(reverse("homepage:home"))
        waiting = dict((label, n) for label, n, _ in r.context["waiting"])
        self.assertEqual(waiting.get("Profile changes"), 1)   # never their own
        self.assertContains(r, 'class="title-badge"')
        self.client.force_login(staff.user)
        self.assertContains(self.client.get(reverse("homepage:home")), "Nothing waiting for you.")


class RoleBlockTests(TestCase):
    """Stage 3b: the Stage 2 role block became role tabs (one per role held)."""

    def test_role_tabs_for_hr_and_supervisor_not_employees(self):
        lab = Section.objects.get(name="Laboratory Section")
        for who, key, text in ((emp("s2rbhr", role=R.HR_PROCESSOR), "hr_proc", "Waiting for my review"),
                               (emp("s2rbsup", lab, R.SUPERVISOR), "supervisor", "Absent today")):
            self.client.force_login(who.user)
            self.assertContains(self.client.get(reverse("homepage:home")), reverse("homepage:role_tab", args=[key]))
            self.assertContains(self.client.get(reverse("homepage:role_tab", args=[key])), text)
        self.client.force_login(emp("s2rbstaff", lab).user)
        self.assertNotContains(self.client.get(reverse("homepage:home")), 'id="role-panel"')
        self.assertEqual(self.client.get(reverse("homepage:role_tab", args=["supervisor"])).status_code, 403)

    def test_headcount_only_for_hospital_wide_scope(self):
        lab = Section.objects.get(name="Laboratory Section")
        self.client.force_login(emp("s2hcao", role=R.ADMINISTRATIVE_OFFICER).user)
        self.assertIsNotNone(self.client.get(reverse("homepage:role_tab", args=["ao_coh"])).context["headcount"])
        self.client.force_login(emp("s2hcsup", lab, R.SUPERVISOR).user)
        self.assertNotIn("headcount", self.client.get(reverse("homepage:role_tab", args=["supervisor"])).context)
