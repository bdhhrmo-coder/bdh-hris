"""
Executive Dashboard v2 pages (owner decision 2026-12-11, full brief).

Shown only when settings.DASHBOARD_V2 is on; with it off every URL here
answers 404 and /dashboard/ is today's page. Every figure comes from
dashboard.measures; views only pick filters, call measures and log use.
"""

from datetime import date, timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from employees.models import Employee
from orgstructure.models import Section, Unit

from . import access_log, attention, charts, processing, snapshots, store
from .exports import _xlsx_response
from .measures import DOMAIN_LABELS, DOMAINS, REGISTRY, STATUS_LABELS, Ctx, by_domain
from .measures.base import ACT, NO_DATA, ON, WATCH, months_ago
from .measures.operations import aging_table, step_medians
from .models import AccessLog, ActionItem, ActionNote, MinimumStaffing, SectionGroup, SnapshotMonth
from .period import resolve_period
from .permissions import (can_edit_settings, can_manage_actions, can_view_v2, get_acting_employee,
                          is_administrative_officer, is_chief_of_hospital)

STATUS_CLASS = {ON: "st-on", WATCH: "st-watch", ACT: "st-act", NO_DATA: "st-nodata", "NO_TARGET": "st-none"}
OVERVIEW_MEASURES = ["WF-01", "AT-01", "OP-02", "OP-05", "AT-02", "WF-08", "OP-03", "OP-07"]
GROUPS = dict(SectionGroup.GROUPS)


# -- helpers ---------------------------------------------------------------------

def _guard(request):
    if not getattr(settings, "DASHBOARD_V2", False):
        raise Http404
    acting = get_acting_employee(request.user)
    if not can_view_v2(acting):
        raise PermissionDenied("The dashboard is available to HR, the AO and the COH.")
    return acting


def _ctx(request):
    """Filters from a fixed list; anything else is ignored."""
    start, end, label = resolve_period(request.GET)
    section = None
    sid = request.GET.get("section", "")
    if sid.isdigit():
        section = Section.objects.filter(pk=int(sid)).first()
    group = request.GET.get("group", "")
    if group not in GROUPS:
        group = ""
    period = request.GET.get("period", "month")
    period = period if period in ("month", "quarter", "year") else "month"
    return Ctx(start, end, label, section, group, period=period)


def _filters(request, ctx):
    return {"sections": Section.objects.filter(is_active=True).order_by("name"), "selected_section": ctx.section,
            "groups": SectionGroup.GROUPS, "selected_group": ctx.group, "get_params": request.GET,
            "query": request.GET.urlencode(), "period_label": ctx.label,
            "as_of": timezone.localtime(), "biometric_latest": _biometric_latest()}


def _biometric_latest():
    from attendance.models import AttendanceRecord

    return AttendanceRecord.objects.filter(source=AttendanceRecord.SOURCE_BIOMETRIC).order_by("-date").values_list(
        "date", flat=True).first()


def _log(request, kind, page, detail=""):
    access_log.write(request.user, kind, page, detail)


def _fmt(v, unit=""):
    if v is None:
        return "—"
    if isinstance(v, (int, Decimal, float)):
        d = Decimal(str(v))
        text = f"{d:,.1f}" if d != d.to_integral() else f"{d:,.0f}"
    else:
        text = str(v)
    return f"{text}%" if unit == "%" else text


def _delta(m, cur, prev):
    if cur is None or prev is None:
        return None
    try:
        d = Decimal(str(cur)) - Decimal(str(prev))
    except Exception:  # noqa: BLE001
        return None
    if d == 0:
        return "same as previous period"
    sign = "+" if d > 0 else "−"
    unit = " pts" if m.unit == "%" else ""
    return f"{sign}{_fmt(abs(d))}{unit} vs previous period"


def card(m, ctx, prev=None):
    res, status, target = m.run(ctx)
    pres = m.run(prev)[0] if (prev is not None and not m.needs) else None
    return {"m": m, "res": res, "status": status, "status_label": STATUS_LABELS[status],
            "status_class": STATUS_CLASS[status], "value": _fmt(res.value, m.unit),
            "target": (_fmt(target, m.unit) if target is not None and not m.problem_level else None),
            "delta": _delta(m, res.value, pres.value if pres else None),
            "breakdown": [(k, _fmt(v) if isinstance(v, (int, Decimal)) else v) for k, v in res.breakdown]}


def _prev(ctx):
    prev = ctx.previous()
    if ctx.period != "year":
        prev.cache["tracks"] = ctx.tracks()
    return prev


def _bars(rows, title, xlabel="", ylabel="Requests"):
    """Bar chart sized for a half-width card (narrow canvas keeps the labels readable)."""
    return charts.count_bar_chart([{"label": k, "count": int(v) if v == int(v) else float(v)} for k, v in rows], title, xlabel,
                                  ylabel=ylabel, width=460)


def _items_for(ctx):
    qs = ActionItem.objects.filter(status__in=ActionItem.LIVE)
    ids = ctx.section_ids()
    if ids is not None:
        qs = qs.filter(Q(section_id__in=ids) | Q(section__isnull=True))
    return qs.select_related("owner", "section")


# -- pages -----------------------------------------------------------------------

@login_required
def overview(request):
    _guard(request)
    ctx = _ctx(request)
    prev = _prev(ctx)
    attention.sync(Ctx(ctx.start, ctx.end, ctx.label, period=ctx.period))
    cards = [card(REGISTRY[k], ctx, prev) for k in OVERVIEW_MEASURES]
    items = list(_items_for(ctx))
    severity = {ActionItem.ACT: 0, ActionItem.WATCH: 1}
    items.sort(key=lambda i: (severity.get(i.severity, 2), i.first_seen))
    op02 = REGISTRY["OP-02"].run(ctx)[0]
    domains = []
    for code, label in DOMAINS:
        ms = [m for m in by_domain(code) if m.card]
        sts = [m.run(ctx)[1] for m in ms]
        domains.append({"code": code, "label": label, "act": sts.count(ACT), "watch": sts.count(WATCH),
                        "on": sts.count(ON), "nodata": sts.count(NO_DATA), "total": len(ms)})
    _log(request, AccessLog.VIEW, "Overview", access_log.filters_text(request.GET))
    return render(request, "dashboard/v2/overview.html", {
        **_filters(request, ctx), "cards": cards, "domains": domains, "top_items": items[:6],
        "act_count": sum(1 for i in items if i.severity == ActionItem.ACT), "item_count": len(items),
        "wait_chart": _bars([(k.split(" (")[0], v) for k, v in op02.breakdown], "Where open requests wait now", "Step"),
        "trend_chart": _trend_chart("OP-01", ctx), "page": "overview"})


@login_required
def domain_page(request, domain):
    _guard(request)
    if domain not in DOMAIN_LABELS:
        raise Http404
    ctx = _ctx(request)
    prev = _prev(ctx)
    cards = [card(m, ctx, prev) for m in by_domain(domain) if m.card or domain == "workforce"]
    extra = {}
    if domain == "processing":
        table = aging_table(ctx)
        extra["aging"] = [{"step": processing.STEP_LABELS[s], "cells": [table[s][b] for b in processing.AGING_BUCKETS],
                           "total": sum(table[s].values())} for s in processing.BDH_STEPS]
        extra["buckets"] = processing.AGING_BUCKETS
        med = step_medians(ctx)
        extra["step_chart"] = _bars([(processing.STEP_LABELS[s].split(" (")[0], med[s][0])
                                     for s in processing.BDH_STEPS if s in med],
                                    "Median working days at each step (finished in the period)", "Step",
                                    ylabel="Working days")
        extra["type_rows"] = _type_rows(ctx)
    _log(request, AccessLog.VIEW, DOMAIN_LABELS[domain], access_log.filters_text(request.GET))
    return render(request, "dashboard/v2/domain.html", {
        **_filters(request, ctx), "cards": cards, "domain": domain, "domain_label": DOMAIN_LABELS[domain],
        "page": domain, **extra})


def _type_rows(ctx):
    from .measures.operations import _done

    cal = ctx.calendar()
    rows = []
    for rt in processing.REQUEST_TYPES:
        done = [t for t in _done(ctx) if t.type_code == rt.code]
        days = [processing.bdh_days(t, cal) for t in done]
        target = processing.sla_days(rt.code, "TOTAL", ctx.as_of)
        within = [d for d in days if target is not None and d <= target]
        rows.append({"label": rt.label, "n": len(done), "median": _fmt(processing.median(days)),
                     "p90": processing.percentile(days, 90), "target": target,
                     "within": (f"{len(within) * 100 // len(days)}%" if days and target is not None else "—"),
                     "returned": (f"{sum(1 for t in done if t.returned) * 100 // len(done)}%" if done else "—")})
    return rows


@login_required
def measure_list(request, measure_id):
    acting = _guard(request)
    m = REGISTRY.get(measure_id)
    if m is None:
        raise Http404
    ctx = _ctx(request)
    if m.needs or m.records is None:
        cols, rows = [], []
    else:
        cols, rows = m.records(ctx)
    res, status, target = m.run(ctx)
    if request.GET.get("format") == "xlsx":
        _log(request, AccessLog.EXPORT, f"{m.id} record list", access_log.filters_text(request.GET))
        return _xlsx_response(f"Dashboard {m.id} {ctx.label}",
                              [(m.id, cols, [[str(c) if c is not None else "" for c in r["cells"]] for r in rows])])
    _log(request, AccessLog.LIST, f"{m.id} record list", access_log.filters_text(request.GET))
    return render(request, "dashboard/v2/list.html", {
        **_filters(request, ctx), "m": m, "c": card(m, ctx), "cols": cols, "rows": rows,
        "page": m.domain, "domain_label": DOMAIN_LABELS[m.domain]})


def month_series(m, ctx, n=12):
    """Last n months to the period end: locked or saved snapshot when there is one, else live."""
    out = []
    end_y, end_m = ctx.end.year, ctx.end.month
    shared = None
    for k in range(n - 1, -1, -1):
        y, mo = months_ago(date(end_y, end_m, 1), k)
        snap = snapshots.figure(m.id, y, mo, ctx.section) if not ctx.group else None
        label = date(y, mo, 1).strftime("%b %Y")
        if snap is not None:
            out.append({"label": label, "count": snap.value, "status": snap.status,
                        "source": "Locked" if snap.snapshot_month.is_locked else "Saved"})
            continue
        if date(y, mo, 1) > ctx.today:
            continue
        mc = snapshots.month_ctx(y, mo, ctx.section)
        mc.group = ctx.group
        mc.today, mc.as_of = ctx.today, min(mc.end, ctx.today)
        if shared is None:
            shared = processing.all_tracks(processing.window_start(date(y, mo, 1)))
        mc.cache["tracks"] = [t for t in shared if processing.in_scope(t, None, mc.section_ids())]
        res, status, _ = m.run(mc)
        out.append({"label": label, "count": res.value, "status": status, "source": "Live"})
    return out


def _trend_chart(measure_id, ctx):
    m = REGISTRY[measure_id]
    series = month_series(m, ctx)
    return charts.line_chart(series, f"{m.name}, last 12 months", m.unit or "Count")


@login_required
def trends(request):
    _guard(request)
    ctx = _ctx(request)
    mid = request.GET.get("measure", "OP-03")
    m = REGISTRY.get(mid) or REGISTRY["OP-03"]
    series = [] if m.needs else month_series(m, ctx)
    same_last_year = None
    if series and not m.needs:
        ly = Ctx(date(ctx.start.year - 1, ctx.start.month, 1), date(ctx.end.year - 1, ctx.end.month, ctx.end.day)
                 if not (ctx.end.month == 2 and ctx.end.day == 29) else date(ctx.end.year - 1, 2, 28),
                 "", ctx.section, ctx.group, ctx.today, ctx.period)
        same_last_year = _fmt(m.run(ly)[0].value, m.unit)
    _log(request, AccessLog.VIEW, f"Trends {m.id}", access_log.filters_text(request.GET))
    return render(request, "dashboard/v2/trends.html", {
        **_filters(request, ctx), "m": m, "measures": [x for x in REGISTRY.values() if not x.needs],
        "series": [{**p, "value": _fmt(p["count"], m.unit), "status_label": STATUS_LABELS.get(p["status"], "")}
                   for p in series],
        "chart": charts.line_chart(series, f"{m.name}, last 12 months", m.unit or "Count"),
        "same_last_year": same_last_year, "page": "trends"})


@login_required
def dictionary(request):
    _guard(request)
    rows = sorted(REGISTRY.values(), key=lambda m: ([d for d, _ in DOMAINS].index(m.domain), m.id))
    return render(request, "dashboard/v2/dictionary.html", {
        "rows": [{"m": m, "domain": DOMAIN_LABELS[m.domain]} for m in rows], "page": "dictionary"})


# -- Action Center ---------------------------------------------------------------

@login_required
def actions(request):
    acting = _guard(request)
    ctx = _ctx(request)
    attention.sync(Ctx(ctx.start, ctx.end, ctx.label, period=ctx.period))
    status = request.GET.get("status", "live")
    qs = ActionItem.objects.select_related("owner", "section")
    if status == "live":
        qs = qs.filter(status__in=ActionItem.LIVE)
    elif status in dict(ActionItem.STATUSES):
        qs = qs.filter(status=status)
    ids = ctx.section_ids()
    if ids is not None:
        qs = qs.filter(section_id__in=ids)
    sev = request.GET.get("severity", "")
    if sev in dict(ActionItem.SEVERITIES):
        qs = qs.filter(severity=sev)
    dom = request.GET.get("domain", "")
    if dom:
        qs = qs.filter(domain=dom)
    owner = request.GET.get("owner", "")
    if owner == "me" and acting:
        qs = qs.filter(owner=acting)
    elif owner == "none":
        qs = qs.filter(owner__isnull=True)
    due = request.GET.get("due", "")
    today = timezone.localdate()
    if due == "overdue":
        qs = qs.filter(due_date__lt=today)
    elif due == "week":
        qs = qs.filter(due_date__range=(today, today + timedelta(days=7)))
    items = sorted(qs, key=lambda i: (i.severity != ActionItem.ACT, i.due_date or date.max, i.first_seen))
    _log(request, AccessLog.VIEW, "Action Center", access_log.filters_text(request.GET))
    return render(request, "dashboard/v2/actions.html", {
        **_filters(request, ctx), "items": items, "statuses": ActionItem.STATUSES, "severities": ActionItem.SEVERITIES,
        "domain_choices": [("workforce", "Workforce"), ("recruitment", "Recruitment"), ("talent", "Performance"),
                           ("processing", "Processing"), ("attendance", "Attendance"), ("compliance", "Compliance"),
                           ("governance", "Governance")],
        "f_status": status, "f_severity": sev, "f_domain": dom, "f_owner": owner, "f_due": due, "today": today,
        "rule_labels": attention.RULE_LABELS, "page": "actions"})


def _owner_choices():
    from accounts.models import RoleAssignment

    roles = [RoleAssignment.HR_PROCESSOR, RoleAssignment.HR_ADMINISTRATOR, RoleAssignment.ADMINISTRATIVE_OFFICER,
             RoleAssignment.CHIEF_OF_HOSPITAL, RoleAssignment.SUPERVISOR]
    ids = RoleAssignment.objects.filter(role__in=roles, is_active=True).values_list("employee_id", flat=True)
    return Employee.objects.filter(pk__in=ids, is_active=True, archived_at__isnull=True).order_by("surname",
                                                                                                  "first_name")


@login_required
def action_detail(request, pk):
    acting = _guard(request)
    item = get_object_or_404(ActionItem.objects.select_related("owner", "section"), pk=pk)
    manager = can_manage_actions(acting)
    is_owner = acting is not None and item.owner_id == acting.pk
    if request.method == "POST":
        if not (manager or is_owner):
            raise PermissionDenied("Only the owner, the AO, the COH or the HR Administrator can update this item.")
        note = " ".join(request.POST.get("note", "").split())[:500]
        if not note:
            messages.error(request, "Write a short note for every change. Nothing was changed.")
            return redirect("dashboard:v2_action", pk=pk)
        changes = []
        if manager:
            owner_id = request.POST.get("owner", "")
            if owner_id.isdigit() and int(owner_id) != (item.owner_id or 0):
                owner = _owner_choices().filter(pk=int(owner_id)).first()
                if owner is None:
                    messages.error(request, "Choose an owner from the list. Nothing was changed.")
                    return redirect("dashboard:v2_action", pk=pk)
                item.owner = owner
                changes.append(f"Owner: {owner}")
                if item.status == ActionItem.OPEN:
                    item.status = ActionItem.ASSIGNED
            due = request.POST.get("due_date", "")
            if due:
                try:
                    due_d = date.fromisoformat(due)
                except ValueError:
                    messages.error(request, "The due date is not a valid date. Nothing was changed.")
                    return redirect("dashboard:v2_action", pk=pk)
                if due_d != item.due_date:
                    item.due_date = due_d
                    changes.append(f"Due: {due_d:%b %d, %Y}")
        new_status = request.POST.get("status", "")
        allowed = _allowed_statuses(item, manager, is_owner)
        if new_status and new_status != item.status:
            if new_status not in allowed:
                messages.error(request, "That status change is not allowed. Nothing was changed.")
                return redirect("dashboard:v2_action", pk=pk)
            item.status = new_status
            changes.append(f"Status: {dict(ActionItem.STATUSES)[new_status]}")
            if new_status == ActionItem.CLOSED:
                item.closed_at, item.closed_by = timezone.now(), request.user
        item.save()
        ActionNote.objects.create(item=item, note=note, change="; ".join(changes), by=request.user)
        _log(request, AccessLog.ACTION, f"Action item {item.pk}", ("; ".join(changes) + " | " + note)[:500])
        messages.success(request, "Saved.")
        return redirect("dashboard:v2_action", pk=pk)
    _log(request, AccessLog.VIEW, f"Action item {item.pk}")
    return render(request, "dashboard/v2/action_detail.html", {
        "item": item, "notes": item.notes.select_related("by"), "manager": manager, "is_owner": is_owner,
        "owners": _owner_choices() if manager else [],
        "allowed": [(s, l) for s, l in ActionItem.STATUSES if s in _allowed_statuses(item, manager, is_owner)],
        "rule_label": attention.RULE_LABELS.get(item.rule, item.rule), "page": "actions"})


def _allowed_statuses(item, manager, is_owner):
    """Open -> Assigned -> In progress -> Resolved -> Closed. The owner can move to In progress
    and Resolved; managers can do everything, including Close and reopen."""
    s = set()
    if is_owner or manager:
        s |= {ActionItem.IN_PROGRESS, ActionItem.RESOLVED}
    if manager:
        s |= {ActionItem.CLOSED, ActionItem.OPEN}
    if item.status == ActionItem.CLOSED and not manager:
        return set()
    return s


# -- Settings --------------------------------------------------------------------

@login_required
def settings_page(request):
    acting = _guard(request)
    editable = can_edit_settings(acting)
    if request.method == "POST":
        if not editable:
            raise PermissionDenied("Only the HR Administrator can change dashboard settings.")
        return _save_setting(request)
    today = timezone.localdate()
    targets = [{"key": k, "label": v[1], "help": v[2], "value": store.get(k, today), "history": store.history(k)[:5]}
               for k, v in store.DEFAULTS.items()]
    steps = processing.BDH_STEPS + ["TOTAL"]
    sla = [{"code": rt.code, "label": rt.label,
            "cells": [{"key": f"sla.{rt.code}.{s}", "value": store.get(f"sla.{rt.code}.{s}", today)} for s in steps]}
           for rt in [processing.RequestType("ALL", "Every type (default)", None)] + processing.REQUEST_TYPES]
    sections = Section.objects.filter(is_active=True).order_by("name")
    tags = dict(SectionGroup.objects.values_list("section_id", "group"))
    from schedules.models import ShiftCode

    return render(request, "dashboard/v2/settings.html", {
        "editable": editable, "targets": targets, "sla": sla, "steps": [processing.STEP_LABELS.get(s, "Total")
                                                                       for s in steps],
        "sections": [{"s": s, "group": tags.get(s.pk, "")} for s in sections], "groups": SectionGroup.GROUPS,
        "minimums": MinimumStaffing.objects.select_related("section", "unit", "shift")[:200],
        "units": Unit.objects.filter(is_active=True).select_related("section").order_by("section__name", "name"),
        "shifts": ShiftCode.objects.filter(is_active=True, is_duty=True), "today": today,
        "months": SnapshotMonth.objects.all()[:24], "page": "settings"})


def _save_setting(request):
    kind = request.POST.get("kind", "")
    today = timezone.localdate()
    try:
        eff = date.fromisoformat(request.POST.get("effective_from", "") or today.isoformat())
    except ValueError:
        messages.error(request, "The effective date is not a valid date. Nothing was changed.")
        return redirect("dashboard:v2_settings")
    ref = request.POST.get("approval_ref", "")
    try:
        if kind == "value":
            key = request.POST.get("key", "")
            if not (key in store.DEFAULTS or _valid_sla_key(key)):
                raise ValueError("Unknown setting.")
            store.change(request.user, key, request.POST.get("value", ""), eff, ref)
            detail = f"{key} = {request.POST.get('value', '') or '(cleared)'} from {eff} ref {ref}"
        elif kind == "group":
            section = get_object_or_404(Section, pk=request.POST.get("section"))
            g = request.POST.get("group", "")
            if g == "":
                SectionGroup.objects.filter(section=section).delete()
            elif g in GROUPS:
                SectionGroup.objects.update_or_create(section=section, defaults={"group": g, "set_by": request.user})
            else:
                raise ValueError("Choose Clinical or Non-clinical.")
            detail = f"{section}: {GROUPS.get(g, 'no tag')}"
        elif kind == "minimum":
            from schedules.models import ShiftCode

            unit = Unit.objects.filter(pk=request.POST.get("unit") or 0).first()
            section = unit.section if unit else get_object_or_404(Section, pk=request.POST.get("section") or 0)
            shift = get_object_or_404(ShiftCode, pk=request.POST.get("shift") or 0)
            n = request.POST.get("minimum", "")
            if not n.isdigit():
                raise ValueError("Enter the minimum staff as a whole number.")
            MinimumStaffing.objects.create(section=section, unit=unit, shift=shift, minimum=int(n), effective_from=eff,
                                           approval_ref=ref[:120], set_by=request.user)
            detail = f"Minimum {unit or section} {shift.code} = {n} from {eff} ref {ref}"
        elif kind == "snapshot":
            y, m = int(request.POST.get("year", 0)), int(request.POST.get("month", 0))
            sm, n = snapshots.take(y, m)
            detail = f"Saved {y}-{m:02d} ({n} figures)"
        elif kind == "lock":
            y, m = int(request.POST.get("year", 0)), int(request.POST.get("month", 0))
            snapshots.lock(y, m, request.user)
            detail = f"Locked {y}-{m:02d}"
        else:
            raise ValueError("Unknown change.")
    except (ValueError, SnapshotMonth.DoesNotExist) as e:
        messages.error(request, f"{e} Nothing was changed.")
        return redirect("dashboard:v2_settings")
    _log(request, AccessLog.SNAPSHOT if kind in ("snapshot", "lock") else AccessLog.SETTING, "Settings", detail)
    messages.success(request, "Saved.")
    return redirect("dashboard:v2_settings")


def _valid_sla_key(key):
    parts = key.split(".")
    codes = {rt.code for rt in processing.REQUEST_TYPES} | {"ALL"}
    return len(parts) == 3 and parts[0] == "sla" and parts[1] in codes and parts[2] in processing.BDH_STEPS + ["TOTAL"]


@login_required
def access_log_page(request):
    acting = _guard(request)
    if not (can_edit_settings(acting) or is_administrative_officer(acting, True) or is_chief_of_hospital(acting, True)):
        raise PermissionDenied("The access log is for the HR Administrator, the AO and the COH.")
    ok, bad = access_log.verify_chain()
    rows = AccessLog.objects.select_related("user").order_by("-pk")[:300]
    return render(request, "dashboard/v2/access_log.html", {"rows": rows, "ok": ok, "bad": bad, "page": "log"})
