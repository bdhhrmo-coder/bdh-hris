"""Preventive maintenance schedule (decision 6 = A) with the AO approving each line once (decision 8 = A).

A new line, or a change to what, where, which office or how often, waits for the AO. Only an approved line
creates job orders: on its date the daily job files one (priority Low, due on the scheduled date, status
Approved, stamp "Approved (PM schedule line, <date>)"), straight to the GSU head or ICTU, then moves the line
to its next date. Lines are switched off, never deleted. Compliance = done on or before the scheduled date.
"""

import calendar
from datetime import date

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from notifications.services import notify

from . import access, clocks
from .models import JobOrder as J, JobOrderAction, PMLineAction, PMScheduleLine as L, PriorityTarget

KEY_FIELDS = ("what", "location", "section_id", "unit_id", "service_type_id", "frequency")


def add_months(d, months):
    m = d.month - 1 + months
    y, m = d.year + m // 12, m % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def _log(line, action, user, notes=""):
    PMLineAction.objects.create(line=line, action=action, notes=(notes or "")[:255], acted_by=user)


def _url():
    return reverse("joborders:pm")


@transaction.atomic
def save_line(acting, user, line, data):
    """Add or change a line. GSU head keeps GSU lines, ICTU keeps IT lines."""
    st = data["service_type"]
    if not access.may_keep_pm(acting, st.receiving_office):
        raise PermissionDenied
    if line.pk and line.service_type.receiving_office != st.receiving_office:
        raise ValidationError("A line cannot move between GSU and ICTU; switch it off and add a new one.")
    if data["next_date"] < timezone.localdate():
        raise ValidationError("The next date cannot be in the past.")
    before = {f: getattr(line, f) for f in KEY_FIELDS} if line.pk else None
    for k, v in data.items():
        setattr(line, k, v)
    new = line.pk is None
    if new:
        line.created_by = user
    key_changed = new or any(getattr(line, f) != before[f] for f in KEY_FIELDS)
    if key_changed or line.status in (L.RETURNED, L.OFF):
        line.status = L.PENDING
        line.approved_by, line.approved_at = None, None
    line.save()
    _log(line, "add" if new else "change", user,
         "" if new else ("Changed; waits for AO approval." if line.status == L.PENDING else "Next date changed."))
    if line.status == L.PENDING:
        notify(list(access.approvers_for_pm()), f"Preventive maintenance line \"{line.what}\" is waiting for your "
                                                "approval.", _url())
    return line


@transaction.atomic
def approve_line(acting, user, line):
    if not access.may_approve_pm(acting) or line.status != L.PENDING or line.created_by_id == user.pk:
        raise PermissionDenied
    line.status = L.APPROVED
    line.approved_by, line.approved_at = user, timezone.now()
    line.save()
    _log(line, "approve", user)


@transaction.atomic
def return_line(acting, user, line, notes):
    if not access.may_approve_pm(acting) or line.status != L.PENDING:
        raise PermissionDenied
    notes = (notes or "").strip()
    if not notes:
        raise ValidationError("Please type a remark explaining why. Nothing was changed.")
    line.status = L.RETURNED
    line.save()
    _log(line, "return", user, notes)
    keeper = getattr(line.created_by, "employee", None)
    notify(keeper, f"Preventive maintenance line \"{line.what}\" was returned: {notes}", _url())


@transaction.atomic
def switch_off(acting, user, line, notes):
    if not access.may_keep_pm(acting, line.receiving_office) or line.status == L.OFF:
        raise PermissionDenied
    notes = (notes or "").strip()
    if not notes:
        raise ValidationError("Please type a reason. Nothing was changed.")
    line.status = L.OFF
    line.save()
    _log(line, "off", user, notes)


def generate_due(today=None):
    """Create the job orders of approved lines whose date has come (never twice for one date)."""
    from .services import next_reference

    today = today or timezone.localdate()
    made = []
    for line in L.objects.filter(status=L.APPROVED, next_date__lte=today).select_related("service_type",
                                                                                          "section", "unit"):
        with transaction.atomic():
            scheduled = line.next_date
            if not J.objects.filter(pm_line=line, pm_scheduled_date=scheduled).exists():
                job = J(section=line.section, unit=line.unit, service_type=line.service_type,
                        priority=PriorityTarget.LOW, location=line.location, equipment=line.what,
                        details=f"Preventive maintenance ({line.get_frequency_display().lower()}): {line.what}.",
                        pm_line=line, pm_scheduled_date=scheduled, status=J.APPROVED)
                job.reference = next_reference(scheduled.year)
                now = timezone.now()
                job.approved_at = line.approved_at or now
                clocks.start_work_clock(job, now)
                job.save()
                JobOrderAction.objects.create(job=job, action="pm_create", resulting_status=job.status,
                                              notes=f"From the PM schedule (line approved "
                                                    f"{timezone.localtime(job.approved_at):%b %d, %Y}).")
                notify(list(access.receivers(job)), f"Preventive maintenance job order {job.reference} "
                                                    f"({line.what}) is due {scheduled:%b %d}; please assign it.",
                       reverse("joborders:detail", args=[job.pk]))
                notify(access.office_supervisors(job), f"Preventive maintenance {job.reference} ({line.what}) is "
                                                       f"scheduled for {scheduled:%b %d}.",
                       reverse("joborders:detail", args=[job.pk]))
                made.append(job)
            line.next_date = add_months(scheduled, L.MONTHS[line.frequency])
            line.save(update_fields=["next_date"])
    return made


def compliance(jobs):
    """PM compliance: done on or before the scheduled date."""
    due = [j for j in jobs if j.is_pm]
    on_time = [j for j in due if j.done_at and timezone.localtime(j.done_at).date() <= j.pm_scheduled_date]
    late = [j for j in due if j.done_at and timezone.localtime(j.done_at).date() > j.pm_scheduled_date]
    pct = round(100 * len(on_time) / len(due), 1) if due else None
    return {"due": len(due), "on_time": len(on_time), "late": len(late), "not_done": len(due) - len(on_time) - len(late),
            "pct": pct}
