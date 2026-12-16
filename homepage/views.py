from datetime import timedelta

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.contrib.staticfiles import finders
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import render
from django.template.loader import render_to_string
from django.utils import timezone

from employees.permissions import can_list_employees, get_acting_employee

from . import calendar, kpis, role_tabs


def watermark_url():
    """The homepage watermark (owner decision 2026-10-09: homepage only).
    Blank setting or a missing file = no watermark."""
    from django.templatetags.static import static

    path = getattr(settings, "HOME_WATERMARK_IMAGE", "")
    return static(path) if path and finders.find(path) else ""


def _context(request):
    acting = get_acting_employee(request.user)
    scope = kpis.scope_for(acting)
    return acting, scope, kpis.scoped_employee_ids(acting, scope), kpis.shows_leave_type(acting)


def _request_filter(request, acting, scope, ids):
    """(ids, only) for the PENDING-REQUEST lists (owner decisions 2026-11-03,
    dry-run item 4): everyone for the HR Administrator, AO and COH; for HR
    Processors the requests they are involved in; for Supervisors those plus
    every pending request of their own units/sections; their own for
    everyone else."""
    if scope == "self":
        return ids, None
    if kpis.sees_all_requests(acting):
        return None, None
    only = kpis.involved_requests(acting, request.user)
    if acting.has_role("SUPERVISOR", viewing=True):
        kpis.add_area_requests(only, kpis.scoped_employee_ids(acting, "sections"))
    return None, only


def _pending_lc_rows(request, acting, scope, ids, with_type):
    req_ids, only = _request_filter(request, acting, scope, ids)
    return kpis.pending_leave_cto(ids=req_ids, with_type=with_type, only=only)


@login_required
def home(request):
    """Homepage plan Stage 2 (owner, 2026-12-06; Image 3): banner, quick actions, My HR Summary, Announcements |
    My Pending Actions, then the person's own items; the right column holds the profile card and This week.
    HR, AO, COH and Supervisors keep their scoped figures in a "For my role" block (decision H4), loaded after
    the page shows. Every figure comes from the functions that drew the old cards."""
    acting, scope, ids, with_type = _context(request)
    waiting = kpis.waiting_for_me_once(request, acting, request.user)
    returned = kpis.returned_to_me(acting, request.user)
    ctx = {
        "scope": scope,
        "as_of": timezone.localtime(),
        "watermark_url": watermark_url(),
        "banner_url": _banner_url(),
        "waiting": waiting,
        "returned": returned,
        "returned_total": sum(n for _, n, _ in returned),
        "my_pending": kpis.my_pending_count(acting),
    }
    ctx["pending_total"] = sum(n for _, n, _ in waiting) + ctx["returned_total"]
    ctx.update(_role_cards(acting, scope))
    ctx["pending_total"] += len(ctx["performance_todo"])
    ctx.update(_summary(acting))
    # Stage 3a: Scheduled Activities (under the calendar, which loads after the page) and the Duty Schedule card.
    ctx["scheduled"] = calendar.scheduled_activities(acting)
    ctx["duty_week"] = calendar.my_duty_week(acting)
    ctx["announcements"] = _latest_announcements(acting)
    ctx["role_tabs"] = role_tabs.tabs_for(acting)  # Stage 3b
    from joborders.availability import in_use as jo_in_use
    if jo_in_use():  # Job Orders (2026-12-08): overdue work, for the AO and the COH's information
        from joborders.views import overdue_for
        ctx["jo_overdue"] = len(overdue_for(acting)) if acting is not None else 0
    if scope == "self":
        ctx["my_upcoming"] = kpis.my_upcoming_leave_cto(acting)  # decision H6
    # Welcome overlay (owner 2026-12-10): set at the first login of the day, shown once, first name only.
    if request.session.pop("kg_welcome", False):
        ctx["show_welcome"] = True
        employee = getattr(request.user, "employee", None)
        ctx["first_name"] = (employee.first_name if employee else request.user.first_name) or ""
    return render(request, "homepage/home.html", ctx)


@login_required
def role_tab(request, key):
    """Homepage Stage 3b (owner approved 2026-12-12): one role tab, loaded by HTMX only when it is opened. Replaces
    the Stage 2 "For my role" block (decision H4). A tab the person does not hold answers 403. Same scope rules as
    before (CLAUDE.md 8B); only HR sees other people's leave type."""
    acting, scope, ids, with_type = _context(request)
    if key not in dict(role_tabs.tabs_for(acting)):
        raise PermissionDenied("This tab is not part of your role.")
    today = timezone.localdate()
    ctx = {"key": key, "as_of": timezone.localtime(), "can_list_employees": can_list_employees(acting)}
    if key == "supervisor":
        area = kpis.scoped_employee_ids(acting, "sections")
        only = kpis.add_area_requests(kpis.involved_requests(acting, request.user), area)
        on_duty, other = role_tabs.coverage_today(area, today)
        pending = dict(kpis.pending_applications(only=only))
        ctx.update({
            "area_size": len(area), "absent_count": len(kpis.absent_today(ids=area)),
            "pending_lc_count": pending["Leave"] + pending["CTO"],  # same requests as kpis.pending_leave_cto
            "pending_apps_total": sum(pending.values()),
            "on_duty_total": sum(r["count"] for r in on_duty), "other": other,
            "chart": role_tabs.bar_chart(on_duty, "On duty today by shift",
                                         "No one is on duty today on a recorded schedule"),
            # The month lists follow the person's Home scope; a Supervisor who is also HR/AO/COH has them there.
            "show_month": scope == "sections", "scope": "sections",
        })
    elif key == "hr_proc":
        waiting = kpis.waiting_for_me_once(request, acting, request.user)
        ctx.update({
            "waiting": waiting, "waiting_total": sum(n for _, n, _ in waiting),
            "oldest": role_tabs.hr_review_rows(acting, today),
            "chart": role_tabs.bar_chart([{"label": label, "count": n} for label, n, _ in waiting],
                                         "Waiting for my review, by type", "Nothing is waiting for you"),
            # Owner 2026-12-12: Absent today, Headcount and the month lists back on the HR Processor tab (whole
            # hospital, with the leave type, as before Stage 3b). Pending = only the requests they handle (8B).
            "absent_count": len(kpis.absent_today()), "headcount": kpis.headcount(),
            "show_month": True, "scope": "all",
        })
        only = kpis.involved_requests(acting, request.user)
        counts = dict(kpis.pending_applications(only=only))
        ctx.update({"pending_lc_count": counts["Leave"] + counts["CTO"],
                    "pending_apps_total": sum(counts.values()), "pending_involved_only": True})
    elif key in ("hr_admin", "ao_coh"):
        # By type, counted in the database. "By stage" was planned for the AO and COH, but working out each
        # request's stage costs about 35 queries a request; the Pending applications page (one click) shows it.
        by = role_tabs.pending_by_type(today=today)
        counts = dict(kpis.pending_applications())
        ctx.update({
            "absent_count": len(kpis.absent_today()), "pending_lc_count": counts["Leave"] + counts["CTO"],
            "pending_apps_total": sum(counts.values()), "headcount": kpis.headcount(), "pending_by": by,
            "chart": role_tabs.bar_chart(by, "Pending requests by type", "No pending requests"),
            "show_month": True, "scope": "all",
        })
        if key == "hr_admin":
            ctx["urgent"] = role_tabs.urgent_rows(today)
            ctx["by_status"] = role_tabs.headcount_by_status()
            ctx["chart2"] = role_tabs.bar_chart(role_tabs.headcount_by_section(), "Headcount by section",
                                                "No active employees")
        else:
            waiting = kpis.waiting_for_me_once(request, acting, request.user)
            ctx.update({"waiting": waiting, "waiting_total": sum(n for _, n, _ in waiting)})
    else:  # sysadmin
        ctx.update(role_tabs.accounts_summary())
    if ctx.get("show_month"):
        # HR sees the leave type in the month lists (8B); the AO and COH see "Leave" only.
        ctx.update(_month_context(today, today, None if ctx["scope"] == "all" else ids, with_type))
    return _fragment(f"homepage/_tab_{key}.html", ctx)


def _month_context(month, today, ids, with_type):
    """fix-r3 item 5: the month lists for any month (same scope and fields as "this month")."""
    first = month.replace(day=1)
    prev = (first - timedelta(days=1)).replace(day=1)
    nxt = (first + timedelta(days=32)).replace(day=1)
    return {"month_leave": kpis.on_leave_this_month(today=first, ids=ids, with_type=with_type),
            "month_cto": kpis.on_cto_this_month(today=first, ids=ids),
            "month_title": f"{first:%B %Y}", "prev": f"{prev:%Y-%m}", "next": f"{nxt:%Y-%m}",
            "is_this_month": (first.year, first.month) == (today.year, today.month)}


@login_required
def month_lists(request):
    """fix-r3 item 5 (owner, 2026-12-07, Option A): "On leave" / "On CTO" for another month (?month=YYYY-MM).
    Same people as the role block (HR, AO, COH and Supervisors, each in their own scope); approved only."""
    from datetime import datetime

    acting, scope, ids, with_type = _context(request)
    if scope == "self":
        raise PermissionDenied("Only HR, the AO, the COH and Supervisors see these lists.")
    today = timezone.localdate()
    try:
        month = datetime.strptime(request.GET.get("month", ""), "%Y-%m").date()
        if not 2000 <= month.year <= 2100:
            raise ValueError
    except ValueError:
        month = today
    return _fragment("homepage/_month_lists.html", {"scope": scope, **_month_context(month, today, ids, with_type)})


@login_required
def my_requests_block(request):
    """Stage 2 extra: the person's own latest requests with the office each one waits at (decision H5: no
    Reference column). Loaded by HTMX after the page shows. Own records only."""
    from .my_requests import my_recent_requests

    acting = get_acting_employee(request.user)
    if acting is None:
        raise PermissionDenied("My Requests lists an employee's own requests.")
    return _fragment("homepage/_my_requests.html", {"rows": my_recent_requests(acting, request.user)})


@login_required
def calendar_block(request):
    """Stage 3a: the month calendar (activities and trips the person may see, plus their own approved leave and
    CTO). ?month=YYYY-MM moves between months; loaded and swapped by HTMX."""
    from datetime import datetime

    acting = get_acting_employee(request.user)
    today = timezone.localdate()
    try:
        month = datetime.strptime(request.GET.get("month", ""), "%Y-%m").date()
        if not 2000 <= month.year <= 2100:
            raise ValueError
    except ValueError:
        month = today
    return _fragment("homepage/_calendar.html", calendar.month_grid(acting, month.year, month.month, today))


def _fragment(template, context):
    """An HTMX fragment: no page-wide context processors are run (they belong to the full page)."""
    return HttpResponse(render_to_string(template, context))


def _banner_url():
    from django.templatetags.static import static

    path = getattr(settings, "HOME_BANNER_IMAGE", "images/home-banner.jpg")
    return static(path) if path and finders.find(path) else ""


def _summary(acting):
    """My HR Summary: leave credits (Regular VL and SL; COSP their COSP Leave) and CTO (days; not for the COH),
    straight from the balance cards the Apply for leave page uses (leave/balance_cards.py)."""
    if acting is None:
        return {"leave_tiles": [], "cto_tile": None}
    from leave.balance_cards import balance_cards

    cards = {c["key"]: c for c in balance_cards(acting)}
    wanted = ["COSP_LEAVE"] if acting.employment_status == "COSP" else ["VL", "SL"]
    short = {"VL": "VL", "SL": "SL", "COSP_LEAVE": "COSP Leave"}
    return {"leave_tiles": [dict(cards[k], short=short[k]) for k in wanted if k in cards],
            "cto_tile": cards.get("CTO")}


def _latest_announcements(acting, limit=3):
    from datetime import timedelta

    try:
        from announcements import services
        from announcements.models import Announcement
    except ImportError:
        return []
    services.archive_expired()
    rows = list(Announcement.visible_to(acting)[:limit])
    week_ago = timezone.now() - timedelta(days=7)
    for a in rows:
        a.is_new = bool(a.published_at and a.published_at >= week_ago)
    return rows


def _role_cards(acting, scope):
    """Which Home cards this person gets (Batch 6, owner-approved arrangement,
    max 5, actions first). Only existing data; the KPI rules are unchanged.
      HR / AO / COH ("all"):  Waiting for my action, Absent today, Pending applications, Headcount
      Supervisor ("sections"): Waiting for my action, Absent today, Pending requests I handle
      Everyone else ("self"):  [Waiting - ICTU] / [User accounts - System Administrator],
                               My pending requests, Absent today (number), My balances, My schedule this week
    """
    from accounts.models import RoleAssignment
    from employees.context_processors import _APPROVAL_ROLES

    is_ictu = acting is not None and acting.has_role(RoleAssignment.ICTU_STAFF)
    can_act = acting is not None and (is_ictu or any(acting.has_role(r) for r in _APPROVAL_ROLES))
    personal = scope == "self"
    # Stage 3b: the System Administrator's "User accounts and roles" link moved into its role tab.
    ctx = {"show_waiting": can_act, "show_headcount": scope == "all", "show_personal": personal}
    from performance.availability import in_use as pm_in_use
    from performance.home import todo

    ctx["performance_todo"] = todo(acting) if pm_in_use() else []
    return ctx


def _names_allowed(scope):
    if scope == "self":
        raise PermissionDenied("Only HR, the AO, the COH and Supervisors can see who is absent or pending.")


@login_required
def absent_list(request):
    acting, scope, ids, with_type = _context(request)
    _names_allowed(scope)
    return render(request, "homepage/person_list.html", {
        "title": "Absent today", "rows": kpis.absent_today(ids=ids, with_type=with_type), "scope": scope,
        "as_of": timezone.localtime(), "show_status": False,
        "note": "Approved or recorded leave, or approved CTO, covering today. Official Business, Official Time "
                "and Travel are not absences.",
    })


@login_required
def pending_leave_list(request):
    acting, scope, ids, with_type = _context(request)
    _names_allowed(scope)
    return render(request, "homepage/person_list.html", {
        "title": "Pending leave and CTO",
        "rows": _pending_lc_rows(request, acting, scope, ids, with_type),
        "scope": scope, "as_of": timezone.localtime(), "show_status": True,
        "note": "Filed but not yet approved or recorded. These are NOT counted as absent.",
    })


@login_required
def pending_applications_list(request):
    acting, scope, ids, with_type = _context(request)
    return render(request, "homepage/pending_list.html", {
        "rows": kpis.pending_rows(*_request_filter(request, acting, scope, ids)), "scope": scope,
        "as_of": timezone.localtime(), "involved_only": scope != "self" and not kpis.sees_all_requests(acting),
    })
