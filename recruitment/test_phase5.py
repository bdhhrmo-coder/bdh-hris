"""Recruitment Phase 5 (CLAUDE.md §29E): appointment, F51 requirements, employee record, F18 orientation and
handover. Made-up data only."""

from datetime import timedelta

from django.core.exceptions import ValidationError
from django.urls import reverse

from auditlog.aggregation import audit_rows
from employees.models import Employee

from . import appointment as AM
from . import selection as SL
from .models import Selection as SEL
from .test_phase4b import Base, T, TODAY

START = (TODAY + timedelta(days=10)).isoformat()


class AppointmentTests(Base):
    def setUp(self):
        super().setUp()
        c = self.c
        self.p.vacancies = 1
        self.p.save(update_fields=["vacancies"])
        self.submitted()
        s = SL.prepare(c.hrp, c.hrp.user, self.p, {"application": str(self.a1.pk), "nature": "COSP",
                                                   "effective_on": START})
        SL.decide(c.ao, c.ao.user, s, "recommend")
        self.s = s

    def approve(self):
        SL.decide(self.c.coh, self.c.coh.user, self.s, "approve")
        self.s = SEL.objects.get(pk=self.s.pk)

    def test_only_after_final_and_by_hr(self):
        c = self.c
        with self.assertRaises(ValidationError):  # not final yet (waiting for the COH)
            AM.record(c.hrp, c.hrp.user, self.s, {"reporting_on": START})
        self.approve()
        with self.assertRaises(ValidationError):
            AM.record(c.ao, c.ao.user, self.s, {"reporting_on": START})
        a = AM.record(c.hrp, c.hrp.user, self.s, {"reporting_on": START, "reference": "COSP-001"})
        self.assertEqual(len(AM.pending(a)), 19)
        self.assertEqual(AM.status_text(a), "Waiting: employee record")

    def test_requirements_and_notice(self):
        c = self.c
        self.approve()
        a = AM.record(c.hrp, c.hrp.user, self.s, {"reporting_on": START})
        data = {f"req_{k}": "C" for k in ("pds", "birth", "clearance")}
        data.update(req_prc_id="NA", requirements_due=START)
        AM.set_requirements(c.hrp, c.hrp.user, a, data)
        a.refresh_from_db()
        self.assertEqual(len(AM.pending(a)), 15)
        text = AM.requirements_text(a)
        self.assertIn("Dear Ana Santos", text)
        self.assertIn("on or before", text)

    def test_employee_record_hr_admin_only_no_duplicates(self):
        c = self.c
        self.approve()
        a = AM.record(c.hrp, c.hrp.user, self.s, {"reporting_on": START})
        with self.assertRaises(ValidationError):  # HR Processor cannot create employee records
            AM.create_employee(c.hrp, c.hrp.user, a, {"employee_id": "NEW-001"})
        with self.assertRaises(ValidationError):  # ID already used
            AM.create_employee(c.hradmin, c.hradmin.user, a, {"employee_id": c.nurse.employee_id})
        e = AM.create_employee(c.hradmin, c.hradmin.user, a, {"employee_id": "NEW-001"})
        self.assertEqual((e.surname, e.first_name, e.employment_status, e.position),
                         ("Santos", "Ana", Employee.EMPLOYMENT_STATUS_COSP, self.p.position_title))
        self.assertEqual(str(e.date_hired), START)
        self.assertIsNone(e.user_id)  # no login account made here
        self.a1.applicant.refresh_from_db()
        self.assertEqual(self.a1.applicant.employee_id, e.pk)
        with self.assertRaises(ValidationError):  # only once
            AM.create_employee(c.hradmin, c.hradmin.user, a, {"employee_id": "NEW-002"})

    def test_possible_duplicate_needs_link_or_confirmation(self):
        c = self.c
        self.approve()
        old = Employee.objects.create(employee_id="OLD-1", surname="Santos", first_name="Ana",
                                      date_of_birth=self.a1.applicant.birth_date)
        a = AM.record(c.hrp, c.hrp.user, self.s, {"reporting_on": START})
        self.assertEqual(AM.duplicates(a), [old])
        with self.assertRaises(ValidationError):
            AM.create_employee(c.hradmin, c.hradmin.user, a, {"employee_id": "NEW-001"})
        with self.assertRaises(ValidationError):  # only one of the records found
            AM.link_employee(c.hradmin, c.hradmin.user, a, c.nurse.pk)
        AM.link_employee(c.hradmin, c.hradmin.user, a, old.pk)
        a.refresh_from_db()
        self.assertTrue(a.employee_linked)
        self.assertEqual(Employee.objects.filter(surname="Santos").count(), 1)

    def test_mobile_duplicate_found(self):
        c = self.c
        self.approve()
        old = Employee.objects.create(employee_id="OLD-2", surname="Other", first_name="Name",
                                      telephone_mobile="+63 917-000-0001")
        a = AM.record(c.hrp, c.hrp.user, self.s, {"reporting_on": START})
        self.assertIn(old, AM.duplicates(a))

    def test_orientation_and_handover(self):
        c = self.c
        self.approve()
        a = AM.record(c.hrp, c.hrp.user, self.s, {"reporting_on": START})
        with self.assertRaises(ValidationError):  # handover needs the employee record
            AM.handoff(c.hradmin, c.hradmin.user, a)
        AM.create_employee(c.hradmin, c.hradmin.user, a, {"employee_id": "NEW-001"})
        with self.assertRaises(ValidationError):  # signatures before every part
            AM.set_orientation(c.hrp, c.hrp.user, a, {"part_intro": T, "by_intro": "HRMO", "acknowledged_on": T})
        with self.assertRaises(ValidationError):  # who oriented
            AM.set_orientation(c.hrp, c.hrp.user, a, {"part_intro": T})
        data = {"oriented_on": T, "acknowledged_on": T, "confirmed_on": T}
        for k in ("intro", "paper", "policy", "admin", "tour"):
            data.update({f"part_{k}": T, f"by_{k}": "Made-up HR staff"})
        AM.set_orientation(c.hrp, c.hrp.user, a, data)
        a.refresh_from_db()
        self.assertEqual(AM.completed_on(a), TODAY)
        self.assertEqual(AM.status_text(a), "Ready to hand over")
        with self.assertRaises(ValidationError):
            AM.handoff(c.hrp, c.hrp.user, a)  # HR Administrator only
        AM.handoff(c.hradmin, c.hradmin.user, a)
        a.refresh_from_db()
        self.assertEqual(AM.status_text(a), "Handed over")
        with self.assertRaises(ValidationError):  # locked
            AM.set_requirements(c.hrp, c.hrp.user, a, {})
        with self.assertRaises(ValidationError):
            AM.reopen(c.hradmin, c.hradmin.user, a, "")
        AM.reopen(c.hradmin, c.hradmin.user, a, "F51 item found missing")
        text = " ".join(f"{r['action']} {r['detail']}" for r in audit_rows())
        self.assertIn("Appointment: Handed over (onboarding)", text)
        self.assertNotIn("Santos", text)

    def test_pages(self):
        c = self.c
        url = reverse("recruitment:appointment", args=[self.s.pk])
        self.client.force_login(c.hrp.user)
        self.assertEqual(self.client.get(url).status_code, 404)  # not final yet
        self.approve()
        self.assertEqual(self.client.get(url).status_code, 200)
        r = self.client.post(reverse("recruitment:appointment_act", args=[self.s.pk]),
                             {"what": "record", "reporting_on": START})
        self.assertEqual(r.status_code, 302)
        self.assertContains(self.client.get(url), "Pre-employment requirements")
        self.assertContains(self.client.get(reverse("recruitment:f18_print", args=[self.s.pk])),
                            "EMPLOYEE ORIENTATION AND ACKNOWLEDGEMENT")
        self.assertContains(self.client.get(reverse("recruitment:appointments")), "Santos")
        self.assertNotContains(self.client.get(url), "Create the employee record")  # HR Processor
        self.client.force_login(c.hradmin.user)
        self.assertContains(self.client.get(url), "Create the employee record")
        self.client.force_login(c.labhead.user)
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_form_layout(self):
        """Owner 2027-01-02: the page uses the Kaagapay form layout (steps, one step shown, buttons at the bottom)
        with the same inputs and POST; off = the old one-page layout."""
        from django.test import override_settings
        c = self.c
        url = reverse("recruitment:appointment", args=[self.s.pk])
        act = reverse("recruitment:appointment_act", args=[self.s.pk])
        self.approve()
        self.client.force_login(c.hrp.user)
        html = self.client.get(url).content.decode()
        self.assertIn("fk-formfirst", html)
        self.assertIn('data-fk-section="appointment"', html)
        self.assertNotIn('data-fk-section="requirements"', html)   # the other steps need a saved appointment
        self.assertIn(f'action="{act}"', html)
        r = self.client.post(act, {"what": "record", "reporting_on": START})
        self.assertRedirects(r, f"{url}?step=requirements", fetch_redirect_response=False)
        html = self.client.get(f"{url}?step=requirements").content.decode()
        for key in ("appointment", "requirements", "employee", "orientation", "handover"):
            self.assertIn(f'data-fk-section="{key}"', html)
        self.assertIn("start: 'requirements'", html)
        self.assertIn('name="req_', html)
        self.assertIn('value="requirements"', html)
        self.assertNotIn("Review", html.split('class="fk-actions"')[1].split("</form>")[0])
        # a refused action stays on its step
        r = self.client.post(act, {"what": "orientation", "acknowledged_on": START})
        self.assertTrue(r.url.endswith("?step=orientation"))
        with override_settings(FORMKIT_FORMS=()):
            html = self.client.get(url).content.decode()
        self.assertNotIn("fk-formfirst", html)
        self.assertIn("Pre-employment requirements", html)
