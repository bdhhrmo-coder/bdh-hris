"""Homepage Stage 3b (owner approved 2026-12-12): role tabs. Made-up people only."""

from django.test import TestCase
from django.urls import reverse

from accounts.models import RoleAssignment as R
from orgstructure.models import Section
from schedules.models import DutySchedule, ScheduleCell, ScheduleRow, ShiftCode

from employees.headcount import current_staff

from . import role_tabs
from .tests import TODAY, cto, emp, leave


def schedule_today(section, preparer, cells):
    """One RECORDED schedule for `section` with today's cell for each (employee, shift code or None)."""
    s = DutySchedule.objects.create(section=section, year=TODAY.year, month=TODAY.month, status=DutySchedule.RECORDED,
                                    prepared_by=preparer.user, cutoff_date=TODAY)
    for e, code in cells:
        row = ScheduleRow.objects.create(schedule=s, employee=e)
        ScheduleCell.objects.create(row=row, date=TODAY, shift=ShiftCode.objects.get(code=code) if code else None)
    return s


class RoleTabsTests(TestCase):
    def setUp(self):
        self.lab = Section.objects.get(name="Laboratory Section")
        self.pharm = Section.objects.get(name="Pharmacy Section")
        self.sup = emp("t3sup", self.lab, R.SUPERVISOR)
        self.a = emp("t3a", self.lab)
        self.b = emp("t3b", self.lab)
        self.c = emp("t3c", self.lab)
        self.d = emp("t3d", self.lab)
        self.out = emp("t3out", self.pharm)

    def tab(self, who, key):
        self.client.force_login(who.user)
        return self.client.get(reverse("homepage:role_tab", args=[key]))

    def test_one_tab_per_role_and_no_tab_bar_for_one_role(self):
        self.assertEqual([k for k, _ in role_tabs.tabs_for(self.sup)], ["supervisor"])
        self.client.force_login(self.sup.user)
        home = self.client.get(reverse("homepage:home")).content.decode()
        self.assertIn('id="role-panel"', home)
        self.assertNotIn('role="tablist"', home)
        both = emp("t3aosup", self.lab, R.ADMINISTRATIVE_OFFICER)
        R.objects.create(employee=both, role=R.SUPERVISOR, section=self.lab)
        self.assertEqual([k for k, _ in role_tabs.tabs_for(both)], ["ao_coh", "supervisor"])
        self.client.force_login(both.user)
        home = self.client.get(reverse("homepage:home")).content.decode()
        self.assertIn('role="tablist"', home)
        self.assertIn(reverse("homepage:role_tab", args=["supervisor"]), home)
        self.assertEqual(role_tabs.tabs_for(None), [])

    def test_a_tab_the_person_does_not_hold_is_refused(self):
        for key in ("ao_coh", "hr_admin", "hr_proc", "sysadmin", "nonsense"):
            self.assertEqual(self.tab(self.sup, key).status_code, 403)
        self.assertEqual(self.tab(self.sup, "supervisor").status_code, 200)

    def test_supervisor_coverage_by_category_only(self):
        schedule_today(self.lab, self.sup, [(self.a, "7A-7P"), (self.b, "7A-7P"), (self.c, "OFF"), (self.d, "7P-7A")])
        leave(self.b, "SL", "RECORDED")   # on duty on paper, but on approved leave: counts as Leave
        cto(self.d, "APPROVED")
        r = self.tab(self.sup, "supervisor")
        self.assertEqual(r.context["on_duty_total"], 1)
        self.assertEqual(dict(r.context["other"]), {"Leave": 1, "CTO": 1, "Off duty": 1, "Not scheduled": 1})  # sup
        self.assertNotContains(r, "Sick Leave")
        self.assertNotContains(r, "T3Out")   # other section never shown
        self.assertContains(r, "On duty today by shift")

    def test_ao_tab_has_no_leave_type_and_hr_admin_tab_does(self):
        leave(self.a, "SL", "RECORDED")
        ao = emp("t3ao", role=R.ADMINISTRATIVE_OFFICER)
        hra = emp("t3hra", role=R.HR_ADMINISTRATOR)
        r = self.tab(ao, "ao_coh")
        self.assertEqual(r.context["absent_count"], 1)
        self.assertNotContains(r, "Sick Leave")
        self.assertContains(r, "Pending requests by type")
        r = self.tab(hra, "hr_admin")
        self.assertContains(r, "Sick Leave")   # HR sees the leave type in the month list (CLAUDE.md 8B)
        self.assertContains(r, "Headcount by section")
        self.assertContains(r, "Pending requests by type")

    def test_pending_by_type_with_oldest_age(self):
        leave(self.a, "VL", "SUBMITTED")
        leave(self.b, "VL", "SUBMITTED")
        cto(self.c, "SUBMITTED")
        r = self.tab(emp("t3hra2", role=R.HR_ADMINISTRATOR), "hr_admin")
        by = {g["label"]: g for g in r.context["pending_by"]}
        self.assertEqual(by["Leave"]["count"], 2)
        self.assertEqual(by["Leave"]["oldest_days"], 0)
        self.assertEqual(r.context["pending_apps_total"], 3)

    def test_hr_processor_sees_only_what_waits_for_them(self):
        hrp = emp("t3hrp", role=R.HR_PROCESSOR)
        leave(self.a, "VL", "ENDORSED_BY_SUPERVISOR")   # waits for HR
        leave(self.b, "VL", "SUBMITTED")                # waits for the Supervisor
        r = self.tab(hrp, "hr_proc")
        self.assertEqual(r.context["waiting_total"], 1)
        self.assertEqual([row["employee"] for row in r.context["oldest"]], [self.a])
        self.assertNotContains(r, "Vacation")

    def test_hr_processor_tab_keeps_absent_headcount_and_month_lists(self):
        # Owner 2026-12-12: added back next to the review queue.
        from django.utils import timezone

        hrp = emp("t3hrp2", role=R.HR_PROCESSOR)
        leave(self.a, "SL", "RECORDED")
        leave(self.b, "VL", "SUBMITTED")   # waits for the Supervisor, not for HR
        self.out.archived_at = timezone.now()
        self.out.save()
        r = self.tab(hrp, "hr_proc")
        self.assertEqual(r.context["absent_count"], 1)
        self.assertEqual(r.context["headcount"], role_tabs.kpis.headcount())
        self.assertNotIn(self.out, list(current_staff()))
        self.assertEqual(r.context["pending_apps_total"], 0)   # only the requests they handle
        self.assertContains(r, "Pending requests I handle")
        self.assertContains(r, "On leave this month")
        self.assertContains(r, "Sick Leave")   # HR sees the leave type (8B)

    def test_system_administrator_sees_accounts_only(self):
        leave(self.a, "SL", "RECORDED")
        sysad = emp("t3sys", role=R.SYSTEM_ADMINISTRATOR)
        r = self.tab(sysad, "sysadmin")
        self.assertContains(r, "Active accounts per role")
        self.assertContains(r, "User accounts and roles")
        for private in ("T3A", "Sick Leave", "Leave", "absent"):
            self.assertNotContains(r, private)

    def test_bar_chart_folds_long_lists_and_says_when_empty(self):
        self.assertIn("No data here", role_tabs.bar_chart([], "T", "No data here"))
        svg = role_tabs.bar_chart([{"label": f"S{i}", "count": i + 1} for i in range(14)], "T")
        self.assertEqual(svg.count('class="bar bar-h"'), 10)
        self.assertIn("Others", svg)
        self.assertIn("&lt;b&gt;", role_tabs.bar_chart([{"label": "<b>", "count": 1}], "T"))  # labels escaped
