"""Who may encode, who is invited, and who sees what (E1, E2, E4)."""

from datetime import date, timedelta

from django.db.models import Q
from django.utils import timezone

from accounts.models import RoleAssignment
from employees.models import Employee

from .models import ARCHIVE_AFTER_DAYS, Activity, ActivityInvite


def active_employees():
    return Employee.objects.filter(is_active=True, archived_at__isnull=True)


def can_encode(acting):
    """E1: HR encodes, edits and cancels (HR Processor or HR Administrator)."""
    return acting is not None and (acting.has_role(RoleAssignment.HR_PROCESSOR)
                                   or acting.has_role(RoleAssignment.HR_ADMINISTRATOR))


def sees_all(acting):
    """E4: the COH, the AO and HR see every activity (view only: an absent
    approver keeps view access, CLAUDE.md §3)."""
    if acting is None:
        return False
    return any(acting.has_role(r, viewing=True) for r in (
        RoleAssignment.HR_PROCESSOR, RoleAssignment.HR_ADMINISTRATOR,
        RoleAssignment.ADMINISTRATIVE_OFFICER, RoleAssignment.CHIEF_OF_HOSPITAL))


def supervised_ids(acting):
    """Employee ids a Supervisor (or OIC) covers, view-only reach; empty set
    for everyone else."""
    if acting is None:
        return set()
    from official_requests.batch import supervised_employees

    if not acting.has_role(RoleAssignment.SUPERVISOR, viewing=True):
        return set()
    return set(supervised_employees(acting, viewing=True).values_list("pk", flat=True))


def invitee_map(activity):
    """{employee: required} for everyone invited (E2). A person reached by
    several lines is Required if any line is. Hospital-wide adds everyone
    else as Optional (they can see it and are notified)."""
    out = {}
    for line in activity.invites.select_related("employee"):
        if line.employee_id:
            people = [line.employee] if line.employee.is_active and line.employee.archived_at is None else []
        elif line.section_id:
            people = active_employees().filter(sections=line.section_id)
        else:
            people = active_employees().filter(units=line.unit_id)
        for e in people:
            out[e] = out.get(e, False) or line.required
    if activity.hospital_wide:
        for e in active_employees():
            out.setdefault(e, False)
    return out


def invitee_ids(activity):
    return {e.pk for e in invitee_map(activity)}


def _invited_q(employee):
    return (Q(invites__employee=employee)
            | Q(invites__section__in=employee.sections.all())
            | Q(invites__unit__in=employee.units.all()))


def visible_qs(acting, include_cancelled=True):
    """Activities this person may see (E4)."""
    qs = Activity.objects.all()
    if not include_cancelled:
        qs = qs.exclude(status=Activity.CANCELLED)
    if acting is None:
        return qs.none()
    if sees_all(acting):
        return qs
    q = Q(hospital_wide=True) | _invited_q(acting)
    scope = supervisor_scope(acting)
    if scope is not None:
        section_ids, unit_ids = scope
        q |= (Q(invites__employee__in=supervised_ids(acting))
              | Q(invites__section__in=section_ids) | Q(invites__unit__in=unit_ids))
    return qs.filter(q).distinct()


def supervisor_scope(acting):
    """(section ids, unit ids) whose invites a Supervisor sees, or None.
    A section head sees invites to the section and to its units; a unit head
    sees invites to the unit and to its whole section (that includes the
    unit's staff). View-only reach (an absent approver keeps it)."""
    from orgstructure.models import Unit

    lines = acting.active_role_assignments(viewing=True).filter(role=RoleAssignment.SUPERVISOR)
    if not lines.exists():
        return None
    sections, units = set(), set()
    for ra in lines:
        if ra.section_id:
            sections.add(ra.section_id)
            units |= set(Unit.objects.filter(section_id=ra.section_id).values_list("pk", flat=True))
        if ra.unit_id:
            units.add(ra.unit_id)
            sections.add(ra.unit.section_id)
    return sections, units


def may_view(acting, activity):
    return visible_qs(acting).filter(pk=activity.pk).exists()


def is_invited(employee, activity):
    if employee is None:
        return False
    return employee.pk in invitee_ids(activity)


def archive_cutoff(today=None):
    """Activities that ended before this date are hidden from the default
    lists (never deleted)."""
    return (today or timezone.localdate()) - timedelta(days=ARCHIVE_AFTER_DAYS)


def week_bounds(day):
    """Monday to Sunday of the week holding `day`."""
    monday = day - timedelta(days=day.weekday())
    return monday, monday + timedelta(days=6)


def repeat_dates(start, rule, until, limit=60):
    """Start dates for a repeat (E1), the first one included. Monthly keeps the
    same day of the month and skips a month without that day (e.g. the 31st).
    At most `limit` dates."""
    if not rule or not until:
        return [start]
    out, n = [], 0
    if rule == Activity.REPEAT_WEEKLY:
        d = start
        while d <= until and len(out) < limit:
            out.append(d)
            d += timedelta(days=7)
        return out
    y, m = start.year, start.month
    while len(out) < limit:
        try:
            d = date(y, m, start.day)
        except ValueError:
            d = None
        if d is not None:
            if d > until:
                break
            out.append(d)
        m += 1
        if m > 12:
            y, m = y + 1, 1
        n += 1
        if n > limit * 2:
            break
    return out


__all__ = ["ActivityInvite", "can_encode", "sees_all", "visible_qs", "may_view", "invitee_map",
           "invitee_ids", "is_invited", "repeat_dates", "week_bounds", "archive_cutoff"]
