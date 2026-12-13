"""Per Diem and Liquidation (CLAUDE.md §27). Made-up people and figures only."""

from datetime import date, datetime
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import RoleAssignment as R
from auditlog.aggregation import audit_rows
from leave.tests import make_employee
from notifications.models import Notification
from official_requests.models import OfficialRequest as OR
from orgstructure.models import Section

from . import reminders, rules
from .models import PerDiemRecord


class Base(TestCase):
    def setUp(self):
        self.lab = Section.objects.get(name="Laboratory Section")
        self.hr = make_employee("pdhr", "PD-1", role=R.HR_PROCESSOR)
        self.hr2 = make_employee("pdhr2", "PD-2", role=R.HR_ADMINISTRATOR)
        self.ao = make_employee("pdao", "PD-3", role=R.ADMINISTRATIVE_OFFICER)
        self.coh = make_employee("pdcoh", "PD-4", role=R.CHIEF_OF_HOSPITAL)
        self.staff = make_employee("pdstaff", "PD-5")
        self.staff.sections.add(self.lab)
        self.head = make_employee("pdhead", "PD-6")
        self.head.sections.add(self.lab)
        R.objects.create(employee=self.head, role=R.SUPERVISOR, section=self.lab)
        self.trip = self.make_trip(self.staff)

    def make_trip(self, emp, expenses=OR.PER_DIEM, status=OR.FORWARDED_TO_CAPITOL):
        return OR.objects.create(request_type=OR.OFFICIAL_BUSINESS, employee=emp, start_date=date(2027, 2, 3),
                                 end_date=date(2027, 2, 5), destination="Puerto Princesa", purpose="Seminar",
                                 expenses_authorized=expenses, status=status)

    def release(self, actor=None, trip=None):
        return rules.record_release(actor or self.hr, trip or self.trip, "1500.00", date(2027, 2, 1), "DV 2027-02-011",
                                    "Meals and lodging, 3 days", (actor or self.hr).user)


class RuleTests(Base):
    def test_only_per_diem_travel_orders_past_the_coh(self):
        ids = set(rules.per_diem_trips().values_list("pk", flat=True))
        self.assertIn(self.trip.pk, ids)
        self.assertNotIn(self.make_trip(self.staff, expenses=OR.EXPENSES_OFFICIAL_TIME).pk,
                         set(rules.per_diem_trips().values_list("pk", flat=True)))
        self.assertNotIn(self.make_trip(self.staff, status=OR.SUBMITTED).pk,
                         set(rules.per_diem_trips().values_list("pk", flat=True)))

    def test_release_and_liquidation(self):
        rec = self.release()
        self.assertEqual(rec.due_on, date(2027, 2, 12))  # trip ends Fri Feb 5: 5 working days after
        self.assertEqual(rules.status(rec, date(2027, 2, 6)), rules.RELEASED)
        self.assertEqual(rules.status(rec, date(2027, 2, 9)), rules.DUE_SOON)
        self.assertEqual(rules.status(rec, date(2027, 2, 13)), rules.OVERDUE)
        rules.record_liquidation(self.hr, rec, date(2027, 3, 1), "LR-0045", self.hr.user)
        self.assertEqual(rules.status(rec, date(2027, 3, 8)), rules.LIQUIDATED)
        with self.assertRaises(ValidationError):  # one liquidation per trip
            rules.record_liquidation(self.hr, rec, date(2027, 3, 2), "LR-0046", self.hr.user)

    def test_due_date_skips_weekends_and_holidays(self):
        from employees.models import Holiday

        Holiday.objects.create(date=date(2027, 2, 10), name="Made-up holiday", created_by=self.hr2.user)
        self.assertEqual(rules.due_date(self.trip), date(2027, 2, 15))

    def test_one_release_per_trip_refund_is_a_remark(self):
        rec = self.release()
        with self.assertRaises(ValidationError):
            self.release()
        rules.add_remark(self.hr, rec, "Refund of 300.00, OR no. 12345", self.hr.user)
        self.assertEqual(rec.actions.filter(action="remark").count(), 1)
        rec.refresh_from_db()
        self.assertEqual(rec.amount, Decimal("1500.00"))  # no running balance

    def test_who_enters(self):
        with self.assertRaises(ValidationError):  # not HR
            self.release(actor=self.ao)
        own = self.make_trip(self.hr)
        with self.assertRaises(ValidationError):  # never own
            self.release(trip=own)
        self.release(actor=self.hr2, trip=own)

    def test_vehicle_assigner_cannot_enter_money(self):
        from vehicles.models import VehicleRequest

        tz = timezone.get_current_timezone()
        vr = VehicleRequest.objects.create(employee=self.staff, filed_by=self.staff.user, section=self.lab,
                                           official_request=self.trip,
                                           purpose="Seminar", destination="PPC",
                                           depart_at=datetime(2027, 2, 3, 6, tzinfo=tz),
                                           return_by=datetime(2027, 2, 5, 18, tzinfo=tz))
        vr.actions.create(action="assign", resulting_status=VehicleRequest.ASSIGNED, acted_by=self.hr.user)
        with self.assertRaises(ValidationError):
            self.release()
        self.release(actor=self.hr2)

    def test_checks(self):
        with self.assertRaises(ValidationError):
            rules.record_release(self.hr, self.trip, "-5", date(2027, 2, 1), "x", "", self.hr.user)
        with self.assertRaises(ValidationError):
            rules.record_release(self.hr, self.trip, "100", date(2027, 2, 1), "", "", self.hr.user)


class ReminderTests(Base):
    def test_reminder_then_overdue_once_each(self):
        self.release()
        self.assertEqual(reminders.run(date(2027, 2, 6)), 0)
        self.assertEqual(reminders.run(date(2027, 2, 7)), 1)  # 5 days before Feb 12
        self.assertEqual(reminders.run(date(2027, 2, 8)), 0)
        self.assertEqual(reminders.run(date(2027, 2, 13)), 1)
        self.assertEqual(reminders.run(date(2027, 2, 14)), 0)
        self.assertEqual(Notification.objects.filter(recipient=self.staff).count(), 2)
        self.assertEqual(Notification.objects.filter(recipient=self.head).count(), 1)
        call_command("per_diem_reminders", stdout=open("/dev/null", "w"))

    def test_liquidated_gets_nothing(self):
        rec = self.release()
        rules.record_liquidation(self.hr, rec, date(2027, 2, 20), "LR-1", self.hr.user)
        self.assertEqual(reminders.run(date(2027, 3, 8)), 0)


class PageTests(Base):
    def test_tracker_access_and_amount_privacy(self):
        self.release()
        for who, code in ((self.hr, 200), (self.ao, 200), (self.coh, 200), (self.head, 403), (self.staff, 403)):
            self.client.force_login(who.user)
            self.assertEqual(self.client.get(reverse("perdiem:tracker") + "?month=2027-02").status_code, code)
        self.client.force_login(self.staff.user)
        self.assertContains(self.client.get(reverse("perdiem:mine")), "1500")
        self.client.force_login(self.head.user)
        self.assertNotContains(self.client.get(reverse("perdiem:mine")), "1500")

    def test_record_through_page_and_export(self):
        self.client.force_login(self.hr.user)
        url = reverse("perdiem:tracker")
        self.client.post(url, {"action": "release", "trip": self.trip.pk, "amount": "1,200.50",
                               "released_on": "2027-02-01", "release_ref": "DV-1",
                               "description": "Lodging"})
        rec = PerDiemRecord.objects.get()
        self.assertEqual(rec.amount, Decimal("1200.50"))
        page = self.client.get(url + f"?month=2027-02&trip={self.trip.pk}")
        self.assertContains(page, "Record liquidation")
        xlsx = self.client.get(url + "?month=2027-02&format=xlsx")
        self.assertEqual(xlsx.status_code, 200)
        self.assertIn("spreadsheet", xlsx["Content-Type"])
        self.assertTrue(any(r["module"] == "Per Diem" for r in audit_rows()))

    def test_overdue_list_and_menu(self):
        rec = self.release()
        PerDiemRecord.objects.filter(pk=rec.pk).update(released_on=date(2026, 11, 1), due_on=date(2026, 12, 1))
        self.client.force_login(self.ao.user)
        self.assertContains(self.client.get(reverse("perdiem:tracker")), "Overdue liquidations")
        self.client.force_login(self.staff.user)
        self.assertContains(self.client.get(reverse("homepage:home")), reverse("perdiem:mine"))
