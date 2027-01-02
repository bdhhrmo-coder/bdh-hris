"""
Homepage Stage 3b: role tabs (owner approved the plan 2026-12-12; homepage plan section 4 "Stage 3b",
decision H3 = A). They replace the plain "For my role" block of Stage 2 (decision H4).

Display only: nothing is stored and no rule changes. Every figure comes from the functions Home already uses
(homepage/kpis.py, CLAUDE.md 8B scope rules); charts reuse the dashboard's inline-SVG helpers.

A person gets one tab per role they hold (view-only OIC cover included, as in kpis.scope_for):
    ao_coh      Administrative Officer / Chief of Hospital (one shared tab)
    hr_admin    HR Administrator
    hr_proc     HR Processor (decision H3 = A: the HR reviews waiting for them only)
    supervisor  Supervisor, Unit Head, Chief Nurse (own sections/units only)
    sysadmin    System Administrator (accounts only; no leave, request or personal data)
Other people's leave type is shown only where HR already sees it (kpis.shows_leave_type).
"""

import math
from collections import Counter, OrderedDict

from django.utils import timezone
from django.utils.html import escape

from accounts.models import RoleAssignment as R
from leave.permissions import is_administrative_officer, is_chief_of_hospital

from . import kpis

TABS = OrderedDict([
    ("ao_coh", "AO / COH"),
    ("hr_admin", "HR Administrator"),
    ("hr_proc", "HR Processor"),
    ("supervisor", "My sections"),
    ("sysadmin", "System Administrator"),
])


def tabs_for(acting):
    """[(key, label)] of the tabs this person may open, in TABS order. Empty = no role tab at all."""
    if acting is None:
        return []
    have = {
        "ao_coh": is_administrative_officer(acting, True) or is_chief_of_hospital(acting, True),
        "hr_admin": acting.has_role(R.HR_ADMINISTRATOR, viewing=True),
        "hr_proc": acting.has_role(R.HR_PROCESSOR, viewing=True),
        "supervisor": acting.has_role(R.SUPERVISOR, viewing=True),
        "sysadmin": acting.has_role(R.SYSTEM_ADMINISTRATOR),
    }
    return [(k, label) for k, label in TABS.items() if have[k]]


# -- shared pieces -------------------------------------------------------------------------------------------

def _age_days(filed, today):
    return (today - timezone.localtime(filed).date()).days if filed else None


def pending_by_type(ids=None, only=None, today=None):
    """Pending requests per type with the oldest one's age, counted in the database (2 queries a type; no
    per-request work). Same requests as kpis.pending_applications()."""
    from django.db.models import Count, Min

    today = today or timezone.localdate()
    out = []
    for label, qs, field in kpis._pending_querysets():
        qs = kpis._only(kpis._in_scope(qs, field, ids), label, only)
        filed = "filed_at" if field == "employee_a_id" else "submitted_at"
        agg = qs.aggregate(n=Count("pk", distinct=True), oldest=Min(filed))
        if agg["n"]:
            out.append({"label": label, "count": agg["n"], "oldest_days": _age_days(agg["oldest"], today)})
    return sorted(out, key=lambda g: (-g["count"], g["label"]))


def headcount_by_section():
    """Active, not archived employees per section (a person in two sections counts in both), plus "No section"."""
    from employees.headcount import current_staff

    counts = Counter()
    for e in current_staff().prefetch_related("sections"):
        names = [s.display_name for s in e.sections.all()] or ["No section"]
        counts.update(names)
    return [{"label": n, "count": c} for n, c in sorted(counts.items(), key=lambda x: (-x[1], x[0]))]


def headcount_by_status():
    from django.db.models import Count

    from employees.headcount import current_staff
    from employees.models import Employee

    labels = dict(Employee.EMPLOYMENT_STATUS_CHOICES)
    qs = (current_staff()
          .values("employment_status").annotate(n=Count("pk")).order_by("employment_status"))
    return [{"label": labels.get(r["employment_status"], r["employment_status"] or "Not set"), "count": r["n"]}
            for r in qs]


def coverage_today(ids, today=None):
    """Supervisor tab: what each person in the area is doing today, by category only (never a leave type).
    Approved leave or CTO wins over the recorded shift. Only RECORDED schedules count (CLAUDE.md 8A).
    Returns ({shift code: count on duty}, {"Leave": n, "CTO": n, "Off duty": n, "Not scheduled": n})."""
    from schedules.models import DutySchedule, ScheduleCell

    today = today or timezone.localdate()
    away = {}
    for r in kpis.absent_today(today=today, ids=ids):
        away[r["employee"].pk] = "Leave" if "Leave" in r["what"] else "CTO"
    shifts = {}
    for c in ScheduleCell.objects.filter(row__employee_id__in=ids, date=today,
                                         row__schedule__status=DutySchedule.RECORDED).select_related("shift", "row"):
        shifts[c.row.employee_id] = c.shift
    on_duty = Counter()
    other = OrderedDict([("Leave", 0), ("CTO", 0), ("Off duty", 0), ("Not scheduled", 0)])
    order = {}
    for pk in ids:
        if pk in away:
            other[away[pk]] += 1
            continue
        shift = shifts.get(pk)
        if shift is None:
            other["Not scheduled"] += 1
        elif not shift.is_duty:
            other["Off duty"] += 1
        else:
            on_duty[shift.code] += 1
            order[shift.code] = (shift.sort_order, shift.code)
    rows = [{"label": code, "count": n} for code, n in sorted(on_duty.items(), key=lambda x: order[x[0]])]
    return rows, other


def hr_review_rows(acting, today=None, limit=5):
    """HR Processor tab (decision H3 = A): the requests waiting for this person in the queues they act on today,
    oldest first. Same rules as the queues (each module's visible_*_for). Group batches and date changes are
    counted in waiting_for_me but have no single filing date, so they are not in this oldest-first list."""
    from attendance.permissions import visible_correction_requests_for
    from cto.permissions import visible_cto_applications_for
    from exchange.permissions import visible_exchange_requests_for
    from leave.permissions import visible_applications_for
    from official_requests.permissions import visible_requests_for

    today = today or timezone.localdate()
    sources = [
        ("Leave", visible_applications_for(acting), "submitted_at", "leave:leave_queue"),
        ("CTO", visible_cto_applications_for(acting), "submitted_at", "cto:cto_queue"),
        ("Exchange of Duty", visible_exchange_requests_for(acting), "filed_at", "exchange:exchange_queue"),
        ("Attendance correction", visible_correction_requests_for(acting), "submitted_at",
         "attendance:correction_queue"),
        ("Official Business/Errand/OT", visible_requests_for(acting), "submitted_at",
         "official_requests:request_queue"),
    ]
    rows = []
    for label, qs, field, url_name in sources:
        for obj in qs.order_by(field)[:limit]:
            filed = getattr(obj, field)
            emp = getattr(obj, "employee", None) or getattr(obj, "employee_a", None)
            rows.append({"type": label, "employee": emp, "filed": filed, "age": _age_days(filed, today),
                         "url_name": url_name})
    rows.sort(key=lambda r: (r["filed"] is None, r["filed"]))
    return rows[:limit]


def _role_tag(emp):
    """Short tag for the filer's highest approving role (HR Admin console B, 2026-12-15): COH, AO, SUPV or EMP."""
    if emp is None:
        return "EMP"
    for role, tag in ((R.CHIEF_OF_HOSPITAL, "COH"), (R.ADMINISTRATIVE_OFFICER, "AO"), (R.SUPERVISOR, "SUPV")):
        if emp.has_role(role):
            return tag
    return "EMP"


def urgent_rows(today=None, limit=8):
    """HR Administrator tab (HR Admin console B, owner choice 2026-12-15): the requests waiting longest anywhere in
    the hospital, oldest first, with the office each one waits at. Same requests as kpis.pending_rows(), but the
    stage (accounts.stage, ~35 queries a request) is worked out only for the `limit` rows shown."""
    from accounts.stage import stage_label

    today = today or timezone.localdate()
    picked = []
    for label, qs, field in kpis._pending_querysets():
        filed_field = "filed_at" if field == "employee_a_id" else "submitted_at"
        for obj in qs.exclude(**{f"{filed_field}__isnull": True}).order_by(filed_field)[:limit]:
            picked.append((getattr(obj, filed_field), label, obj))
    picked.sort(key=lambda x: x[0])
    rows = []
    for filed, label, obj in picked[:limit]:
        emp = getattr(obj, "employee", None) or getattr(obj, "employee_a", None)
        age = _age_days(filed, today)
        rows.append({"type": label, "employee": emp, "tag": _role_tag(emp),
                     "sections": ", ".join(s.display_name for s in emp.sections.all()) if emp else "",
                     "stage": stage_label(obj), "age": age,
                     "level": "late" if age is not None and age >= 5 else "soon" if age is not None and age >= 3
                     else ""})
    return rows


# -- chart --------------------------------------------------------------------------------------------------

def bar_chart(rows, title, empty_message="Nothing to show", width=340, left=135, chars=20, limit=10):
    """Horizontal count bars, one per row ({label, count}), at most `limit` rows (the rest summed as "Others").
    `left` = room for the labels, cut after `chars` letters (the full name stays in the tooltip).
    Inline SVG drawn with the dashboard's helpers (same palette, same CSS animation, nothing from outside)."""
    from dashboard.charts import NAVY, _empty, _nice_max, _svg

    rows = [r for r in rows if r["count"]]
    if len(rows) > limit:
        rows = rows[:limit - 1] + [{"label": "Others", "count": sum(r["count"] for r in rows[limit - 1:])}]
    top, row_h = 30, 26
    height = top + max(len(rows), 1) * row_h + 30
    if not rows:
        return _empty(width, 90, title, empty_message, "chart-bars-h")
    step = math.ceil(_nice_max(max(r["count"] for r in rows)) / 4)  # whole-number ticks: counts are people
    vmax = step * 4
    plot_w = width - left - 40
    scale = plot_w / vmax
    out = []
    for tick in range(0, 5):
        v = step * tick
        x = left + v * scale
        out.append(f'<line class="chart-grid" x1="{x:.1f}" y1="{top - 4}" x2="{x:.1f}" y2="{height - 26}"/>'
                   f'<text class="chart-axis" x="{x:.1f}" y="{height - 10}" text-anchor="middle">{v}</text>')
    for i, r in enumerate(rows):
        y = top + i * row_h
        label = r["label"] if len(r["label"]) <= chars else r["label"][:chars - 1] + "…"
        w = max(r["count"] * scale, 2)
        out.append(
            f'<text class="chart-label" x="{left - 8}" y="{y + 17}" text-anchor="end">{escape(label)}</text>'
            f'<rect class="bar bar-h" style="--i:{i}" x="{left}" y="{y + 5}" width="{w:.1f}" height="{row_h - 10}" '
            f'rx="2" fill="{NAVY}"><title>{escape(r["label"])}: {r["count"]}</title></rect>'
            f'<text class="chart-value" style="--i:{i}" x="{left + w + 6:.1f}" y="{y + 17}">{r["count"]}</text>'
        )
    return _svg(width, height, title, "".join(out), "chart-bars-h")



def accounts_summary(limit=5):
    """System Administrator tab: accounts only. No leave, request or personal data (only usernames and dates).
    "Locked" accounts are not shown: the login lockout lives in the server's memory cache and cannot be listed.
    The last Audit Log events are not shown either: the Audit Log reads every module's records on each load and
    its rows carry request details; the tab links to it instead."""
    from django.contrib.auth.models import User
    from django.db.models import Count

    labels = dict(R.ROLE_CHOICES)
    per_role = (R.objects.filter(R.in_force_q(), employee__user__is_active=True)
                .values("role").annotate(n=Count("employee", distinct=True)).order_by("role"))
    return {
        "users_active": User.objects.filter(is_active=True).count(),
        "users_inactive": User.objects.filter(is_active=False).count(),
        "never_signed_in": User.objects.filter(is_active=True, last_login__isnull=True).count(),
        "per_role": [{"label": labels.get(r["role"], r["role"]), "count": r["n"]} for r in per_role],
        "recent_logins": list(User.objects.filter(last_login__isnull=False).order_by("-last_login")
                              .values("username", "last_login")[:limit]),
    }
