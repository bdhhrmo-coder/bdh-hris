"""Executive Dashboard v2 tests (made-up data only)."""

from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import RoleAssignment
from employees.models import Employee, Holiday
from leave.models import LeaveApplication, LeaveApplicationAction, LeaveType
from official_requests.models import OfficialRequest, OfficialRequestBatch
from orgstructure.models import Section

from . import access_log, attention, processing, snapshots, store
from .measures import REGISTRY, Ctx
from .measures.base import ACT, NO_DATA, NO_TARGET, ON, WATCH, Measure, pct, status_for
from .models import AccessLog, ActionItem, ActionNote, MinimumStaffing, SectionGroup, Snapshot, SnapshotMonth

TZ = timezone.get_current_timezone()


def at(d, hour=9):
    return timezone.make_aware(datetime.combine(d, time(hour, 0)), TZ)


def make_employee(username, eid, role=None, sections=(), status="REGULAR", **kw):
    user = User.objects.create_user(username=username, password="pw-test-123")
    e = Employee.objects.create(user=user, employee_id=eid, surname=username.title(), first_name="Test",
                                date_hired=kw.pop("date_hired", date(2024, 1, 1)), employment_status=status, **kw)
    if role:
        RoleAssignment.objects.create(employee=e, role=role)
    if sections:
        e.sections.set(sections)
    return e


def leave_with_actions(emp, actor, submitted, steps, status, route=LeaveApplication.ROUTE_COSP, lt=None):
    """steps: [(datetime, action, resulting_status)]."""
    lt = lt or LeaveType.objects.get_or_create(code="TST", defaults=dict(
        name="Test Leave", applicable_to=LeaveType.APPLICABLE_BOTH, balance_tracking=LeaveType.TRACKING_UNTRACKED,
        requires_full_routing=True))[0]
    a = LeaveApplication.objects.create(employee=emp, leave_type=lt, start_date=submitted.date(),
                                        end_date=submitted.date(), number_of_days=1, status=status, route=route)
    LeaveApplication.objects.filter(pk=a.pk).update(submitted_at=submitted)
    for when, action, st in steps:
        act = LeaveApplicationAction.objects.create(application=a, action=action, resulting_status=st,
                                                    acted_by=actor.user)
        LeaveApplicationAction.objects.filter(pk=act.pk).update(acted_at=when)
    a.refresh_from_db()
    return a


class Base(TestCase):
    def setUp(self):
        self.er = Section.objects.create(name="Emergency Room Section", code="ER")
        self.adm = Section.objects.create(name="Administrative Section", code="ADM")
        self.hr = make_employee("hradmin", "HR-1", RoleAssignment.HR_ADMINISTRATOR, [self.adm])
        self.ao = make_employee("ao", "AO-1", RoleAssignment.ADMINISTRATIVE_OFFICER, [self.adm])
        self.coh = make_employee("coh", "COH-1", RoleAssignment.CHIEF_OF_HOSPITAL, [self.adm])
        self.sysadmin = make_employee("sysadmin", "SA-1", RoleAssignment.SYSTEM_ADMINISTRATOR, [self.adm])
        self.nurse = make_employee("nurse", "N-1", sections=[self.er], status="COSP")
        self.clerk = make_employee("clerk", "C-1", sections=[self.adm])


# -- pure logic -----------------------------------------------------------------

class StatusRuleTests(TestCase):
    def test_lower_is_better(self):
        m = Measure("X", "x", "workforce", "", "", "", better="lower")
        self.assertEqual(status_for(m, Decimal("4"), Decimal("5")), ON)
        self.assertEqual(status_for(m, Decimal("5.9"), Decimal("5")), WATCH)
        self.assertEqual(status_for(m, Decimal("7"), Decimal("5")), ACT)

    def test_higher_is_better_and_no_target(self):
        m = Measure("X", "x", "workforce", "", "", "", better="higher")
        self.assertEqual(status_for(m, Decimal("95"), Decimal("90")), ON)
        self.assertEqual(status_for(m, Decimal("85"), Decimal("90")), WATCH)
        self.assertEqual(status_for(m, Decimal("50"), Decimal("90")), ACT)
        self.assertEqual(status_for(m, Decimal("50"), None), NO_TARGET)
        self.assertEqual(status_for(m, None, Decimal("90")), NO_DATA)

    def test_problem_counts(self):
        m = Measure("X", "x", "workforce", "", "", "", problem_level=WATCH)
        self.assertEqual(status_for(m, 0, Decimal(0)), ON)
        self.assertEqual(status_for(m, 3, Decimal(0)), WATCH)

    def test_zero_base_is_no_data_not_zero(self):
        self.assertIsNone(pct(0, 0))
        self.assertIsNone(pct(3, None))
        self.assertEqual(pct(1, 3), Decimal("33.3"))

    def test_one_definition_per_id(self):
        from .measures.base import register

        with self.assertRaises(ValueError):
            register(Measure("WF-01", "dup", "workforce", "", "", ""))

    def test_forty_measures_eight_waiting(self):
        self.assertEqual(len([m for m in REGISTRY.values() if m.domain != "safety"]), 40)  # safety: test_safety.py
        self.assertEqual(sorted(m.id for m in REGISTRY.values() if m.needs),
                         ["CG-02", "CG-03", "LD-01", "LD-02", "RC-02", "RC-03", "RC-04", "WF-11"])


class WorkingDayTests(TestCase):
    def test_weekends_and_holidays_skipped(self):
        hr = make_employee("h", "H-1")
        Holiday.objects.create(date=date(2027, 3, 3), name="Test holiday", kind="REGULAR", created_by=hr.user)
        cal = processing.WorkCalendar(date(2027, 3, 1), date(2027, 3, 31))
        # Mon Mar 1 -> Mon Mar 8: Tue, (Wed holiday), Thu, Fri, Mon = 4
        self.assertEqual(cal.between(date(2027, 3, 1), date(2027, 3, 8)), 4)
        self.assertEqual(cal.between(date(2027, 3, 1), date(2027, 3, 1)), 0)
        self.assertEqual(cal.between(date(2027, 3, 5), date(2027, 3, 1)), 0)


# -- processing time ------------------------------------------------------------

class ProcessingTests(Base):
    def test_steps_and_returned_time_excluded(self):
        d = date(2027, 3, 1)  # Monday
        L = LeaveApplication
        a = leave_with_actions(self.nurse, self.hr, at(d), [
            (at(d + timedelta(days=1)), "endorse", L.ENDORSED_BY_SUPERVISOR),  # Tue: endorse 1 day
            (at(d + timedelta(days=3)), "return", L.RETURNED),                 # Thu: HR returns after 2 days
            (at(d + timedelta(days=10)), "resubmit", L.SUBMITTED),             # next Thu: with requester (paused)
            (at(d + timedelta(days=11)), "endorse", L.ENDORSED_BY_SUPERVISOR),  # Fri: 1 day
            (at(d + timedelta(days=14)), "process", L.PROCESSED_BY_HR),         # Mon: 1 working day
            (at(d + timedelta(days=15)), "recommend", L.RECOMMENDED_BY_AO),     # Tue: 1
            (at(d + timedelta(days=16)), "approve", L.APPROVED),                # Wed: 1
        ], L.APPROVED)
        t = [x for x in processing.all_tracks() if x.type_code == "LEAVE" and x.pk == a.pk][0]
        cal = processing.WorkCalendar(d, d + timedelta(days=30))
        self.assertEqual(processing.bdh_days(t, cal), 1 + 2 + 1 + 1 + 1 + 1)
        self.assertEqual(processing.step_days(t, cal), {"ENDORSE": 2, "HR": 3, "AO": 1, "COH": 1})
        self.assertEqual(processing.calendar_days(t), 16)
        self.assertTrue(t.returned)
        self.assertEqual(t.returned_at_step, "HR")
        self.assertEqual(t.outcome, "approved")
        self.assertEqual(processing._local_date(t.finished_at), d + timedelta(days=16))

    def test_regular_leave_finishes_at_coh_and_capitol_is_paused(self):
        d = date(2027, 3, 1)
        L = LeaveApplication
        a = leave_with_actions(self.clerk, self.hr, at(d), [
            (at(d + timedelta(days=1)), "endorse", L.ENDORSED_BY_SUPERVISOR),
            (at(d + timedelta(days=2)), "record", L.PROCESSED_BY_HR),
            (at(d + timedelta(days=3)), "recommend", L.RECOMMENDED_BY_AO),
            (at(d + timedelta(days=4)), "recommend_capitol", L.FOR_CAPITOL_APPROVAL),
        ], L.FOR_CAPITOL_APPROVAL, route=L.ROUTE_REGULAR)
        t = [x for x in processing.all_tracks() if x.pk == a.pk and x.type_code == "LEAVE"][0]
        self.assertEqual(processing._local_date(t.finished_at), d + timedelta(days=4))
        self.assertEqual(processing.open_segment(t).step, processing.CAPITOL)
        ctx = Ctx(d, date(2027, 3, 31), "March 2027", today=date(2027, 3, 20))
        self.assertEqual(REGISTRY["OP-07"].run(ctx)[0].value, 1)
        # Not counted as an open BDH request.
        self.assertEqual(REGISTRY["OP-02"].run(ctx)[0].value, 0)

    def test_group_request_counted_once(self):
        b = OfficialRequestBatch.objects.create(request_type=OfficialRequest.OT_RESTDAY_HOLIDAY, purpose="x",
                                                filed_by=self.hr.user, filer_role="HR_ADMINISTRATOR")
        for e in (self.nurse, self.clerk):
            OfficialRequest.objects.create(request_type=OfficialRequest.OT_RESTDAY_HOLIDAY, employee=e, batch=b,
                                           start_date=date(2027, 3, 1), end_date=date(2027, 3, 1), purpose="x")
        tracks = processing.all_tracks()
        self.assertEqual(len([t for t in tracks if t.type_code == "OFFICIAL_GROUP"]), 1)
        self.assertEqual(len([t for t in tracks if t.type_code == "OFFICIAL"]), 0)
        self.assertEqual(tracks[0].employee_ids if tracks[0].type_code == "OFFICIAL_GROUP" else None,
                         {self.nurse.pk, self.clerk.pk})

    def test_sla_state_uses_setting_then_default(self):
        d = date(2027, 3, 1)
        a = leave_with_actions(self.nurse, self.hr, at(d), [
            (at(d), "endorse", LeaveApplication.ENDORSED_BY_SUPERVISOR)], LeaveApplication.ENDORSED_BY_SUPERVISOR)
        t = [x for x in processing.all_tracks() if x.pk == a.pk and x.type_code == "LEAVE"][0]
        cal = processing.WorkCalendar(d, d + timedelta(days=60))
        from .measures.operations import sla_state

        # default 5 working days; Mar 10 = 7 working days later -> past target
        self.assertEqual(sla_state(t, cal, date(2027, 3, 10))[3], "BREACHED")
        store.change(self.hr.user, "sla.LEAVE.HR", "10", date(2027, 1, 1), "OO-1")
        self.assertEqual(sla_state(t, cal, date(2027, 3, 10))[3], "WITHIN")
        self.assertEqual(sla_state(t, cal, date(2027, 3, 12))[3], "AT_RISK")


# -- every measure runs ----------------------------------------------------------

class MeasureSmokeTests(Base):
    def test_every_measure_runs_on_small_data(self):
        d = date(2027, 3, 1)
        leave_with_actions(self.nurse, self.hr, at(d), [(at(d), "endorse", LeaveApplication.ENDORSED_BY_SUPERVISOR)],
                           LeaveApplication.ENDORSED_BY_SUPERVISOR)
        for group in ("", SectionGroup.CLINICAL):
            SectionGroup.objects.update_or_create(section=self.er, defaults={"group": "CLINICAL", "set_by": self.hr.user})
            ctx = Ctx(d, date(2027, 3, 31), "March 2027", group=group, today=date(2027, 3, 15))
            for m in REGISTRY.values():
                res, status, target = m.run(ctx)
                if m.needs:
                    self.assertEqual(status, NO_DATA, m.id)
                if m.records and not m.needs:
                    cols, rows = m.records(ctx)
                    self.assertIsInstance(rows, list, m.id)

    def test_card_count_matches_its_record_list(self):
        """Reconciliation: the top number equals the rows behind it."""
        ctx = Ctx(date(2027, 3, 1), date(2027, 3, 31), "March 2027", today=date(2027, 3, 15))
        for mid in ["WF-01", "WF-04", "OP-02", "OP-07", "AT-01", "AT-04", "CG-01", "RC-01"]:
            m = REGISTRY[mid]
            self.assertEqual(m.run(ctx)[0].value, len(m.records(ctx)[1]), mid)

    def test_headcount_scope_and_history(self):
        self.clerk.separation_date = date(2027, 3, 10)
        self.clerk.is_active = False
        self.clerk.save()
        before = Ctx(date(2027, 3, 1), date(2027, 3, 31), "", today=date(2027, 3, 5))
        after = Ctx(date(2027, 3, 1), date(2027, 3, 31), "", today=date(2027, 3, 20))
        self.assertEqual(REGISTRY["WF-01"].run(before)[0].value, 6)
        self.assertEqual(REGISTRY["WF-01"].run(after)[0].value, 5)
        er = Ctx(date(2027, 3, 1), date(2027, 3, 31), "", section=self.er, today=date(2027, 3, 20))
        self.assertEqual(REGISTRY["WF-01"].run(er)[0].value, 1)
        self.assertEqual(REGISTRY["WF-05"].run(after)[0].count, 1)

    def test_archived_left_out_everywhere(self):
        """Owner decision 2026-12-12: archived staff are not counted. Home, the classic
        Dashboard and v2 give the same number, even if the account is still ticked active."""
        from dashboard import stats
        from homepage import kpis

        today = date.today()
        ctx = Ctx(today.replace(day=1), today, "", today=today)
        before = (kpis.headcount(), stats.headcount(), REGISTRY["WF-01"].run(ctx)[0].value)
        self.assertEqual(len(set(before)), 1, before)
        self.clerk.archived_at = timezone.now()
        self.clerk.save()  # is_active left True on purpose
        ctx = Ctx(today.replace(day=1), today, "", today=today)
        after = (kpis.headcount(), stats.headcount(), REGISTRY["WF-01"].run(ctx)[0].value)
        self.assertEqual(after, tuple(n - 1 for n in before))
        self.assertEqual(stats.headcount(section=self.adm),
                         Employee.objects.filter(sections=self.adm, is_active=True,
                                                 archived_at__isnull=True).distinct().count())

    def test_clinical_share_needs_tags(self):
        ctx = Ctx(date(2027, 3, 1), date(2027, 3, 31), "", today=date(2027, 3, 20))
        self.assertEqual(REGISTRY["WF-03"].run(ctx)[1], NO_DATA)
        SectionGroup.objects.create(section=self.er, group="CLINICAL", set_by=self.hr.user)
        SectionGroup.objects.create(section=self.adm, group="NON_CLINICAL", set_by=self.hr.user)
        ctx = Ctx(date(2027, 3, 1), date(2027, 3, 31), "", today=date(2027, 3, 20))
        res = REGISTRY["WF-03"].run(ctx)[0]
        self.assertEqual((res.count, res.base), (1, 6))

    def test_coverage_below_minimum(self):
        from schedules.models import DutySchedule, ScheduleCell, ScheduleRow, ShiftCode

        shift = ShiftCode.objects.create(code="AM", description="Morning", start_time=time(6), end_time=time(14),
                                         paid_hours=8, is_duty=True)
        s = DutySchedule.objects.create(section=self.er, year=2027, month=3, status=DutySchedule.APPROVED,
                                        prepared_by=self.hr.user, cutoff_date=date(2027, 2, 20))
        row = ScheduleRow.objects.create(schedule=s, employee=self.nurse)
        ScheduleCell.objects.create(row=row, date=date(2027, 3, 2), shift=shift)
        ctx = Ctx(date(2027, 3, 1), date(2027, 3, 31), "", today=date(2027, 3, 1))
        self.assertEqual(REGISTRY["WF-08"].run(ctx)[1], NO_DATA)
        MinimumStaffing.objects.create(section=self.er, shift=shift, minimum=2, effective_from=date(2027, 1, 1),
                                       set_by=self.hr.user)
        ctx = Ctx(date(2027, 3, 1), date(2027, 3, 31), "", today=date(2027, 3, 1))
        res, status, _ = REGISTRY["WF-08"].run(ctx)
        self.assertEqual((res.value, status), (1, ACT))


# -- Action Center ---------------------------------------------------------------

@override_settings(DASHBOARD_V2=True)
class ActionCenterTests(Base):
    def _stuck_leave(self):
        d = timezone.localdate() - timedelta(days=21)
        return leave_with_actions(self.nurse, self.hr, at(d), [(at(d), "endorse", LeaveApplication.ENDORSED_BY_SUPERVISOR)],
                                  LeaveApplication.ENDORSED_BY_SUPERVISOR)

    def test_item_opens_once_and_resolves_when_cause_gone(self):
        a = self._stuck_leave()
        today = timezone.localdate()
        ctx = Ctx(today.replace(day=1), today, "")
        attention.sync(ctx)
        attention.sync(Ctx(today.replace(day=1), today, ""))
        items = ActionItem.objects.filter(rule="sla")
        self.assertEqual(items.count(), 1)
        self.assertEqual(items[0].severity, ActionItem.ACT)
        LeaveApplication.objects.filter(pk=a.pk).update(status=LeaveApplication.APPROVED)
        act = LeaveApplicationAction.objects.create(application=a, action="process", resulting_status="PROCESSED_BY_HR",
                                                    acted_by=self.hr.user)
        attention.sync(Ctx(today.replace(day=1), today, ""))
        item = ActionItem.objects.get(rule="sla")
        self.assertEqual(item.status, ActionItem.RESOLVED)
        self.assertTrue(item.notes.filter(note__startswith="Resolved automatically").exists())

    def test_assign_requires_note_and_manager(self):
        self._stuck_leave()
        today = timezone.localdate()
        attention.sync(Ctx(today.replace(day=1), today, ""))
        item = ActionItem.objects.get(rule="sla")
        url = reverse("dashboard:v2_action", args=[item.pk])
        self.client.force_login(self.ao.user)
        hrp = make_employee("hrp", "HRP-1", RoleAssignment.HR_PROCESSOR)
        self.client.post(url, {"owner": hrp.pk, "note": ""})
        item.refresh_from_db()
        self.assertIsNone(item.owner)  # no note, nothing changed
        self.client.post(url, {"owner": hrp.pk, "due_date": "2030-01-10", "note": "Please process today."})
        item.refresh_from_db()
        self.assertEqual((item.owner, item.status, item.due_date), (hrp, ActionItem.ASSIGNED, date(2030, 1, 10)))
        # The owner may resolve, not close.
        self.client.force_login(hrp.user)
        self.client.post(url, {"status": ActionItem.CLOSED, "note": "x"})
        item.refresh_from_db()
        self.assertEqual(item.status, ActionItem.ASSIGNED)
        self.client.post(url, {"status": ActionItem.RESOLVED, "note": "Processed."})
        item.refresh_from_db()
        self.assertEqual(item.status, ActionItem.RESOLVED)
        # The AO closes it.
        self.client.force_login(self.ao.user)
        self.client.post(url, {"status": ActionItem.CLOSED, "note": "Checked."})
        item.refresh_from_db()
        self.assertEqual(item.status, ActionItem.CLOSED)
        self.assertEqual(item.notes.exclude(by=None).count(), 3)
        self.assertTrue(AccessLog.objects.filter(kind=AccessLog.ACTION).exists())

    def test_non_owner_staff_cannot_update(self):
        self._stuck_leave()
        today = timezone.localdate()
        attention.sync(Ctx(today.replace(day=1), today, ""))
        item = ActionItem.objects.get(rule="sla")
        hrp = make_employee("hrp", "HRP-1", RoleAssignment.HR_PROCESSOR)
        self.client.force_login(hrp.user)
        r = self.client.post(reverse("dashboard:v2_action", args=[item.pk]), {"status": "CLOSED", "note": "x"})
        self.assertEqual(r.status_code, 403)


# -- access log, settings, snapshots ---------------------------------------------

class AccessLogTests(TestCase):
    def test_chain_detects_tampering(self):
        u = User.objects.create_user("x", password="pw-test-123")
        for i in range(3):
            access_log.write(u, AccessLog.VIEW, "Overview", f"n={i}")
        self.assertEqual(access_log.verify_chain(), (True, None))
        row = AccessLog.objects.order_by("pk")[1]
        with self.assertRaises(PermissionDenied):
            row.save()
        with self.assertRaises(PermissionDenied):
            row.delete()
        AccessLog.objects.filter(pk=row.pk).update(detail="changed")  # bypassing the model
        self.assertEqual(access_log.verify_chain(), (False, row.pk))


class SettingsStoreTests(TestCase):
    def test_history_and_effective_dates(self):
        u = User.objects.create_user("x", password="pw-test-123")
        self.assertEqual(store.get("target.AT-02"), Decimal("5"))
        self.assertIsNone(store.get("target.OP-05"))
        store.change(u, "target.OP-05", "90", date(2027, 1, 1), "OO 12")
        store.change(u, "target.OP-05", "95", date(2027, 6, 1), "OO 30")
        self.assertEqual(store.get("target.OP-05", date(2027, 3, 1)), Decimal("90"))
        self.assertEqual(store.get("target.OP-05", date(2027, 7, 1)), Decimal("95"))
        self.assertEqual(store.history("target.OP-05").count(), 2)
        with self.assertRaises(ValueError):
            store.change(u, "target.OP-05", "-1", date(2027, 1, 1))


class SnapshotTests(Base):
    def test_take_lock_and_never_change(self):
        sm, n = snapshots.take(2026, 11)
        self.assertGreater(n, 30)
        self.assertTrue(Snapshot.objects.filter(snapshot_month=sm, measure="WF-01", section=None).exists())
        snapshots.lock(2026, 11, self.hr.user)
        with self.assertRaises(ValueError):
            snapshots.take(2026, 11)
        with self.assertRaises(PermissionDenied):
            Snapshot.objects.filter(snapshot_month=sm).first().save()

    def test_unfinished_month_refused_and_command(self):
        today = timezone.localdate()
        with self.assertRaises(ValueError):
            snapshots.take(today.year, today.month)
        call_command("dashboard_snapshot", "2026", "10", stdout=open("/dev/null", "w"))
        self.assertTrue(SnapshotMonth.objects.filter(year=2026, month=10).exists())


# -- pages and access ------------------------------------------------------------

@override_settings(DASHBOARD_V2=True)
class PageTests(Base):
    PAGES = [("dashboard:dashboard_home", []), ("dashboard:v2_domain", ["workforce"]),
             ("dashboard:v2_domain", ["recruitment"]), ("dashboard:v2_domain", ["talent"]),
             ("dashboard:v2_domain", ["processing"]), ("dashboard:v2_domain", ["attendance"]),
             ("dashboard:v2_domain", ["compliance"]), ("dashboard:v2_list", ["OP-02"]),
             ("dashboard:v2_list", ["WF-11"]), ("dashboard:v2_trends", []), ("dashboard:v2_dictionary", []),
             ("dashboard:v2_actions", []), ("dashboard:v2_settings", []), ("dashboard:v2_access_log", []),
             ("dashboard:v2_gaps", ["birthdate"])]

    def test_hr_ao_coh_open_every_page(self):
        for who in (self.hr, self.ao, self.coh):
            self.client.force_login(who.user)
            for name, args in self.PAGES:
                r = self.client.get(reverse(name, args=args), {"period": "quarter", "year": "2027", "quarter": "1",
                                                               "section": str(self.er.pk)})
                self.assertEqual(r.status_code, 200, (who, name, args))
        self.assertTrue(access_log.verify_chain()[0])
        self.assertTrue(AccessLog.objects.filter(kind=AccessLog.VIEW).exists())

    def test_system_admin_and_staff_refused(self):
        for who in (self.sysadmin, self.clerk):
            self.client.force_login(who.user)
            self.assertEqual(self.client.get(reverse("dashboard:dashboard_home")).status_code, 403)
            self.assertEqual(self.client.get(reverse("dashboard:v2_domain", args=["workforce"])).status_code, 403)

    def test_bad_filters_are_ignored(self):
        self.client.force_login(self.hr.user)
        r = self.client.get(reverse("dashboard:dashboard_home"), {"section": "1 OR 1=1", "group": "x", "year": "abc"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.client.get(reverse("dashboard:v2_domain", args=["nope"])).status_code, 404)
        self.assertEqual(self.client.get(reverse("dashboard:v2_list", args=["ZZ-99"])).status_code, 404)

    def test_export_is_logged(self):
        self.client.force_login(self.coh.user)
        r = self.client.get(reverse("dashboard:v2_list", args=["WF-01"]), {"format": "xlsx"})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(AccessLog.objects.filter(kind=AccessLog.EXPORT, page__startswith="WF-01").exists())
        self.client.get(reverse("dashboard:leave_balance_report"), {"format": "xlsx"})
        self.assertTrue(AccessLog.objects.filter(kind=AccessLog.EXPORT, page="Leave Balance report").exists())

    def test_only_hr_admin_changes_settings(self):
        url = reverse("dashboard:v2_settings")
        self.client.force_login(self.ao.user)
        r = self.client.post(url, {"kind": "value", "key": "target.OP-05", "value": "90"})
        self.assertEqual(r.status_code, 403)
        self.client.force_login(self.hr.user)
        self.client.post(url, {"kind": "value", "key": "target.OP-05", "value": "90", "approval_ref": "OO-1"})
        self.assertEqual(store.get("target.OP-05"), Decimal("90"))
        self.client.post(url, {"kind": "value", "key": "sla.LEAVE.HR", "value": "3"})
        self.assertEqual(store.get("sla.LEAVE.HR"), Decimal("3"))
        self.client.post(url, {"kind": "value", "key": "evil.key", "value": "3"})
        self.assertFalse(store.history("evil.key").exists())
        self.client.post(url, {"kind": "group", "section": self.er.pk, "group": "CLINICAL"})
        self.assertEqual(SectionGroup.objects.get(section=self.er).group, "CLINICAL")
        self.assertTrue(AccessLog.objects.filter(kind=AccessLog.SETTING).count() >= 3)


class SwitchOffTests(Base):
    """With DASHBOARD_V2 off (the default) everything is as before."""

    @override_settings(DASHBOARD_V2=False)
    def test_old_page_and_old_access(self):
        self.client.force_login(self.sysadmin.user)
        r = self.client.get(reverse("dashboard:dashboard_home"))
        self.assertEqual(r.status_code, 200)
        self.assertTemplateUsed(r, "dashboard/dashboard_home.html")
        self.assertEqual(self.client.get(reverse("dashboard:v2_trends")).status_code, 404)
        self.assertEqual(self.client.get(reverse("dashboard:v2_actions")).status_code, 404)
        self.client.get(reverse("dashboard:leave_balance_report"), {"format": "xlsx"})
        self.assertFalse(AccessLog.objects.exists())


# -- UI/UX redesign (owner brief 2026-12-11) -------------------------------------------

class ChartScaleTests(TestCase):
    def test_whole_number_ticks(self):
        from .charts import _nice_ticks

        self.assertEqual(_nice_ticks(37), (40, 10))
        self.assertEqual(_nice_ticks(49), (60, 10))
        self.assertEqual(_nice_ticks(14), (20, 5))
        for v in (3, 7, 14, 37, 49, 120, 999):
            top, step = _nice_ticks(v)
            self.assertEqual(step, int(step))
            self.assertGreaterEqual(top, v)
            self.assertLessEqual(top / step, 6)
        self.assertEqual(_nice_ticks(1.5)[1], 0.5)  # medians under 2 days may use half steps

    def test_not_tracked_months_are_gaps_not_zero(self):
        from .charts import line_chart

        svg = str(line_chart([{"label": "Jan 2026", "count": None, "source": "Not tracked"},
                              {"label": "Feb 2026", "count": 12, "source": "Saved"},
                              {"label": "Mar 2026", "count": 20, "source": "Live"}], "t", "Count"))
        self.assertIn("not tracked yet", svg)
        self.assertEqual(svg.count("<circle"), 2)
        self.assertNotIn(">12.5<", svg)


@override_settings(DASHBOARD_V2=True)
class RedesignTests(Base):
    def _item(self, key, rule="forced_leave", sev=ActionItem.WATCH, over=None, age=None):
        now = timezone.now()
        return ActionItem.objects.create(key=key, rule=rule, domain="attendance", severity=sev, title=f"Item {key}",
                                         first_seen=now, last_seen=now, over_by=over, age_days=age)

    def test_settings_batch_needs_reference_and_saves_only_changes(self):
        url = reverse("dashboard:v2_settings")
        self.client.force_login(self.hr.user)
        data = {"kind": "batch", "v__target.OP-05": "90", "v__sla.ALL.HR": "2", "v__attention.step_days": "5",
                "g__%d" % self.er.pk: "CLINICAL", "effective_from": timezone.localdate().isoformat()}
        self.client.post(url, data)
        self.assertIsNone(store.get("target.OP-05"))  # no reference: nothing saved, tag included
        self.assertFalse(SectionGroup.objects.filter(section=self.er).exists())
        self.client.post(url, {**data, "approval_ref": "Office Order 1"})
        self.assertEqual(store.get("target.OP-05"), Decimal("90"))
        self.assertEqual(store.get("sla.ALL.HR"), Decimal("2"))
        self.assertFalse(store.history("attention.step_days").exists())  # unchanged value: no history line
        self.assertEqual(SectionGroup.objects.get(section=self.er).group, "CLINICAL")
        self.assertEqual(store.history("target.OP-05").first().approval_ref, "Office Order 1")
        self.client.force_login(self.ao.user)
        self.assertEqual(self.client.post(url, {**data, "approval_ref": "x"}).status_code, 403)

    def test_quick_assign_from_the_list(self):
        a, b = self._item("q1"), self._item("q2")
        url = reverse("dashboard:v2_actions_quick")
        hrp = make_employee("hrp2", "HRP-2", RoleAssignment.HR_PROCESSOR, [self.adm])
        self.client.force_login(hrp.user)
        self.assertEqual(self.client.post(url, {"ids": f"{a.pk}", "owner": hrp.pk}).status_code, 403)
        self.client.force_login(self.ao.user)
        r = self.client.post(url, {"ids": f"{a.pk},{b.pk}", "owner": hrp.pk, "due_date": "2030-01-31",
                                   "next": "https://evil.example/"})
        self.assertEqual(r["Location"], "/dashboard/actions/")
        for i in (a, b):
            i.refresh_from_db()
            self.assertEqual(i.owner, hrp)
            self.assertEqual(i.status, ActionItem.ASSIGNED)
            self.assertEqual(i.due_date, date(2030, 1, 31))
            note = i.notes.filter(by=self.ao.user).get()
            self.assertIn("set from the list by", note.note)
        self.assertTrue(AccessLog.objects.filter(kind=AccessLog.ACTION).exists())

    def test_same_kind_watch_items_fold_into_one_row(self):
        for n in range(4):
            self._item(f"f{n}")
        from unittest import mock

        self.client.force_login(self.hr.user)
        with mock.patch("dashboard.views_v2.attention.sync"):  # keep the hand-made items open
            r = self.client.get(reverse("dashboard:v2_actions"))
        mine = [g for g in r.context["groups"] if g["rule"] == "forced_leave"]
        self.assertEqual(len(mine), 1)
        self.assertEqual(len(mine[0]["items"]), 4)
        self.assertFalse(any(row["item"].rule == "forced_leave" for row in r.context["rows"]))

    def test_needs_attention_most_overdue_first(self):
        from . import views_v2

        self._item("s1", rule="sla", sev=ActionItem.ACT, over=2, age=4)
        self._item("s2", rule="sla", sev=ActionItem.ACT, over=12, age=14)
        self._item("w1", rule="sla", sev=ActionItem.WATCH, over=0, age=1)
        order = [i.key for i in views_v2._attention_order(ActionItem.objects.all())]
        self.assertEqual(order, ["s2", "s1", "w1"])

    def test_pipeline_and_gap_banners(self):
        self.client.force_login(self.hr.user)
        r = self.client.get(reverse("dashboard:v2_domain", args=["processing"]))
        self.assertContains(r, "Approval pipeline")
        self.assertEqual([s["code"] for s in r.context["pipeline"]], processing.BDH_STEPS)
        self.assertNotContains(r, "OP-01 Requests filed: breakdown")
        r = self.client.get(reverse("dashboard:v2_domain", args=["workforce"]))
        self.assertContains(r, "birth date not recorded")
        r = self.client.get(reverse("dashboard:v2_gaps", args=["birthdate"]))
        self.assertContains(r, "Nurse")
        self.assertEqual(self.client.get(reverse("dashboard:v2_gaps", args=["nope"])).status_code, 404)

    def test_dictionary_readiness(self):
        self.client.force_login(self.hr.user)
        r = self.client.get(reverse("dashboard:v2_dictionary"))
        states = {row["m"].id: row["state"] for row in r.context["rows"]}
        self.assertEqual(states["WF-11"], "waiting")
        self.assertEqual(states["OP-05"], "setup")
        self.assertEqual(states["WF-01"], "live")
