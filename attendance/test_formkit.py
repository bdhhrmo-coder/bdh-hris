"""Attendance corrections on formkit (Part B, owner approval 2026-12-13): the one-column pages post the
same fields and save exactly what the old pages saved. Made-up data only."""

from django.test import TestCase, override_settings
from django.urls import reverse

from formkit.testing import same_save

from .models import AttendanceCorrectionLine, AttendanceCorrectionRequest, AttendanceCorrectionRequestAction
from accounts.models import RoleAssignment

from .models import AttendanceRecord
from .tests import line, lines_post, make_employee


def made():
    return {"request": AttendanceCorrectionRequest.objects.all(), "lines": AttendanceCorrectionLine.objects.all(),
            "log": AttendanceCorrectionRequestAction.objects.all(), "attendance": AttendanceRecord.objects.all()}


SKIP = ("request", "acted_at", "filed_by", "record")


class AttendanceFormkitTests(TestCase):
    def setUp(self):
        self.employee = make_employee("fkatt1", "EMP-FKATT1")
        self.processor = make_employee("fkattproc", "EMP-FKATTP", role=RoleAssignment.HR_PROCESSOR)
        self.admin_hr = make_employee("fkattadm", "EMP-FKATTA", role=RoleAssignment.HR_ADMINISTRATOR)

    def test_formal_saves_what_the_old_page_saved(self):
        self.client.force_login(self.employee.user)
        data = lines_post(line("2026-05-05", reason_category="FAILED_ATTEMPT"),
                          line("2026-05-06", time_in="07:58", time_out="17:02", reason_category="OFFLINE"))
        saved = same_save(self, self.client, reverse("attendance:formal_correction_apply"), data, made,
                          "attendance", skip=SKIP)
        self.assertEqual(len(saved["lines"]), 2)

    def test_minor_saves_what_the_old_page_saved(self):
        for who in (self.processor, self.admin_hr):       # HR Administrator: self-authorized, records written
            self.client.force_login(who.user)
            data = lines_post(line("2026-05-01", reason="Device misread"), employee=self.employee.pk)
            same_save(self, self.client, reverse("attendance:minor_correction_create"), data, made,
                      "attendance_minor", skip=SKIP + ("recorded_by", "notes"))
            AttendanceCorrectionRequest.objects.all().delete()
            AttendanceRecord.objects.all().delete()

    def test_returned_edit_saves_what_the_old_page_saved(self):
        self.client.force_login(self.processor.user)
        self.client.post(reverse("attendance:minor_correction_create"),
                         lines_post(line("2026-05-01", reason="Device misread"), employee=self.employee.pk))
        correction = AttendanceCorrectionRequest.objects.get()
        self.client.force_login(self.admin_hr.user)
        self.client.post(reverse("attendance:correction_action", args=[correction.pk]),
                         {"action": "return", "notes": "Wrong date"})
        self.client.force_login(self.processor.user)
        data = lines_post(line("2026-05-03", reason="Device misread"), resubmit_note="Fixed the date")
        url = reverse("attendance:correction_edit", args=[correction.pk])
        page = self.client.get(url).content.decode()
        self.assertIn("Wrong date", page)
        same_save(self, self.client, url, data, made, "attendance_minor", skip=SKIP)

    @override_settings(FORMKIT_FORMS=("attendance",))
    def test_formal_layout_and_errors(self):
        self.client.force_login(self.employee.user)
        page = self.client.get(reverse("attendance:formal_correction_apply")).content.decode()
        self.assertIn("formkitSingle", page)
        self.assertIn("ICTU or HR validates (by reason)", page)
        r = self.client.post(reverse("attendance:formal_correction_apply"),
                             lines_post(line("2026-05-05"), line("2026-05-06", reason_category="FAILED_ATTEMPT")))
        self.assertContains(r, "correction. Nothing was submitted.")
        self.assertContains(r, "Date 1: ")
        self.assertFalse(AttendanceCorrectionRequest.objects.exists())

    @override_settings(FORMKIT_FORMS=("attendance_minor",))
    def test_minor_own_record_refused_in_summary(self):
        self.client.force_login(self.processor.user)
        r = self.client.post(reverse("attendance:minor_correction_create"),
                             lines_post(line("2026-05-01", reason="x"), employee=self.processor.pk))
        self.assertContains(r, "Another HR staff member must file a correction of your own attendance.")
        self.assertContains(r, 'href="#id_employee"')

    @override_settings(FORMKIT_FORMS=())
    def test_switch_off_keeps_the_old_pages(self):
        self.client.force_login(self.employee.user)
        self.assertNotContains(self.client.get(reverse("attendance:formal_correction_apply")), "formkitSingle")
