"""Homepage Stage 3a (owner plan 2026-12-06; Option A, 2026-12-06): the month calendar with Scheduled Activities
and the Duty Schedule card.

Display only. Activities and trips come from the Activities module with its own visibility rules
(activities.views._entries: rules.visible_qs + feeds.trips), unchanged. The person's own approved leave and CTO
are read with the same rules as balances (LeaveApplication.counted_q; approved standalone CTO). Duty shifts come
from RECORDED schedules only (staff see a schedule once HR records it, CLAUDE.md 8A). Nothing is stored.
"""

import calendar as pycal
from datetime import date, timedelta

from django.db.models import Q
from django.utils import timezone

from activities import rules as activity_rules


def _activity_entries(acting, first, last):
    from activities.views import _entries

    return [e for e in _entries(acting, first, last) if not e.get("cancelled")]


def own_leave_cto(acting, first, last):
    """[(start, end, "Leave" | "CTO")] of the person's own approved leave and CTO overlapping [first, last]."""
    from cto.models import CTOUsageApplication as CU
    from leave.models import LeaveApplication as LA

    if acting is None:
        return []
    out = [(a.start_date, a.end_date, "Leave") for a in LA.objects.filter(
        LA.counted_q(), employee=acting, start_date__lte=last, end_date__gte=first).only("start_date", "end_date")]
    out += [(c.start_date, c.end_date, "CTO") for c in CU.standalone().filter(
        employee=acting, status=CU.APPROVED, start_date__lte=last, end_date__gte=first).only("start_date", "end_date")]
    return out


def _days(first, last):
    d = first
    while d <= last:
        yield d
        d += timedelta(days=1)


def month_grid(acting, year, month, today=None):
    """Weeks (Monday to Sunday) of one month, each day with what falls on it."""
    today = today or timezone.localdate()
    month_first = date(year, month, 1)
    month_last = month_first.replace(day=pycal.monthrange(year, month)[1])
    first, _ = activity_rules.week_bounds(month_first)
    _, last = activity_rules.week_bounds(month_last)

    activities = {d: 0 for d in _days(first, last)}
    for e in _activity_entries(acting, first, last):
        for d in _days(max(e["start_date"], first), min(e["end_date"], last)):
            activities[d] += 1
    mine = {}
    for start, end, kind in own_leave_cto(acting, first, last):
        for d in _days(max(start, first), min(end, last)):
            mine.setdefault(d, set()).add(kind)

    weeks = []
    for w in range((last - first).days // 7 + 1):
        week = []
        for i in range(7):
            d = first + timedelta(days=w * 7 + i)
            n, kinds = activities[d], sorted(mine.get(d, ()))
            said = []
            if n:
                said.append(f"{n} activit{'y' if n == 1 else 'ies'} or travel")
            if kinds:
                said.append("your " + " and ".join(k if k == "CTO" else "leave" for k in kinds))
            week.append({"date": d, "in_month": d.month == month, "is_today": d == today,
                         "activities": n, "mine": kinds,
                         "label": f"{d:%B} {d.day}" + (": " + "; ".join(said) if said else "")})
        weeks.append(week)
    prev_first = (month_first - timedelta(days=1)).replace(day=1)
    next_first = month_last + timedelta(days=1)
    return {"title": f"{month_first:%B %Y}", "weeks": weeks, "month_first": month_first,
            "prev": f"{prev_first:%Y-%m}", "next": f"{next_first:%Y-%m}",
            "is_this_month": (year, month) == (today.year, today.month),
            "weekdays": ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]}


def scheduled_activities(acting, today=None, days=14, limit=5):
    """Scheduled Activities under the calendar: what the person may see from today on (next `days` days),
    activities and approved trips, not cancelled."""
    today = today or timezone.localdate()
    if acting is None:
        return []
    return _activity_entries(acting, today, today + timedelta(days=days - 1))[:limit]


def my_duty_week(acting, today=None):
    """The next 7 days of the person's RECORDED duty schedule, each day with its shift and any approved leave,
    CTO or exchange of duty on it. Empty list = no recorded schedule covers these days (decision H8: the card
    then says "No duty schedule for this week")."""
    from exchange.models import DutyExchangeRequest as EX
    from schedules.models import DutySchedule, ScheduleCell

    today = today or timezone.localdate()
    if acting is None:
        return []
    last = today + timedelta(days=6)
    cells = {c.date: c for c in ScheduleCell.objects.filter(
        row__employee=acting, date__gte=today, date__lte=last,
        row__schedule__status=DutySchedule.RECORDED).select_related("shift")}
    if not cells:
        return []
    marks = {}
    for start, end, kind in own_leave_cto(acting, today, last):
        for d in _days(max(start, today), min(end, last)):
            marks.setdefault(d, set()).add(kind)
    mine = Q(employee_a=acting) | Q(employee_b=acting)
    in_range = Q(date_a__gte=today, date_a__lte=last) | Q(date_b__gte=today, date_b__lte=last)
    for x in EX.objects.filter(mine, in_range, status=EX.APPROVED).only("date_a", "date_b"):
        for d in (x.date_a, x.date_b):
            if today <= d <= last:
                marks.setdefault(d, set()).add("Exchange")
    rows = []
    for d in _days(today, last):
        c = cells.get(d)
        shift = c.shift if c and c.shift_id else None
        if shift is None:
            code, times, kind = "", "", "none"
        elif not shift.is_duty:
            code, times, kind = shift.code, "", "off"
        else:
            code, kind = shift.code, "duty"
            times = (f"{shift.start_time:%I:%M %p}".lstrip("0") + " – " + f"{shift.end_time:%I:%M %p}".lstrip("0")
                     if shift.start_time and shift.end_time else "")
        rows.append({"date": d, "is_today": d == today, "code": code, "times": times, "kind": kind,
                     "marks": sorted(marks.get(d, ()))})
    return rows
