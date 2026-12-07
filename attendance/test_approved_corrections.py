"""fix-r3 item 4 (owner decisions 8 = A, 9 = A, 10 = A; 2026-12-07): "Approved Attendance Corrections" for HR.
Made-up people only."""

from datetime import date, time

from django.test import TestCase
from django.urls import reverse
from openpyxl import load_workbook
import io

from accounts.models import RoleAssignment as R
from leave.tests import make_employee
from orgstructure.models import Section, Unit

from .models import (AttendanceCorrectionLine as L, AttendanceCorrectionRequest as C,
                     AttendanceCorrectionRequestAction as X, AttendanceRecord)
from .views import _finalize_correction


class ApprovedCorrectionsTests(TestCase):
    def setUp(self):
        self.nursing = Section.objects.get(name="Nursing Service Section")
        self.er = Unit.objects.get(section=self.nursing, name="ER")
        self.lab = Section.objects.get(name="Laboratory Section")
        self.hra = make_employee("acmhra", "ACM-1", role=R.HR_ADMINISTRATOR)
        self.hrp = make_employee("acmhrp", "ACM-2", role=R.HR_PROCESSOR)
        self.nurse = make_employee("acmnurse", "ACM-3")
        self.nurse.sections.add(self.nursing)
        self.nurse.units.add(self.er)
        self.tech = make_employee("acmtech", "ACM-4")
        self.tech.sections.add(self.lab)

    def correction(self, who, day, status=C.APPROVED, **times):
        c = C.objects.create(correction_type=C.MINOR, employee=who, filed_by=self.hrp.user, status=C.SUBMITTED)
        L.objects.create(request=c, date=day, reason="Made-up reason", **times)
        if status == C.APPROVED:
            _finalize_correction(c, self.hra.user)
            X.objects.create(request=c, action="approve", resulting_status=C.APPROVED, acted_by=self.hra.user)
        c.status = status
        c.save()
        return c

    def get(self, who, **params):
        self.client.force_login(who.user)
        return self.client.get(reverse("attendance:approved_corrections"), params)

    def test_hr_only(self):
        for who, code in ((self.hra, 200), (self.hrp, 200), (self.nurse, 403)):
            self.assertEqual(self.get(who).status_code, code, who)
        for role in (R.SUPERVISOR, R.ADMINISTRATIVE_OFFICER, R.CHIEF_OF_HOSPITAL, R.SYSTEM_ADMINISTRATOR, R.ICTU_STAFF):
            other = make_employee(f"acm{role[:6].lower()}", f"ACM-{role[:4]}")
            R.objects.create(employee=other, role=role, section=self.nursing if role == R.SUPERVISOR else None)
            self.assertEqual(self.get(other).status_code, 403, role)

    def test_approved_only_with_earlier_and_corrected_entry(self):
        AttendanceRecord.objects.create(employee=self.nurse, date=date(2026, 12, 1), time_in=time(8, 30),
                                        recorded_by=self.hra.user)
        self.correction(self.nurse, date(2026, 12, 1), time_in=time(7, 58), time_out=time(17, 2))
        self.correction(self.tech, date(2026, 12, 2), is_absent=True)
        self.correction(self.nurse, date(2026, 12, 3), status=C.SUBMITTED, time_in=time(8, 0))
        self.correction(self.nurse, date(2026, 12, 4), status=C.RETURNED, time_in=time(8, 0))
        r = self.get(self.hrp, **{"from": "2026-12-01", "to": "2026-12-31"})
        rows = r.context["rows"]
        self.assertEqual([x["date"] for x in rows], [date(2026, 12, 1), date(2026, 12, 2)])
        self.assertEqual(rows[0]["earlier"], "AM in 8:30 AM")
        self.assertEqual(rows[0]["corrected"], "AM in 7:58 AM · PM out 5:02 PM")
        self.assertEqual(rows[1]["earlier"], "No entry")
        self.assertEqual(rows[1]["corrected"], "Absent")
        self.assertEqual(rows[0]["approver"], "T. Acmhra")
        self.assertEqual(rows[0]["area"], "ER")

    def test_date_filter_is_inclusive_and_area_and_employee_filters(self):
        for d in (date(2026, 11, 30), date(2026, 12, 1), date(2026, 12, 31), date(2027, 1, 1)):
            self.correction(self.nurse, d, time_in=time(8, 0))
        self.correction(self.tech, date(2026, 12, 15), time_in=time(8, 0))
        dates = lambda **p: [x["date"] for x in self.get(self.hra, **p).context["rows"]]  # noqa: E731
        self.assertEqual(dates(**{"from": "2026-12-01", "to": "2026-12-31"}),
                         [date(2026, 12, 1), date(2026, 12, 15), date(2026, 12, 31)])
        self.assertEqual(dates(**{"from": "2026-12-01", "to": "2026-12-31", "area": f"u{self.er.pk}"}),
                         [date(2026, 12, 1), date(2026, 12, 31)])
        self.assertEqual(dates(**{"from": "2026-12-01", "to": "2026-12-31", "area": f"s{self.lab.pk}"}),
                         [date(2026, 12, 15)])
        self.assertEqual(dates(**{"from": "2026-11-01", "to": "2027-01-31", "employee": str(self.tech.pk)}),
                         [date(2026, 12, 15)])

    def test_older_approvals_say_not_kept(self):
        c = self.correction(self.nurse, date(2026, 12, 1), time_in=time(8, 0))
        c.lines.update(earlier_saved=False, earlier_entry="")
        row = self.get(self.hra, **{"from": "2026-12-01", "to": "2026-12-01"}).context["rows"][0]
        self.assertTrue(row["earlier"].startswith("Not kept"))

    def test_excel_matches_the_screen(self):
        self.correction(self.nurse, date(2026, 12, 1), time_in=time(8, 0))
        self.correction(self.tech, date(2026, 12, 2), is_absent=True)
        r = self.get(self.hra, **{"from": "2026-12-01", "to": "2026-12-31", "format": "xlsx"})
        self.assertIn("attachment", r["Content-Disposition"])
        ws = load_workbook(io.BytesIO(r.content)).active
        data = [[c.value for c in row] for row in ws.iter_rows(min_row=2)]
        self.assertEqual(len(data), 2)
        self.assertEqual(data[1][5], "Absent")

    def test_in_hr_admin_menu_for_hr_only(self):
        self.client.force_login(self.hrp.user)
        self.assertContains(self.client.get(reverse("menu_group", args=["admin"])), "Approved Attendance Corrections")
        self.client.force_login(self.nurse.user)
        self.assertNotContains(self.client.get(reverse("homepage:home")), reverse("attendance:approved_corrections"))
