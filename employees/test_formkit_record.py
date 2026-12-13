"""Employee record edit on formkit (Part B #15, three panes): the new page posts the same fields and saves
exactly what the old page saved, including the edit history with its reason. Made-up data only."""

from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import RoleAssignment
from formkit.testing import same_save

from .models import EducationHistory, Employee, EmployeeEditHistory
from .tests import make_employee


class EmployeeRecordFormkitTests(TestCase):
    def setUp(self):
        self.hr = make_employee("hradmin_x", "EMP-901", role=RoleAssignment.HR_ADMINISTRATOR)
        self.target = make_employee("sample_y", "EMP-902", role=RoleAssignment.EMPLOYEE)
        self.client.force_login(self.hr.user)
        self.url = reverse("employees:employee_edit", args=[self.target.pk])

    def data(self, **kw):
        d = {"employee_id": self.target.employee_id, "surname": "Samplename", "first_name": "Test",
             "employment_status": self.target.employment_status, "reason": "Corrected per the PDS",
             "education_history-TOTAL_FORMS": "1", "education_history-INITIAL_FORMS": "0",
             "education_history-MIN_NUM_FORMS": "0", "education_history-MAX_NUM_FORMS": "1000",
             "education_history-0-education_level": "COLLEGE", "education_history-0-school": "Made-up College",
             "education_history-0-degree_course": "BS Nursing", "education_history-0-units_earned": ""}
        d.update(kw)
        return d

    def test_new_page_saves_what_the_old_page_saved(self):
        def made():
            return {"emp": Employee.objects.filter(pk=self.target.pk),
                    "history": EmployeeEditHistory.objects.all(), "edu": EducationHistory.objects.all()}
        same_save(self, self.client, self.url, self.data(), made, "employee_record",
                  skip=("changed_at", "employee", "user"))

    @override_settings(FORMKIT_FORMS=("employee_record",))
    def test_layout_and_reason_required(self):
        page = self.client.get(self.url).content.decode()
        for text in ('x-data="formkit(', "Personal information", "Education history", "Reason for this change"):
            self.assertIn(text, page)
        r = self.client.post(self.url, self.data(reason=""))
        self.assertContains(r, "correction. Nothing was submitted.")
        self.target.refresh_from_db()
        self.assertNotEqual(self.target.surname, "Samplename")


class NewEmployeeFormkitTests(TestCase):
    def test_new_page_saves_what_the_old_page_saved(self):
        sa = make_employee("sysadmin_z", "EMP-903", role=RoleAssignment.SYSTEM_ADMINISTRATOR)
        self.client.force_login(sa.user)
        same_save(self, self.client, reverse("employees:employee_create"),
                  {"employee_id": "EMP-999", "surname": "Newhire", "first_name": "Made", "is_active": "on"},
                  lambda: {"emp": Employee.objects.filter(employee_id="EMP-999")}, "employee_new",
                  skip=("user", "position_ref"))
        with override_settings(FORMKIT_FORMS=("employee_new",)):
            r = self.client.post(reverse("employees:employee_create"), {"employee_id": "", "surname": ""})
        self.assertContains(r, "correction. Nothing was submitted.")
