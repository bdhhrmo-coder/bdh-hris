"""Phase 3: Activity Scheduler (plan of 2026-11-29, §14 Phase 3). Made-up data only."""

from datetime import date, time, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import RoleAssignment
from auditlog.aggregation import audit_rows
from cto.models import CTOUsageApplication
from employees.models import Employee
from leave.models import LeaveApplication, LeaveType
from notifications.models import Notification
from official_requests.models import OfficialRequest
from orgstructure.models import Section, Unit
from schedules.models import DutySchedule, ScheduleCell, ScheduleRow, ShiftCode

from . import rules, services, warnings
from .models import Activity, Venue

TODAY = timezone.localdate()
DAY = TODAY + timedelta(days=10)


def emp(username, section=None, unit=None, role=None, role_section=None, role_unit=None):
    user = User.objects.create_user(username, password="x")
    e = Employee.objects.create(user=user, employee_id=username.upper(), surname=username.title(), first_name="T")
    if section:
        e.sections.add(section)
    if unit:
        e.units.add(unit)
    if role:
        RoleAssignment.objects.create(employee=e, role=role, section=role_section, unit=role_unit)
    return e


def notes_for(e):
    return list(Notification.objects.filter(recipient=e).values_list("message", flat=True))


class Base(TestCase):
    def setUp(self):
        self.lab = Section.objects.get(name="Laboratory Section")
        self.pharm = Section.objects.get(name="Pharmacy Section")
        self.nursing = Section.objects.get(name="Nursing Service Section")
        self.er = Unit.objects.get(section=self.nursing, name="ER")
        self.opd = Unit.objects.get(section=self.nursing, name="OPD")
        self.hr = emp("acthr", role=RoleAssignment.HR_PROCESSOR)
        self.ao = emp("actao", role=RoleAssignment.ADMINISTRATIVE_OFFICER)
        self.coh = emp("actcoh", role=RoleAssignment.CHIEF_OF_HOSPITAL)
        self.labber = emp("actlab", self.lab)
        self.labber2 = emp("actlab2", self.lab)
        self.pharmer = emp("actpharm", self.pharm)
        self.ernurse = emp("acter", self.nursing, self.er)
        self.opdnurse = emp("actopd", self.nursing, self.opd)
        self.labhead = emp("actlabhead", self.lab, role=RoleAssignment.SUPERVISOR, role_section=self.lab)
        self.erhead = emp("acterhead", self.nursing, role=RoleAssignment.SUPERVISOR, role_unit=self.er)
        self.hall = Venue.objects.create(name="Conference Hall")

    def form(self, **extra):
        data = {"activity_type": "MEETING", "title": "Section meeting", "details": "",
                "start_date": DAY.isoformat(), "start_time": "09:00", "end_date": "", "end_time": "11:00",
                "venue": str(self.hall.pk), "other_venue": "", "repeat_rule": "", "repeat_until": ""}
        data.update(extra)
        return data

    def post_new(self, who=None, **extra):
        self.client.force_login((who or self.hr).user)
        return self.client.post(reverse("activities:create"), self.form(**extra))

    def make(self, title="Meeting", start=DAY, st=time(9), et=time(11), venue=None, sections=(), units=(), people=(),
             optional_people=(), hospital_wide=False, end=None):
        data = {"activity_type": Activity.MEETING, "title": title, "details": "", "start_date": start,
                "start_time": st, "end_date": end or start, "end_time": et, "venue": venue, "other_venue": "",
                "hospital_wide": hospital_wide}
        lines = ([{"section": s.pk, "unit": None, "employee": None, "required": True} for s in sections]
                 + [{"section": None, "unit": u.pk, "employee": None, "required": True} for u in units]
                 + [{"section": None, "unit": None, "employee": p.pk, "required": True} for p in people]
                 + [{"section": None, "unit": None, "employee": p.pk, "required": False} for p in optional_people])
        return services.create(data, lines, self.hr.user)[0]


class EncodeTests(Base):
    def test_hr_encodes_and_invitees_are_notified(self):
        r = self.post_new(req_sections=[self.lab.pk])
        a = Activity.objects.get()
        self.assertRedirects(r, reverse("activities:detail", args=[a.pk]))
        self.assertEqual(a.end_date, a.start_date)  # blank end date = same day
        self.assertTrue(any("New activity: Section meeting" in m for m in notes_for(self.labber)))
        self.assertTrue(notes_for(self.labber2))
        self.assertFalse(notes_for(self.pharmer))
        self.assertEqual(a.actions.get().action, "create")

    def test_only_hr_encodes(self):
        for who in (self.labber, self.labhead, self.ao):
            self.assertEqual(self.post_new(who, req_sections=[self.lab.pk]).status_code, 403)
        self.client.force_login(self.labber.user)
        self.assertEqual(self.client.get(reverse("activities:manage")).status_code, 403)
        self.assertEqual(self.client.get(reverse("activities:venues")).status_code, 403)

    def test_needs_an_invite_or_hospital_wide(self):
        r = self.post_new()
        self.assertContains(r, "Invite at least one section, unit or person")
        self.assertFalse(Activity.objects.exists())
        self.post_new(hospital_wide="on")
        self.assertTrue(Activity.objects.filter(hospital_wide=True).exists())

    def test_hospital_wide_notifies_everyone(self):
        self.post_new(hospital_wide="on")
        for e in (self.labber, self.pharmer, self.ernurse, self.coh):
            self.assertTrue(notes_for(e), e)

    def test_required_wins_over_optional(self):
        self.post_new(req_people=[self.pharmer.pk], opt_people=[self.pharmer.pk], opt_sections=[self.lab.pk])
        a = Activity.objects.get()
        m = rules.invitee_map(a)
        self.assertTrue(m[self.pharmer])
        self.assertFalse(m[self.labber])
        self.assertEqual(a.invites.filter(employee=self.pharmer).count(), 1)

    def test_venue_or_other_not_both_and_times(self):
        r = self.post_new(req_sections=[self.lab.pk], other_venue="Gym")
        self.assertContains(r, "not both")
        r = self.post_new(req_sections=[self.lab.pk], end_time="08:00")
        self.assertContains(r, "end time must be after")
        r = self.post_new(req_sections=[self.lab.pk], venue="", other_venue="Municipal gym")
        self.assertEqual(Activity.objects.get().venue_label, "Municipal gym")


class RepeatTests(Base):
    def test_weekly_repeat_makes_one_per_week(self):
        until = DAY + timedelta(days=21)
        self.post_new(req_sections=[self.lab.pk], repeat_rule="WEEKLY", repeat_until=until.isoformat())
        dates = list(Activity.objects.order_by("start_date").values_list("start_date", flat=True))
        self.assertEqual(dates, [DAY + timedelta(days=7 * i) for i in range(4)])
        self.assertEqual(len({a.series for a in Activity.objects.all()}), 1)
        self.assertEqual(len([m for m in notes_for(self.labber) if "New activity" in m]), 1)  # one notice

    def test_monthly_skips_a_month_without_the_date(self):
        got = rules.repeat_dates(date(2027, 1, 31), Activity.REPEAT_MONTHLY, date(2027, 5, 31))
        self.assertEqual(got, [date(2027, 1, 31), date(2027, 3, 31), date(2027, 5, 31)])

    def test_repeat_needs_an_end_within_a_year(self):
        r = self.post_new(req_sections=[self.lab.pk], repeat_rule="WEEKLY")
        self.assertContains(r, "last date of the repeat")
        r = self.post_new(req_sections=[self.lab.pk], repeat_rule="WEEKLY",
                          repeat_until=(DAY + timedelta(days=400)).isoformat())
        self.assertContains(r, "up to one year")

    def test_change_one_date_only_and_cancel_the_rest(self):
        self.post_new(req_sections=[self.lab.pk], repeat_rule="WEEKLY",
                      repeat_until=(DAY + timedelta(days=21)).isoformat())
        first, second, third, fourth = Activity.objects.order_by("start_date")
        self.client.post(reverse("activities:edit", args=[second.pk]),
                         self.form(title="Moved", start_date=(second.start_date + timedelta(days=1)).isoformat(),
                                   req_sections=[self.lab.pk]))
        second.refresh_from_db(); third.refresh_from_db()
        self.assertEqual(second.title, "Moved")
        self.assertEqual(third.title, "Section meeting")
        self.client.post(reverse("activities:cancel", args=[third.pk]), {"reason": "Holiday week", "rest_of_series": "on"})
        self.assertEqual(Activity.objects.filter(status=Activity.CANCELLED).count(), 2)  # third and fourth
        first.refresh_from_db()
        self.assertFalse(first.is_cancelled)


class MoveCancelTests(Base):
    def test_move_notifies_and_removed_invitee_is_told(self):
        a = self.make(sections=[self.lab], people=[self.pharmer])
        Notification.objects.all().delete()
        self.client.force_login(self.hr.user)
        r = self.client.post(reverse("activities:edit", args=[a.pk]),
                             self.form(start_time="13:00", end_time="15:00", req_sections=[self.lab.pk]))
        self.assertEqual(r.status_code, 302, r.content.decode()[-3000:])
        self.assertTrue(any("Activity moved" in m for m in notes_for(self.labber)))
        self.assertTrue(any("no longer invited" in m for m in notes_for(self.pharmer)))
        self.assertEqual(a.actions.last().action, "move")

    def test_cancel_needs_a_reason(self):
        a = self.make(sections=[self.lab])
        self.client.force_login(self.hr.user)
        r = self.client.post(reverse("activities:cancel", args=[a.pk]), {"reason": "  "}, follow=True)
        self.assertContains(r, "Type the reason")
        a.refresh_from_db()
        self.assertFalse(a.is_cancelled)
        self.client.post(reverse("activities:cancel", args=[a.pk]), {"reason": "Speaker unavailable"})
        a.refresh_from_db()
        self.assertTrue(a.is_cancelled)
        self.assertTrue(any("cancelled" in m and "Speaker unavailable" in m for m in notes_for(self.labber)))
        self.assertEqual(self.client.get(reverse("activities:edit", args=[a.pk])).status_code, 302)

    def test_audit_log_rows(self):
        a = self.make(sections=[self.lab])
        services.cancel(a, "Typhoon signal", self.hr.user)
        rows = [r for r in audit_rows(module="Activities")]
        self.assertEqual({r["action"] for r in rows}, {"create", "cancel"})
        self.assertTrue(all(r["employee_ids"] == set() for r in rows))


class VisibilityTests(Base):
    def get(self, who, a):
        self.client.force_login(who.user)
        return self.client.get(reverse("activities:detail", args=[a.pk]))

    def test_e4_visibility(self):
        a = self.make(units=[self.er])
        for who in (self.hr, self.ao, self.coh, self.ernurse, self.erhead):
            self.assertEqual(self.get(who, a).status_code, 200, who)
        for who in (self.opdnurse, self.labber, self.labhead):
            self.assertEqual(self.get(who, a).status_code, 404, who)

    def test_section_head_sees_own_office(self):
        a = self.make(people=[self.labber])
        self.assertEqual(self.get(self.labhead, a).status_code, 200)
        self.assertEqual(self.get(self.labber2, a).status_code, 404)

    def test_hospital_wide_visible_to_all(self):
        a = self.make(hospital_wide=True)
        self.assertEqual(self.get(self.pharmer, a).status_code, 200)

    def test_calendar_lists_only_visible(self):
        self.make(title="ER huddle", units=[self.er])
        self.make(title="Lab huddle", sections=[self.lab])
        self.client.force_login(self.labber.user)
        page = self.client.get(reverse("activities:calendar"), {"date": DAY.isoformat()})
        self.assertContains(page, "Lab huddle")
        self.assertNotContains(page, "ER huddle")
        week = self.client.get(reverse("activities:calendar"), {"view": "week", "date": DAY.isoformat()})
        self.assertContains(week, "Lab huddle")


class WarningTests(Base):
    def test_categories_and_pending_leave_gives_none(self):
        vl = LeaveType.objects.get(code="VL")
        LeaveApplication.objects.create(employee=self.labber, leave_type=vl, start_date=DAY, end_date=DAY,
                                        number_of_days=Decimal("1"), status=LeaveApplication.FOR_CAPITOL_APPROVAL,
                                        route=LeaveApplication.ROUTE_REGULAR)
        LeaveApplication.objects.create(employee=self.labber2, leave_type=vl, start_date=DAY, end_date=DAY,
                                        number_of_days=Decimal("1"), status=LeaveApplication.SUBMITTED,
                                        route=LeaveApplication.ROUTE_REGULAR)
        CTOUsageApplication.objects.create(employee=self.pharmer, start_date=DAY, end_date=DAY,
                                           number_of_days=Decimal("1"), status=CTOUsageApplication.APPROVED)
        a = self.make(sections=[self.lab], people=[self.pharmer])
        w = warnings.person_warnings(a, rules.invitee_ids(a))
        self.assertEqual(w[self.labber.pk], [warnings.LEAVE])
        self.assertNotIn(self.labber2.pk, w)  # pending leave: no warning
        self.assertEqual(w[self.pharmer.pk], [warnings.LEAVE])

    def test_duty_warning_follows_shift_hours(self):
        night = ShiftCode.objects.get(code="7P-7A")
        s = DutySchedule.objects.create(section=self.lab, year=DAY.year, month=DAY.month,
                                        status=DutySchedule.APPROVED, prepared_by=self.labhead.user,
                                        preparer_role="SUPERVISOR", cutoff_date=DAY.replace(day=1) - timedelta(days=5))
        row = ScheduleRow.objects.create(schedule=s, employee=self.labber)
        ScheduleCell.objects.create(row=row, date=DAY, shift=night)
        morning = self.make(sections=[self.lab])  # 9-11 AM: before the 7 PM shift
        evening = self.make(title="Evening", sections=[self.lab], st=time(20), et=time(21))
        self.assertNotIn(self.labber.pk, warnings.person_warnings(morning, rules.invitee_ids(morning)))
        self.assertEqual(warnings.person_warnings(evening, rules.invitee_ids(evening))[self.labber.pk],
                         [warnings.DUTY])
        s.status = DutySchedule.DRAFT
        s.save()
        self.assertNotIn(self.labber.pk, warnings.person_warnings(evening, rules.invitee_ids(evening)))

    def test_other_activity_and_venue_clash(self):
        a = self.make(sections=[self.lab], venue=self.hall)
        b = self.make(title="Training", people=[self.labber], venue=self.hall, st=time(10), et=time(12))
        self.assertEqual(warnings.person_warnings(b, {self.labber.pk})[self.labber.pk], [warnings.OTHER])
        self.assertEqual(warnings.venue_clashes(b), [a])
        services.cancel(a, "Moved online", self.hr.user)
        self.assertEqual(warnings.venue_clashes(b), [])
        self.assertEqual(warnings.person_warnings(b, {self.labber.pk}), {})

    def test_typed_venue_is_not_checked(self):
        data = {"activity_type": "MEETING", "title": "x", "details": "", "start_date": DAY, "start_time": time(9),
                "end_date": DAY, "end_time": time(10), "venue": None, "other_venue": "Gym", "hospital_wide": True}
        a = services.create(data, [], self.hr.user)[0]
        b = services.create(dict(data, title="y"), [], self.hr.user)[0]
        self.assertEqual(warnings.venue_clashes(a), [])
        self.assertTrue(b)

    def test_invitee_sees_only_own_warning_and_category_only(self):
        vl = LeaveType.objects.get(code="VL")
        LeaveApplication.objects.create(employee=self.labber2, leave_type=vl, start_date=DAY, end_date=DAY,
                                        number_of_days=Decimal("1"), status=LeaveApplication.FOR_CAPITOL_APPROVAL,
                                        route=LeaveApplication.ROUTE_REGULAR)
        a = self.make(sections=[self.lab])
        self.client.force_login(self.labber.user)
        page = self.client.get(reverse("activities:detail", args=[a.pk]))
        self.assertNotContains(page, "Actlab2")
        self.assertNotContains(page, "On approved leave")
        self.client.force_login(self.hr.user)
        page = self.client.get(reverse("activities:detail", args=[a.pk]))
        self.assertContains(page, "On approved leave or CTO")
        self.assertNotContains(page, "Vacation")  # category only, never the leave type
        self.client.force_login(self.labhead.user)
        self.assertContains(self.client.get(reverse("activities:detail", args=[a.pk])), "On approved leave or CTO")


class TravelFeedTests(Base):
    def test_approved_trips_show_read_only(self):
        OfficialRequest.objects.create(request_type=OfficialRequest.OFFICIAL_BUSINESS, employee=self.labber,
                                       start_date=DAY, end_date=DAY, destination="Puerto Princesa",
                                       purpose="Seminar", status=OfficialRequest.APPROVED)
        OfficialRequest.objects.create(request_type=OfficialRequest.TRAVEL, employee=self.pharmer, start_date=DAY,
                                       end_date=DAY, destination="Municipal Hall", purpose="Papers",
                                       status=OfficialRequest.SUBMITTED)
        cal = {"date": DAY.isoformat()}
        self.client.force_login(self.labber.user)
        self.assertContains(self.client.get(reverse("activities:calendar"), cal), "Travel: Puerto Princesa")
        self.client.force_login(self.hr.user)
        page = self.client.get(reverse("activities:calendar"), cal)
        self.assertContains(page, "Travel: Puerto Princesa")
        self.assertNotContains(page, "Municipal Hall")  # not approved
        self.client.force_login(self.labhead.user)
        self.assertContains(self.client.get(reverse("activities:calendar"), cal), "Puerto Princesa")
        self.client.force_login(self.pharmer.user)
        self.assertNotContains(self.client.get(reverse("activities:calendar"), cal), "Puerto Princesa")


class HomeAndSheetTests(Base):
    def test_this_week_box(self):
        self.make(title="Huddle now", start=TODAY, sections=[self.lab])
        self.client.force_login(self.labber.user)
        self.assertContains(self.client.get(reverse("homepage:home")), "Huddle now")
        self.client.force_login(self.pharmer.user)
        page = self.client.get(reverse("homepage:home"))
        self.assertContains(page, "Scheduled Activities")  # homepage Stage 3a: the "This week" box, renamed
        self.assertNotContains(page, "Huddle now")

    def test_week_sheet_hr_ao_coh_only(self):
        self.make(title="Sheet item", start=TODAY, sections=[self.lab])
        self.client.force_login(self.hr.user)
        self.assertContains(self.client.get(reverse("activities:week_sheet")), "Sheet item")
        self.client.force_login(self.labber.user)
        self.assertEqual(self.client.get(reverse("activities:week_sheet")).status_code, 403)

    def test_venues_add_and_switch_off_logged(self):
        self.client.force_login(self.hr.user)
        self.client.post(reverse("activities:venues"), {"name": "Lobby", "sort_order": 1, "is_active": "on"})
        v = Venue.objects.get(name="Lobby")
        self.client.post(reverse("activities:venue_edit", args=[v.pk]), {"name": "Lobby", "sort_order": 1})
        v.refresh_from_db()
        self.assertFalse(v.is_active)
        self.assertEqual([c.action for c in v.changes.all()], ["add", "edit"])
        r = self.client.get(reverse("activities:create"))
        self.assertNotContains(r, ">Lobby<")  # switched off: not offered for new activities


class PeopleCheckboxTests(TestCase):
    """Round 1 issue 5 (2026-12-02): the People choices are a searchable checkbox list posting the same field."""

    def test_form_shows_checkbox_lists(self):
        from accounts.models import RoleAssignment as R
        from django.contrib.auth.models import User
        from employees.models import Employee

        u = User.objects.create_user("actcbhr", password="x")
        hr = Employee.objects.create(user=u, employee_id="ACTCB1", surname="Cbhr", first_name="T", employment_status="REGULAR")
        R.objects.create(employee=hr, role=R.HR_ADMINISTRATOR)
        self.client.force_login(u)
        html = self.client.get(reverse("activities:create")).content.decode()
        self.assertEqual(html.count("data-checkgroup "), 0)
        self.assertEqual(html.count('data-checkgroup>'), 2)
        self.assertIn('type="checkbox" name="req_people"', html)
        self.assertIn('type="checkbox" name="opt_people"', html)
        self.assertNotIn('<select name="req_people"', html)
