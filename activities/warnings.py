"""
Warnings for an activity (plan §6 and §14, owner decisions E3/E4). Worked out
each time they are shown, never stored, and never a block: HR may still save.

Per invitee, by CATEGORY only (no leave type, no reason):
  LEAVE  - approved leave or approved CTO on those dates (pending gives none)
  DUTY   - a duty shift on a submitted/approved duty schedule (F50) that
           overlaps the activity's hours (an overnight shift counts on the
           next morning too)
  OTHER  - invited to another scheduled activity at the same time
And for the activity itself:
  VENUE  - another scheduled activity at the same LISTED venue and time
           ("Other" typed venues are not checked, E3)

Who sees them: HR, the AO and the COH see everyone's; a Supervisor sees
their own staff's; an invitee sees only their own (E4: invitees never see
other people's warnings).
"""

from datetime import datetime, time, timedelta

from .models import Activity

LEAVE, DUTY, OTHER = "LEAVE", "DUTY", "OTHER"
LABELS = {LEAVE: "On approved leave or CTO", DUTY: "On duty (duty schedule)", OTHER: "In another activity"}


def window(a):
    """(start, end) datetimes. A whole-day activity covers the full days."""
    start = datetime.combine(a.start_date, a.start_time or time(0, 0))
    if a.end_time:
        end = datetime.combine(a.end_date, a.end_time)
    elif a.start_time and a.end_date == a.start_date:
        end = start + timedelta(hours=1)  # a start with no end: treat as one hour
    else:
        end = datetime.combine(a.end_date + timedelta(days=1), time(0, 0))
    return start, end


def _overlap(w1, w2):
    return w1[0] < w2[1] and w2[0] < w1[1]


def _leave_ids(employee_ids, a):
    from cto.models import CTOUsageApplication as U
    from leave.models import LeaveApplication as L

    ids = set(L.objects.filter(L.counted_q(), employee_id__in=employee_ids, start_date__isnull=False,
                               start_date__lte=a.end_date, end_date__gte=a.start_date)
              .values_list("employee_id", flat=True))
    ids |= set(U.standalone().filter(status=U.APPROVED, employee_id__in=employee_ids, start_date__lte=a.end_date,
                                     end_date__gte=a.start_date).values_list("employee_id", flat=True))
    return ids


def _shift_window(cell):
    s = cell.shift
    if s.start_time is None or s.end_time is None:
        return datetime.combine(cell.date, time(0, 0)), datetime.combine(cell.date + timedelta(days=1), time(0, 0))
    start = datetime.combine(cell.date, s.start_time)
    end_day = cell.date + timedelta(days=1) if s.end_time <= s.start_time else cell.date
    return start, datetime.combine(end_day, s.end_time)


def _duty_ids(employee_ids, a):
    from schedules.models import DutySchedule, ScheduleCell

    w = window(a)
    cells = (ScheduleCell.objects.filter(row__employee_id__in=employee_ids, shift__is_duty=True,
                                         date__gte=a.start_date - timedelta(days=1), date__lte=a.end_date)
             .exclude(row__schedule__status=DutySchedule.DRAFT).select_related("shift", "row"))
    return {c.row.employee_id for c in cells if _overlap(_shift_window(c), w)}


def _other_activity_ids(employee_ids, a):
    from . import rules

    w = window(a)
    out = set()
    for other in Activity.objects.filter(Activity.overlapping_q(a.start_date, a.end_date),
                                         status=Activity.ACTIVE).exclude(pk=a.pk):
        if _overlap(window(other), w):
            out |= rules.invitee_ids(other) & set(employee_ids)
    return out


def venue_clashes(a):
    """Other scheduled activities at the same listed venue and time."""
    if not a.venue_id or a.is_cancelled:
        return []
    w = window(a)
    return [o for o in Activity.objects.filter(Activity.overlapping_q(a.start_date, a.end_date),
                                               venue_id=a.venue_id, status=Activity.ACTIVE).exclude(pk=a.pk)
            if _overlap(window(o), w)]


def person_warnings(a, employee_ids):
    """{employee_id: [category, ...]} for the given invitees (only those with
    at least one warning)."""
    if a.is_cancelled or not employee_ids:
        return {}
    employee_ids = set(employee_ids)
    found = {LEAVE: _leave_ids(employee_ids, a), DUTY: _duty_ids(employee_ids, a),
             OTHER: _other_activity_ids(employee_ids, a)}
    out = {}
    for cat in (LEAVE, DUTY, OTHER):
        for pk in found[cat]:
            out.setdefault(pk, []).append(cat)
    return out


def visible_warning_ids(acting, invitee_ids):
    """Which invitees' warnings this person may see (E4)."""
    from . import rules

    if acting is None:
        return set()
    if rules.sees_all(acting):
        return set(invitee_ids)
    mine = set(rules.supervised_ids(acting)) & set(invitee_ids)
    if acting.pk in invitee_ids:
        mine.add(acting.pk)
    return mine
