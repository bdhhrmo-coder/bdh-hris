"""User Accounts and Roles for the HR Administrator, roles only (owner 2026-12-23). Made-up names only."""

from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import RoleAssignment as R
from auditlog.aggregation import _rows_from_employee_edit_history
from employees.models import EmployeeEditHistory
from employees.test_navigation import person
from notifications.models import Notification
from orgstructure.models import Section, Unit


class HRRolesTests(TestCase):
    def setUp(self):
        self.hra = person("rlhra", R.HR_ADMINISTRATOR)
        self.emp = person("rlemp")
        self.lab = Section.objects.get(name="Laboratory Section")
        self.client.force_login(self.hra.user)

    def add(self, employee=None, **data):
        employee = employee or self.emp
        return self.client.post(reverse("roles_hr_detail", args=[employee.pk]),
                                {"role": R.ADMINISTRATIVE_OFFICER, "reason": "Office Order 1", **data})

    def end(self, ra, reason="Reassigned"):
        r = self.client.post(reverse("roles_hr_end", args=[ra.pk]), {"reason": reason}, follow=True)
        ra.refresh_from_db()
        return r

    def test_only_hr_administrators(self):
        ra = R.objects.create(employee=self.emp, role=R.ICTU_STAFF)
        for name, role in (("rlproc", R.HR_PROCESSOR), ("rlao", R.ADMINISTRATIVE_OFFICER),
                           ("rlcoh", R.CHIEF_OF_HOSPITAL), ("rlsys", R.SYSTEM_ADMINISTRATOR), ("rlnone", None)):
            self.client.force_login(person(name, role).user)
            self.assertEqual(self.client.get(reverse("roles_hr_list")).status_code, 403, name)
            self.assertEqual(self.add().status_code, 403, name)
            self.assertEqual(self.client.post(reverse("roles_hr_end", args=[ra.pk]), {"reason": "x"}).status_code, 403)
        ra.refresh_from_db()
        self.assertTrue(ra.is_active)

    def test_add_ao_role_is_logged_and_notified(self):
        self.assertEqual(self.add().status_code, 302)
        self.assertTrue(self.emp.has_role(R.ADMINISTRATIVE_OFFICER))
        self.assertEqual(R.objects.get(employee=self.emp).created_by, self.hra.user)
        rows = _rows_from_employee_edit_history(EmployeeEditHistory.objects.filter(employee=self.emp))
        self.assertEqual(rows[0]["action"], "Edited User role")
        self.assertIn("Office Order 1", rows[0]["detail"])
        self.assertTrue(Notification.objects.filter(recipient=self.emp).exists())

    def test_add_refusals(self):
        unit = Unit.objects.filter(is_active=True).first()
        self.add(role=R.SYSTEM_ADMINISTRATOR)
        self.add(reason="")
        self.add(role=R.SUPERVISOR)                                           # no scope
        self.add(role=R.SUPERVISOR, section=self.lab.pk, unit=unit.pk)        # both scopes
        self.add(section=self.lab.pk)                                         # AO has no scope
        self.add(end_date=(timezone.localdate() - timedelta(days=1)).isoformat())
        self.assertFalse(R.objects.filter(employee=self.emp).exists())
        self.add(role=R.SUPERVISOR, section=self.lab.pk)
        self.assertContains(self.add(role=R.SUPERVISOR, section=self.lab.pk), "already has this role")
        self.assertEqual(R.objects.filter(employee=self.emp).count(), 1)
        self.assertNotContains(self.client.get(reverse("roles_hr_detail", args=[self.emp.pk])),
                               'value="SYSTEM_ADMINISTRATOR"')

    def test_posted_oic_or_active_values_are_ignored(self):
        self.add(is_oic="on", is_active="", delegated_by=self.hra.pk)
        ra = R.objects.get(employee=self.emp)
        self.assertFalse(ra.is_oic)
        self.assertTrue(ra.is_active)
        self.assertIsNone(ra.delegated_by)

    def test_own_roles_are_view_only(self):
        self.assertEqual(self.add(employee=self.hra).status_code, 403)
        own = self.hra.role_assignments.get()
        self.assertContains(self.end(own), "cannot change your own roles")
        self.assertTrue(own.is_active)
        page = self.client.get(reverse("roles_hr_detail", args=[self.hra.pk]))
        self.assertContains(page, "These are your own roles")
        self.assertNotContains(page, "Add role")

    def test_end_role(self):
        ra = R.objects.create(employee=self.emp, role=R.ADMINISTRATIVE_OFFICER)
        self.end(ra, reason="")
        self.assertTrue(ra.is_active)
        self.assertContains(self.end(ra), "Nobody holds the Administrative Officer (AO) role now")
        self.assertFalse(self.emp.has_role(R.ADMINISTRATIVE_OFFICER))
        self.assertEqual((ra.is_active, ra.ended_by), (False, self.hra.user))
        self.assertTrue(R.objects.filter(pk=ra.pk).exists())  # kept, never deleted
        self.assertContains(self.end(ra), "already ended")

    def test_system_administrator_and_oic_lines_are_locked(self):
        sysadmin = person("rlsys2", R.SYSTEM_ADMINISTRATOR)
        self.assertContains(self.end(sysadmin.role_assignments.get()), "Only the System Administrator")
        oic = R.objects.create(employee=self.emp, role=R.SUPERVISOR, section=self.lab, is_oic=True,
                               delegated_by=sysadmin, start_date=timezone.localdate())
        self.assertContains(self.end(oic), "OIC screen")
        self.assertTrue(oic.is_active)
        self.assertTrue(sysadmin.has_role(R.SYSTEM_ADMINISTRATOR))

    def test_list_filters_and_menu(self):
        R.objects.create(employee=self.emp, role=R.ICTU_STAFF)
        page = self.client.get(reverse("roles_hr_list"), {"role": R.ICTU_STAFF})
        self.assertEqual([e.pk for e in page.context["people"]], [self.emp.pk])
        self.assertContains(self.client.get(reverse("menu_group", args=["admin"])), reverse("roles_hr_list"))
        R.objects.create(employee=self.hra, role=R.SYSTEM_ADMINISTRATOR)  # both roles: the full page only
        page = self.client.get(reverse("menu_group", args=["admin"]))
        self.assertNotContains(page, reverse("roles_hr_list"))
        self.assertContains(page, f'href="{reverse("admin:index")}"')

    def test_grants_no_access_to_system_administration(self):
        self.assertEqual(self.client.get("/admin/").status_code, 302)
