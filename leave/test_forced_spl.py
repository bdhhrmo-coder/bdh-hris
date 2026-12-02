"""Round 1 issue 4 (owner Decisions 2A, 3A, 4A, 2026-12-02): Forced Leave is taken from VL; SPL is 3 days a
year, not carried over; HR gets a Dec 1 shortfall list and nothing is deducted. Made-up data only."""

from datetime import date
from decimal import Decimal
from io import StringIO

from django.core.management import call_command
from django.db.models import Sum
from django.test import Client, TestCase
from django.urls import reverse

from accounts.models import RoleAssignment
from notifications.models import Notification
from orgstructure.models import Section

from .balances import compute_available_balance
from .forced import charged_type, forced_status, forced_taken, shortfall_list
from .models import LeaveApplication, LeaveCreditTransaction, LeaveType
from .tests import make_employee


class ForcedLeaveChargedToVLTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.section = Section.objects.get(name="Laboratory Section")
        self.emp = make_employee("fl_emp", "FL-1", date_hired=date(2018, 1, 1))  # long service: plenty of VL
        self.emp.sections.add(self.section)
        sup = make_employee("fl_sup", "FL-2", date_hired=date(2015, 1, 1))
        RoleAssignment.objects.create(employee=sup, role=RoleAssignment.SUPERVISOR, section=self.section)
        make_employee("fl_hr", "FL-3", role=RoleAssignment.HR_ADMINISTRATOR)
        make_employee("fl_ao", "FL-7", role=RoleAssignment.ADMINISTRATIVE_OFFICER)
        self.vl = LeaveType.objects.get(code="VL")
        self.forced = LeaveType.objects.get(code="MANDATORY")

    def _act(self, username, app, action, notes=""):
        self.client.login(username=username, password="testpass123")
        self.client.post(reverse("leave:leave_action", args=[app.pk]), {"action": action, "notes": notes})
        app.refresh_from_db()

    def _ledger(self, leave_type):
        return LeaveCreditTransaction.objects.filter(employee=self.emp, leave_type=leave_type).aggregate(
            t=Sum("days"))["t"] or Decimal("0")

    def test_charged_type(self):
        self.assertEqual(charged_type(self.forced), self.vl)
        self.assertEqual(charged_type(self.vl), self.vl)

    def test_recording_takes_vl_and_return_gives_it_back(self):
        vl_before = compute_available_balance(self.emp, self.vl)
        app = LeaveApplication.objects.create(employee=self.emp, leave_type=self.forced, start_date=date(2026, 3, 2),
                                              end_date=date(2026, 3, 4), number_of_days=Decimal("3"))
        self._act("fl_sup", app, "endorse")
        self._act("fl_hr", app, "record")
        self.assertEqual(app.status, LeaveApplication.PROCESSED_BY_HR)
        self.assertEqual(self._ledger(self.vl), Decimal("-3"))
        self.assertEqual(self._ledger(self.forced), Decimal("0"))
        self.assertEqual(compute_available_balance(self.emp, self.vl), vl_before - 3)
        self.assertEqual(forced_taken(self.emp, 2026), Decimal("3"))
        self._act("fl_ao", app, "return", "Wrong dates")
        self.assertEqual(app.status, LeaveApplication.RETURNED)
        self.assertEqual(self._ledger(self.vl), Decimal("0"))
        self.assertEqual(forced_taken(self.emp, 2026), Decimal("0"))

    def test_status_and_shortfall_list(self):
        today = date(2026, 12, 1)
        s = forced_status(self.emp, today)
        self.assertTrue(s["applies"])
        self.assertEqual((s["taken"], s["required"]), (Decimal("0"), Decimal("5")))
        self.assertIn(self.emp, [e for e, _ in shortfall_list(2026, today)])
        cosp = make_employee("fl_cosp", "FL-4", date_hired=date(2020, 1, 1), employment_status="COSP")
        self.assertIsNone(forced_status(cosp, today))
        new = make_employee("fl_new", "FL-5", date_hired=date(2026, 6, 1))  # under 10 VL days
        self.assertFalse(forced_status(new, today)["applies"])
        self.assertNotIn(new, [e for e, _ in shortfall_list(2026, today)])

    def test_reminder_command_lists_only_and_deducts_nothing(self):
        before = LeaveCreditTransaction.objects.count()
        out = StringIO()
        call_command("forced_leave_reminder", stdout=out)
        call_command("forced_leave_reminder", "--now", stdout=out)
        self.assertEqual(LeaveCreditTransaction.objects.count(), before)
        hr = Notification.objects.filter(message__startswith="Forced Leave:")
        self.assertLessEqual(hr.count(), 1)

    def test_report_filter_and_column(self):
        hr = make_employee("fl_hradm2", "FL-6", role=RoleAssignment.HR_ADMINISTRATOR)
        self.client.force_login(hr.user)
        r = self.client.get("/dashboard/reports/leave-balances/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Forced Leave taken")
        r = self.client.get("/dashboard/reports/leave-balances/?forced_short=1")
        self.assertContains(r, "nothing is deducted automatically")


class SpecialPrivilegeLeaveTests(TestCase):
    def test_three_days_a_year_not_carried_over(self):
        spl = LeaveType.objects.get(code="SPL")
        self.assertEqual(spl.balance_tracking, LeaveType.TRACKING_ANNUAL_CAP)
        self.assertFalse(spl.is_cumulative)
        emp = make_employee("spl_emp", "SP-1", date_hired=date(2015, 1, 1))
        self.assertEqual(compute_available_balance(emp, spl, date(2026, 5, 1)), Decimal("3"))
        LeaveApplication.objects.create(employee=emp, leave_type=spl, start_date=date(2026, 5, 4),
                                        end_date=date(2026, 5, 4), number_of_days=Decimal("1"),
                                        status=LeaveApplication.FOR_CAPITOL_APPROVAL)
        LeaveCreditTransaction.objects.create(employee=emp, leave_type=spl, transaction_type="USED", days=-1,
                                              transaction_date=date(2026, 5, 4), created_by=emp.user)
        self.assertEqual(compute_available_balance(emp, spl, date(2026, 6, 1)), Decimal("2"))
        self.assertEqual(compute_available_balance(emp, spl, date(2027, 1, 5)), Decimal("3"))  # resets, no carry


class NotChargedListTests(TestCase):
    def test_lists_old_forced_leave_without_vl_line(self):
        emp = make_employee("nc_emp", "NC-1", date_hired=date(2015, 1, 1))
        LeaveApplication.objects.create(employee=emp, leave_type=LeaveType.objects.get(code="MANDATORY"),
                                        start_date=date(2026, 4, 6), end_date=date(2026, 4, 7),
                                        number_of_days=Decimal("2"), status=LeaveApplication.RECORDED)
        before = LeaveCreditTransaction.objects.count()
        out = StringIO()
        call_command("forced_leave_not_charged", stdout=out)
        self.assertIn("NC-1", out.getvalue())
        self.assertIn("1 application(s).", out.getvalue())
        self.assertEqual(LeaveCreditTransaction.objects.count(), before)
