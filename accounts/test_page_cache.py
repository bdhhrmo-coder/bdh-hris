"""Roles and sections read once per page (go-live performance, CLAUDE.md §40): the answers must be exactly the
same with it on or off, nothing may be kept between pages, and pages must not slow down as requests pile up."""

from datetime import date, timedelta
from io import StringIO

from django.core.management import call_command
from django.db import connection
from django.test import RequestFactory, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from accounts import page_cache as pc
from accounts.models import RoleAssignment as R
from dashboard.models import SnapshotMonth
from leave.models import LeaveApplication, LeaveType
from leave.permissions import (ao_step_actors, coh_step_actors, endorsers_for, hr_step_actors,
                               second_endorsers_for, visible_applications_for)
from leave.tests import make_employee
from orgstructure.models import Section, Unit


class PageCacheTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.nursing = Section.objects.get(name="Nursing Service Section")
        cls.er = Unit.objects.get(section=cls.nursing, name="ER")
        cls.opd = Unit.objects.get(section=cls.nursing, name="OPD")
        vl = LeaveType.objects.get(code="VL")

        def staff(n, home=None, role=None, **scope):
            e = make_employee(f"pc_{n}", f"PC-{n}", date(2018, 1, 1))
            e.sections.add(cls.nursing)
            if home:
                e.units.add(home)
            if role:
                R.objects.create(employee=e, role=role, **scope)
            return e

        cls.nurse, cls.nurse2 = staff("nurse", cls.er), staff("nurse2", cls.opd)
        cls.uh = staff("uh", cls.er, R.SUPERVISOR, unit=cls.er)
        cls.uh_opd = staff("uh_opd", cls.opd, R.SUPERVISOR, unit=cls.opd)
        cls.cn = staff("cn", None, R.SUPERVISOR, section=cls.nursing)
        cls.hr = staff("hr", None, R.HR_PROCESSOR)
        cls.ao = staff("ao", None, R.ADMINISTRATIVE_OFFICER)
        cls.coh = staff("coh", None, R.CHIEF_OF_HOSPITAL)
        cls.everyone = [cls.nurse, cls.nurse2, cls.uh, cls.uh_opd, cls.cn, cls.hr, cls.ao, cls.coh]
        cls.vl = vl
        cls.file(cls.everyone)

    @classmethod
    def file(cls, people):
        day = timezone.localdate() + timedelta(days=30)
        for e in people:
            LeaveApplication.objects.create(employee=e, leave_type=cls.vl, start_date=day, end_date=day,
                                            number_of_days=1, status=LeaveApplication.SUBMITTED, route="REGULAR")

    def answers(self):
        """Who acts and who sees what, for everyone."""
        out = {}
        for e in type(self.nurse).objects.filter(pk__in=[p.pk for p in self.everyone]).order_by("pk"):
            for name, fn in (("first", endorsers_for), ("second", second_endorsers_for), ("hr", hr_step_actors),
                             ("ao", ao_step_actors), ("coh", coh_step_actors)):
                out[e.employee_id, name] = sorted((p.pk, getattr(p, "oic_notice_prefix", "")) for p in fn([e]))
            out[e.employee_id, "queue"] = sorted(a.pk for a in visible_applications_for(e))
            out[e.employee_id, "roles"] = [(r, v, e.has_role(r, viewing=v)) for r, _ in R.ROLE_CHOICES
                                           for v in (False, True)]
        return out

    def assertSameOnAndOff(self):
        off = self.answers()
        with pc.page_cache():
            self.assertEqual(self.answers(), off)
            self.assertEqual(self.answers(), off)  # and again from what was kept
        return off

    def oic(self, by, to, role, start, end, **scope):
        return R.objects.create(employee=to, role=role, is_oic=True, delegated_by=by, start_date=start,
                                end_date=end, **scope)

    def test_same_answers(self):
        off = self.assertSameOnAndOff()
        self.assertEqual(off["PC-nurse", "first"], [(self.uh.pk, "")])

    def test_same_answers_with_an_oic_running_upcoming_or_ended(self):
        today, day = timezone.localdate(), timedelta(days=1)
        before = self.answers()
        self.oic(self.uh, self.uh_opd, R.SUPERVISOR, today + day, today + 5 * day, unit=self.er)
        self.oic(self.ao, self.cn, R.ADMINISTRATIVE_OFFICER, today - 5 * day, today - day)
        self.assertEqual(self.assertSameOnAndOff(), before)  # not yet, and no longer
        self.oic(self.uh, self.uh_opd, R.SUPERVISOR, today - day, today, unit=self.er)
        self.oic(self.coh, self.ao, R.CHIEF_OF_HOSPITAL, today, today + day)
        off = self.assertSameOnAndOff()
        self.assertEqual(off["PC-nurse", "first"], [(self.uh_opd.pk, "")])

    def test_a_role_or_section_change_counts_at_once(self):
        with pc.page_cache():
            self.assertEqual([e.pk for e in endorsers_for([self.nurse])], [self.uh.pk])
            R.objects.filter(employee=self.uh).first().delete()
            self.assertEqual([e.pk for e in endorsers_for([self.nurse])], [self.cn.pk])
            self.nurse.units.set([self.opd])
            self.assertEqual([e.pk for e in endorsers_for([self.nurse])], [self.uh_opd.pk])

    def test_on_only_while_showing_a_page(self):
        seen = {}
        view = pc.PageCacheMiddleware(lambda request: seen.__setitem__(request.method, pc.is_on()))
        view(RequestFactory().get("/"))
        view(RequestFactory().post("/"))
        self.assertEqual(seen, {"GET": True, "POST": False})
        self.assertFalse(pc.is_on())

    def test_nothing_kept_between_pages_or_after_an_error(self):
        with pc.page_cache():
            pc.once("x", lambda: 1)
        with pc.page_cache():
            self.assertEqual(pc.once("x", lambda: 2), 2)
        with self.assertRaises(ValueError), pc.page_cache():
            raise ValueError
        self.assertFalse(pc.is_on())

    def test_home_does_not_slow_down_as_requests_pile_up(self):
        def queries():
            with CaptureQueriesContext(connection) as q:
                self.assertEqual(self.client.get(reverse("homepage:home")).status_code, 200)
            return len(q)

        self.client.force_login(self.cn.user)
        queries()
        few = queries()
        self.file(self.everyone * 5)  # 8 pending requests -> 48
        many = queries()
        self.assertLess(many, 250)
        self.assertLess(many - few, 60)  # it was several hundred more before


class DailySnapshotJobTests(TestCase):
    def run_job(self):
        out = StringIO()
        call_command("dashboard_snapshot", "--if-missing", stdout=out)
        return out.getvalue()

    @override_settings(DASHBOARD_V2=True)
    def test_saves_the_finished_month_once(self):
        self.assertIn("Saved", self.run_job())
        self.assertIn("already saved", self.run_job())
        self.assertEqual(SnapshotMonth.objects.count(), 1)

    @override_settings(DASHBOARD_V2=False)
    def test_does_nothing_while_the_new_dashboard_is_off(self):
        self.assertIn("off", self.run_job())
        self.assertFalse(SnapshotMonth.objects.exists())
