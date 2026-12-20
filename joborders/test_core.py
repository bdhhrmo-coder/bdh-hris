"""Job Order core: routing, no self-acting, the two clocks, emergency path, PM schedule (made-up data)."""

from datetime import date, datetime, timedelta
from unittest import mock

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase, override_settings
from django.utils import timezone

from employees.models import Holiday

from . import access, clocks, pm, services
from .models import JobOrder as J, PMScheduleLine as L, PriorityTarget as P
from .testutil import Cast, service

MANILA = timezone.get_fixed_timezone(480)


def at(y, m, d, h=9, mi=0):
    return datetime(y, m, d, h, mi, tzinfo=MANILA)


def new_job(cast, who, svc, priority=P.MEDIUM, section=None, **kw):
    data = dict(section=section or who.sections.first(), service_type=svc, priority=priority,
                location="Room 1", details="Made-up problem.", **kw)
    return services.file_job(who, who.user, data)


class RoutingTests(TestCase):
    def setUp(self):
        self.c = Cast()
        self.repair = service("Electrical", "REPAIR")

    def test_full_route_and_no_self_acting(self):
        c = self.c
        job = new_job(c, c.labstaff, self.repair)
        self.assertEqual(job.status, J.FILED)
        self.assertTrue(job.reference.startswith(f"JO-{timezone.localdate().year}-"))
        with self.assertRaises(PermissionDenied):
            services.endorse(job, c.labstaff, c.labstaff.user)          # never one's own
        with self.assertRaises(PermissionDenied):
            services.approve(job, c.ao, c.ao.user)                      # not before the office head
        services.endorse(job, c.labhead, c.labhead.user)
        self.assertEqual(job.status, J.ENDORSED)
        self.assertIsNotNone(job.arta_due)                              # ARTA clock starts at endorsement (7A)
        services.approve(job, c.ao, c.ao.user)
        self.assertEqual(job.status, J.APPROVED)
        with self.assertRaises(PermissionDenied):
            services.assign(job, c.ictu, c.ictu.user, c.tech)           # a GSU job never reaches ICTU
        services.assign(job, c.gsuhead, c.gsuhead.user, c.tech)
        services.start(job, c.tech, c.tech.user)
        services.hold(job, c.tech, c.tech.user, "Waiting for parts", "27-0001")
        services.resume(job, c.tech, c.tech.user)
        services.mark_done(job, c.tech, c.tech.user, "Replaced the breaker.")
        with self.assertRaises(PermissionDenied):
            services.confirm(job, c.tech, c.tech.user)                  # the technician never confirms
        services.confirm(job, c.labstaff, c.labstaff.user)
        self.assertEqual(job.status, J.CLOSED)
        self.assertEqual([a.action for a in job.actions.all()],
                         ["file", "endorse", "approve", "assign", "start", "hold", "resume", "done", "confirm"])

    def test_next_level_up(self):
        c = self.c
        nurse_job = new_job(c, c.nurse, self.repair)
        self.assertEqual({e.pk for e in access.office_heads(nurse_job)}, {c.unithead.pk})  # one endorsement only
        uh_job = new_job(c, c.unithead, self.repair)
        self.assertEqual({e.pk for e in access.office_heads(uh_job)}, {c.cn.pk})
        head_job = new_job(c, c.labhead, self.repair)                    # a section head: straight to the AO
        self.assertEqual(head_job.status, J.ENDORSED)
        ao_job = new_job(c, c.ao, self.repair, section=c.gsu)
        self.assertFalse(access.may_approve(c.ao, ao_job))
        self.assertTrue(access.may_approve(c.coh, ao_job))               # the AO's own goes to the COH

    def test_return_and_reject_need_a_remark(self):
        c = self.c
        job = new_job(c, c.labstaff, self.repair)
        with self.assertRaises(ValidationError):
            services.return_job(job, c.labhead, c.labhead.user, " ")
        services.return_job(job, c.labhead, c.labhead.user, "Say which outlet.")
        self.assertEqual(job.status, J.RETURNED)
        services.resubmit(job, c.labstaff, c.labstaff.user, {"details": "The outlet by the door."})
        self.assertEqual(job.status, J.FILED)
        services.reject_job(job, c.labhead, c.labhead.user, "Not a GSU matter.")
        self.assertEqual(job.status, J.REJECTED)

    def test_it_goes_to_ictu_and_sensitive_is_hidden(self):
        c = self.c
        job = new_job(c, c.labhead, service("User Account/Password Reset"))
        services.approve(job, c.ao, c.ao.user)
        self.assertTrue(access.may_receive(c.ictu, job))
        self.assertFalse(access.may_receive(c.gsuhead, job))
        self.assertTrue(access.can_view(c.ictu2, job))
        self.assertFalse(access.can_view(c.gsuhead, job))
        self.assertFalse(access.can_view(c.hradmin, job))               # HR has no special view
        self.assertFalse(access.can_view(c.nurse, job))

    def test_high_needs_technician_notes(self):
        c = self.c
        job = new_job(c, c.labhead, self.repair, priority=P.HIGH)
        services.approve(job, c.ao, c.ao.user)
        services.assign(job, c.gsuhead, c.gsuhead.user, c.tech)
        services.start(job, c.tech, c.tech.user)
        with self.assertRaises(ValidationError):
            services.mark_done(job, c.tech, c.tech.user, "")

    def test_requester_not_assigned_and_one_technician(self):
        c = self.c
        job = new_job(c, c.tech, self.repair)  # a GSU staff member's own job order
        services.endorse(job, c.gsuhead, c.gsuhead.user)
        services.approve(job, c.ao, c.ao.user)
        with self.assertRaises(ValidationError):
            services.assign(job, c.gsuhead, c.gsuhead.user, c.tech)
        services.assign(job, c.gsuhead, c.gsuhead.user, c.tech2)
        services.assign(job, c.gsuhead, c.gsuhead.user, c.gsuhead)  # reassign: still one technician
        job.refresh_from_db()
        self.assertEqual(job.technician_id, c.gsuhead.pk)


class EmergencyTests(TestCase):
    def setUp(self):
        self.c = Cast()

    def test_work_before_approval_and_no_reject_after_start(self):
        c = self.c
        job = new_job(c, c.labstaff, service("Plumbing"), priority=P.EMERGENCY, call_received_at=timezone.now())
        self.assertEqual(job.status, J.APPROVED)
        self.assertTrue(job.approval_pending)
        services.assign(job, c.gsuhead, c.gsuhead.user, c.tech)
        services.start(job, c.tech, c.tech.user)
        self.assertFalse(services.may_reject(c.ao, job))
        services.change_priority(job, c.ao, c.ao.user, P.HIGH, "Could wait a day.")
        self.assertTrue(job.reclassified)
        services.endorse(job, c.labhead, c.labhead.user)
        services.approve(job, c.ao, c.ao.user)
        self.assertIsNotNone(job.approved_at)
        self.assertEqual(job.status, J.IN_PROGRESS)


class ClockTests(TestCase):
    def setUp(self):
        self.c = Cast()
        Holiday.objects.create(date=date(2027, 2, 25), name="Made-up holiday", created_by=self.c.hradmin.user)

    def _job(self, svc, priority):
        return J(service_type=svc, priority=priority, section=self.c.lab)

    def test_shorter_of_the_two_targets(self):
        start = at(2027, 2, 22, 10)  # Monday
        pt = P.objects.get(priority=P.LOW)
        due = clocks.completion_due(self._job(service("Electrical", "REPAIR"), P.LOW), start, pt)
        self.assertEqual(timezone.localtime(due).date(), date(2027, 2, 23))  # 1 day beats Low's 10 days
        pt = P.objects.get(priority=P.HIGH)
        due = clocks.completion_due(self._job(service("General", "INSTALLATION"), P.HIGH), start, pt)
        self.assertEqual(due, start + timedelta(hours=24))                   # 24 h beats 3 days

    def test_weekend_and_holiday_skipped(self):
        start = at(2027, 2, 24, 10)  # Wednesday; Thu 25 is the made-up holiday
        pt = P.objects.get(priority=P.MEDIUM)
        due = clocks.completion_due(self._job(service("General", "REPAIR"), P.MEDIUM), start, pt)
        self.assertEqual(timezone.localtime(due).date(), date(2027, 3, 2))   # Fri 26, Mon 1, Tue 2

    def test_same_day_after_hours_rolls_over(self):
        due = clocks.day_target_due(at(2027, 2, 26, 18), 0)  # Friday 6 PM
        self.assertEqual(timezone.localtime(due).date(), date(2027, 3, 1))

    def test_hold_pauses_and_hint(self):
        job = self._job(service("Electrical", "REPAIR"), P.MEDIUM)
        job.completion_due_at = at(2027, 2, 23, 17)
        job.held_seconds = 3600
        self.assertEqual(clocks.effective_completion_due(job), at(2027, 2, 23, 18))
        self.assertIn("higher priority", clocks.requested_date_hint(date(2027, 2, 22), at(2027, 2, 23, 17)))
        self.assertEqual(clocks.requested_date_hint(date(2027, 2, 24), at(2027, 2, 23, 17)), "")

    def test_arta_once_extension(self):
        c = self.c
        job = new_job(c, c.labstaff, service("Electrical", "REPAIR"))
        services.endorse(job, c.labhead, c.labhead.user)
        with self.assertRaises(ValidationError):
            services.extend_arta(job, c.ao, c.ao.user, job.arta_due + timedelta(days=2), "")
        services.extend_arta(job, c.ao, c.ao.user, job.arta_due + timedelta(days=2), "Waiting for a quotation.")
        with self.assertRaises(PermissionDenied):
            services.extend_arta(job, c.ao, c.ao.user, job.arta_due + timedelta(days=4), "Again.")


class PMTests(TestCase):
    def setUp(self):
        self.c = Cast()

    def test_line_needs_ao_and_creates_one_job_per_date(self):
        c = self.c
        today = timezone.localdate()
        data = dict(what="Aircon unit 3", location="Laboratory", section=c.lab, unit=None,
                    service_type=service("Preventive"), frequency=L.QUARTERLY, next_date=today)
        with self.assertRaises(PermissionDenied):
            pm.save_line(c.ictu, c.ictu.user, L(), data)                # ICTU never keeps GSU lines
        line = pm.save_line(c.gsuhead, c.gsuhead.user, L(), data)
        self.assertEqual(pm.generate_due(today), [])                     # not approved yet
        pm.approve_line(c.ao, c.ao.user, line)
        made = pm.generate_due(today)
        self.assertEqual(len(made), 1)
        self.assertEqual(made[0].status, J.APPROVED)
        self.assertEqual(made[0].pm_scheduled_date, today)
        self.assertEqual(pm.generate_due(today), [])                     # never twice
        line.refresh_from_db()
        self.assertEqual(line.next_date, pm.add_months(today, 3))
        pm.save_line(c.gsuhead, c.gsuhead.user, line, dict(data, frequency=L.MONTHLY, next_date=line.next_date))
        line.refresh_from_db()
        self.assertEqual(line.status, L.PENDING)                         # a change goes back to the AO
