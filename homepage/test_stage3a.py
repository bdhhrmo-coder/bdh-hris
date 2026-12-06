"""Homepage Stage 3a (owner, 2026-12-06): month calendar, Scheduled Activities and the Duty Schedule card.
Made-up people only."""

from datetime import timedelta

from django.test import TestCase
from django.urls import reverse

from accounts.models import RoleAssignment as R
from exchange.models import DutyExchangeRequest
from official_requests.models import OfficialRequest
from orgstructure.models import Section
from schedules.models import DutySchedule, ScheduleCell, ScheduleRow, ShiftCode

from . import calendar
from .tests import TODAY, cto, emp, leave


def recorded_schedule(employee, section, codes, status=DutySchedule.RECORDED):
    """A schedule holding `employee` with codes for TODAY, TODAY+1, ... (None = blank cell)."""
    s = DutySchedule.objects.create(section=section, year=TODAY.year, month=TODAY.month, status=status,
                                    prepared_by=employee.user, cutoff_date=TODAY)
    row = ScheduleRow.objects.create(schedule=s, employee=employee)
    for i, c in enumerate(codes):
        ScheduleCell.objects.create(row=row, date=TODAY + timedelta(days=i),
                                    shift=ShiftCode.objects.get(code=c) if c else None)
    return s


class CalendarTests(TestCase):
    def setUp(self):
        self.lab = Section.objects.get(name="Laboratory Section")
        self.me = emp("c3me", self.lab)
        self.other = emp("c3other", self.lab)

    def get(self, who, **params):
        self.client.force_login(who.user)
        return self.client.get(reverse("homepage:calendar_block"), params)

    def day(self, response, d):
        return next(x for w in response.context["weeks"] for x in w if x["date"] == d)

    def test_today_is_marked_and_own_leave_and_cto_only(self):
        leave(self.me, "VL", "APPROVED")
        cto(self.me, "APPROVED", TODAY + timedelta(days=1), TODAY + timedelta(days=1))
        leave(self.me, "VL", "SUBMITTED", TODAY + timedelta(days=2), TODAY + timedelta(days=2))  # not approved
        leave(self.other, "SL", "APPROVED", TODAY + timedelta(days=3), TODAY + timedelta(days=3))
        r = self.get(self.me, month=f"{TODAY:%Y-%m}")
        self.assertContains(r, 'aria-current="date"')
        self.assertEqual(self.day(r, TODAY)["mine"], ["Leave"])
        if (TODAY + timedelta(days=3)).month == TODAY.month:
            self.assertEqual(self.day(r, TODAY + timedelta(days=1))["mine"], ["CTO"])
            self.assertEqual(self.day(r, TODAY + timedelta(days=2))["mine"], [])
            self.assertEqual(self.day(r, TODAY + timedelta(days=3))["mine"], [])   # someone else's leave
        self.assertNotContains(r, "Vacation")                                        # never a leave type

    def test_approved_trip_counts_for_its_traveller_not_for_others(self):
        OfficialRequest.objects.create(request_type=OfficialRequest.TRAVEL, employee=self.me, start_date=TODAY,
                                       end_date=TODAY, destination="Municipal Hall", purpose="Made-up",
                                       status=OfficialRequest.APPROVED)
        self.assertEqual(self.day(self.get(self.me), TODAY)["activities"], 1)
        pharm = emp("c3pharm", Section.objects.get(name="Pharmacy Section"))
        self.assertEqual(self.day(self.get(pharm), TODAY)["activities"], 0)

    def test_month_navigation_and_bad_input(self):
        r = self.get(self.me, month="2027-02")
        self.assertEqual(r.context["title"], "February 2027")
        self.assertEqual((r.context["prev"], r.context["next"]), ("2027-01", "2027-03"))
        self.assertContains(r, "Back to this month")
        for bad in ("2027-13", "x", "1800-01"):
            self.assertEqual(self.get(self.me, month=bad).context["month_first"], TODAY.replace(day=1))

    def test_user_without_employee_record_sees_an_empty_calendar(self):
        from django.contrib.auth.models import User

        self.client.force_login(User.objects.create_user("c3noemp", password="x"))
        self.assertEqual(self.client.get(reverse("homepage:calendar_block")).status_code, 200)

    def test_home_loads_calendar_and_shows_scheduled_activities(self):
        OfficialRequest.objects.create(request_type=OfficialRequest.TRAVEL, employee=self.me,
                                       start_date=TODAY + timedelta(days=3), end_date=TODAY + timedelta(days=3),
                                       destination="Made-up Town", purpose="x", status=OfficialRequest.APPROVED)
        self.client.force_login(self.me.user)
        r = self.client.get(reverse("homepage:home"))
        self.assertContains(r, reverse("homepage:calendar_block"))
        self.assertContains(r, "Travel: Made-up Town")
        self.assertNotContains(r, 'id="h-thisweek"')


class DutyScheduleCardTests(TestCase):
    def setUp(self):
        self.lab = Section.objects.get(name="Laboratory Section")
        self.me = emp("d3me", self.lab)

    def test_no_recorded_schedule(self):
        recorded_schedule(self.me, self.lab, ["7A-7P"] * 7, status=DutySchedule.APPROVED)   # not yet recorded
        self.assertEqual(calendar.my_duty_week(self.me), [])
        self.client.force_login(self.me.user)
        self.assertContains(self.client.get(reverse("homepage:home")), "No duty schedule for this week.")

    def test_shifts_off_days_and_marks(self):
        recorded_schedule(self.me, self.lab, ["7A-7P", "OFF", None, "7A-7P", "7A-7P", "7A-7P", "7A-7P"])
        leave(self.me, "VL", "APPROVED", TODAY + timedelta(days=3), TODAY + timedelta(days=3))
        partner = emp("d3partner", self.lab)
        DutyExchangeRequest.objects.create(employee_a=self.me, date_a=TODAY + timedelta(days=4), employee_b=partner,
                                           date_b=TODAY + timedelta(days=5), status=DutyExchangeRequest.APPROVED)
        rows = calendar.my_duty_week(self.me)
        self.assertEqual(len(rows), 7)
        self.assertEqual([r["kind"] for r in rows[:3]], ["duty", "off", "none"])
        self.assertTrue(rows[0]["is_today"])
        self.assertEqual(rows[3]["marks"], ["Leave"])
        self.assertEqual(rows[4]["marks"], ["Exchange"])
        self.assertEqual(rows[5]["marks"], ["Exchange"])
        self.client.force_login(self.me.user)
        page = self.client.get(reverse("homepage:home"))
        self.assertContains(page, "On approved leave")
        self.assertContains(page, "Exchange of duty")
        self.assertContains(page, "Off duty")

    def test_only_own_schedule(self):
        other = emp("d3other", self.lab)
        recorded_schedule(other, self.lab, ["7A-7P"] * 7)
        self.assertEqual(calendar.my_duty_week(self.me), [])

    def test_approvers_see_their_duty_card_too(self):
        sup = emp("d3sup", self.lab, R.SUPERVISOR)
        self.client.force_login(sup.user)
        html = self.client.get(reverse("homepage:home")).content.decode()
        self.assertIn('id="h-duty"', html)
        self.assertLess(html.index('id="h-duty"'), html.index('id="h-role"'))
