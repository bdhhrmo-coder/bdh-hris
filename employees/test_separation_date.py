"""Separation date by HR (owner 2026-12-23). Made-up names only."""

from datetime import date

from django.test import TestCase
from django.urls import reverse

from accounts.models import RoleAssignment as R
from auditlog.aggregation import _rows_from_employee_edit_history

from .forms import EmployeeForm
from .models import EmployeeEditHistory
from .test_navigation import person


class SeparationDateTests(TestCase):
    def setUp(self):
        self.proc = person("sdproc", R.HR_PROCESSOR)
        self.hra = person("sdhra", R.HR_ADMINISTRATOR)
        self.sys = person("sdsys", R.SYSTEM_ADMINISTRATOR)
        self.ao = person("sdao", R.ADMINISTRATIVE_OFFICER)
        self.emp = person("sdemp")
        self.url = reverse("cto:separation")

    def post(self, actor, employee=None, day="2026-12-15", reason="Resignation letter, Dec 1"):
        self.client.force_login(actor.user)
        r = self.client.post(self.url, {"what": "date", "date-employee": (employee or self.emp).pk,
                                        "date-separation_date": day, "date-reason": reason})
        (employee or self.emp).refresh_from_db()
        return r

    def test_hr_processor_and_administrator_record_correct_and_clear(self):
        self.assertRedirects(self.post(self.proc), self.url)
        self.assertEqual(self.emp.separation_date, date(2026, 12, 15))
        self.post(self.hra, day="2026-12-16", reason="Wrong date")
        self.assertEqual(self.emp.separation_date, date(2026, 12, 16))
        self.post(self.proc, day="", reason="Withdrew the resignation")
        self.assertIsNone(self.emp.separation_date)
        rows = _rows_from_employee_edit_history(EmployeeEditHistory.objects.filter(employee=self.emp))
        self.assertEqual({r["action"] for r in rows}, {"Edited Separation date"})
        self.assertEqual(len(rows), 3)

    def test_saving_changes_nothing_else(self):
        self.post(self.proc)
        self.assertTrue(self.emp.is_active)
        self.assertIsNone(self.emp.archived_at)
        self.assertEqual((self.emp.separation_status, self.emp.last_day_of_service), ("", None))
        self.client.force_login(self.hra.user)
        self.assertContains(self.client.get(self.url), "Still open")

    def test_refusals(self):
        self.assertContains(self.post(self.proc, employee=self.proc), "cannot record your own separation date")
        self.assertIsNone(self.proc.separation_date)
        self.post(self.proc, reason="  ")
        self.assertIsNone(self.emp.separation_date)
        self.assertContains(self.post(self.proc, day="2020-01-01"), "cannot be before the date hired")
        self.assertIsNone(self.emp.separation_date)
        for who in (self.ao, self.emp):  # the AO may open the page (D3) but not record the date
            self.assertEqual(self.post(who).status_code, 403)
        self.assertIsNone(self.emp.separation_date)

    def test_ao_does_not_see_the_date_form(self):
        self.client.force_login(self.ao.user)
        self.assertNotContains(self.client.get(self.url), "date-separation_date")

    def test_employee_record_form_locks(self):
        for actor, open_ in ((self.hra, True), (self.sys, True), (self.proc, False)):
            form = EmployeeForm(instance=self.emp, acting_employee=actor)
            self.assertEqual(not form.fields["separation_date"].disabled, open_)
        form = EmployeeForm(instance=self.emp, acting_employee=self.hra)
        self.assertTrue(form.fields["employee_id"].disabled and form.fields["is_active"].disabled)
        own = EmployeeForm(instance=self.hra, acting_employee=self.hra)
        self.assertTrue(own.fields["separation_date"].disabled)
