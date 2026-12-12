"""The two clocks of a job order (plan section 5; owner decisions Dec 7, 2026).

Working day = Monday to Friday minus the holiday list (decision: IRR "a day where officers and employees are
required to render work"; employees/holidays.py). Hour targets count calendar hours (they are for urgent work).

ARTA clock: 3 working days, from the office head's endorsement, when the AO receives a complete request
(decision 7 = A, RA 11032 Sec. 9(b)), to the AO's approve, return or reject. One extension by the AO with a
reason; HR may suspend it for force majeure with a reason; never "deemed approved". BDH's own standard for an
internal service.

Work clock: from approval (Emergency: from the call or filing) - response = assignment, completion = done.
Completion is due at the EARLIER of the priority target and the service-type target (decision 5 = A).
Time on hold is added to the due time (the clock pauses). A preventive maintenance job is due on its scheduled
date and on hold does not move it (Admin Tracker rule).
"""

from datetime import datetime, time, timedelta

from django.conf import settings
from django.utils import timezone

from employees.holidays import add_working_days, is_working_day


def _rules():
    return settings.JOB_ORDER_RULES


def _end_of(day):
    return timezone.make_aware(datetime.combine(day, time(_rules()["WORKDAY_END_HOUR"], 0)))


def _first_working_day(day):
    while not is_working_day(day):
        day += timedelta(days=1)
    return day


def day_target_due(start, days):
    """Due time for a target of `days` working days (0 = same day) counted from `start` (aware datetime)."""
    local = timezone.localtime(start)
    if days == 0:
        day = _first_working_day(local.date())
        due = _end_of(day)
        if due <= start:  # filed after hours: the next working day
            due = _end_of(add_working_days(day, 1))
        return due
    return _end_of(add_working_days(local.date(), days))


def completion_due(job, start, priority_target):
    """Earlier of the priority target and the service-type target (decision 5 = A)."""
    if job.is_pm and job.pm_scheduled_date:
        return _end_of(job.pm_scheduled_date)
    options = []
    pt = priority_target
    if pt.completion_days:
        options.append(day_target_due(start, pt.completion_days))
    if pt.completion_hours:
        options.append(start + timedelta(hours=pt.completion_hours))
    st = job.service_type
    if not st.preventive:
        options.append(day_target_due(start, st.target_days or 0))
    return min(options)


def response_due(start, priority_target):
    return start + timedelta(hours=priority_target.response_hours)


def start_work_clock(job, start):
    """Set the response and completion due times from `start` (approval, or the Emergency call)."""
    from .models import PriorityTarget

    pt = PriorityTarget.objects.get(priority=job.priority)
    job.work_clock_from = start
    job.response_due_at = response_due(start, pt)
    job.completion_due_at = completion_due(job, start, pt)


def start_arta(job, when):
    job.arta_started_at = when
    job.arta_due = add_working_days(timezone.localtime(when).date(), _rules()["ARTA_WORKING_DAYS"])


def held_seconds(job, now=None):
    total = job.held_seconds
    if job.on_hold_since:
        total += int(((now or timezone.now()) - job.on_hold_since).total_seconds())
    return total


def effective_completion_due(job, now=None):
    """The completion due time with the time on hold added (PM jobs: the scheduled date, never moved)."""
    if job.completion_due_at is None:
        return None
    if job.is_pm:
        return job.completion_due_at
    return job.completion_due_at + timedelta(seconds=held_seconds(job, now))


def requested_date_hint(requested_date, due_at):
    """Decision 4 = A: the Requested Due Date is the requester's wish; if it is earlier than the job will be
    due, suggest a higher priority. The clocks never follow it."""
    if not requested_date or not due_at:
        return ""
    due_day = timezone.localtime(due_at).date()
    if requested_date < due_day:
        return (f"Your date ({requested_date:%b %d}) is earlier than this job will be due ({due_day:%b %d}). "
                "If it can't wait, choose a higher priority.")
    return ""


# -- states shown on screens and in the report -----------------------------------------------------------

def arta_state(job, today=None):
    """'met' / 'late' / 'running' / 'overdue' / 'suspended' / None (not started)."""
    if job.arta_started_at is None:
        return None
    if job.arta_suspension_reason:
        return "suspended"
    decided = _arta_decided_at(job)
    if decided is not None:
        return "met" if timezone.localtime(decided).date() <= job.arta_due else "late"
    today = today or timezone.localdate()
    return "running" if today <= job.arta_due else "overdue"


def _arta_decided_at(job):
    act = job.actions.filter(action__in=("approve", "return", "reject"),
                             acted_at__gte=job.arta_started_at).order_by("acted_at").first()
    return act.acted_at if act else None


def response_state(job, now=None):
    if job.response_due_at is None:
        return None
    if job.assigned_at:
        return "met" if job.assigned_at <= job.response_due_at else "late"
    return "running" if (now or timezone.now()) <= job.response_due_at else "overdue"


def completion_state(job, now=None):
    due = effective_completion_due(job, now)
    if due is None:
        return None
    if job.done_at:
        return "met" if job.done_at <= due else "late"
    if job.status == job.ON_HOLD and not job.is_pm:
        return "paused"
    return "running" if (now or timezone.now()) <= due else "overdue"


def is_overdue(job, now=None):
    return response_state(job, now) == "overdue" or completion_state(job, now) == "overdue"
