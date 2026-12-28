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
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from employees.models import Employee
from orgstructure.models import Section, Unit

from . import access_log, attention, charts, processing, snapshots, store
from .exports import _xlsx_response
from .measures import DOMAIN_LABELS, DOMAINS, REGISTRY, SAFETY, STATUS_LABELS, Ctx, by_domain
from .measures.base import ACT, NO_DATA, ON, WATCH, months_ago
from .measures.operations import aging_table, step_medians
from .models import AccessLog, ActionItem, ActionNote, MinimumStaffing, SectionGroup, SnapshotMonth
from .period import resolve_period
from .permissions import (can_edit_settings, can_manage_actions, can_view_safety, can_view_v2, get_acting_employee,
                          is_administrative_officer, is_chief_of_hospital)

STATUS_CLASS = {ON: "st-on", WATCH: "st-watch", ACT: "st-act", NO_DATA: "st-nodata", "NO_TARGET": "st-none"}
PULSE_MEASURES = ["WF-01", "AT-01", "OP-02", "OP-07"]  # tier 1: as of today (plus the Action Center card)
PERIOD_MEASURES = ["OP-05", "OP-03", "AT-02", "WF-08"]  # tier 2: over the chosen period
OVERVIEW_MEASURES = PULSE_MEASURES + PERIOD_MEASURES
MONTHS = [(i, date(2000, i, 1).strftime("%B")) for i in range(1, 13)]
FIRST_YEAR = 2026  # Kaagapay's first records (pilot Nov 16, 2026)
GROUPS = dict(SectionGroup.GROUPS)


# -- helpers ---------------------------------------------------------------------

def _guard(request):
    if not getattr(settings, "DASHBOARD_V2", False):
        raise Http404
    acting = get_acting_employee(request.user)
    if not can_view_v2(acting):
        raise PermissionDenied("The dashboard is available to HR, the AO and the COH.")
    return acting


def _guard_safety(request):
    """Patient Safety pages: anyone else gets "not found", like every incident page."""
    acting = get_acting_employee(request.user)
    if not getattr(settings, "DASHBOARD_V2", False) or not can_view_safety(acting):
        raise Http404
    return acting


def _guard_measure(request, m):
    return _guard_safety(request) if m.domain == SAFETY else _guard(request)


def _measures_for(acting):
    """The figures this person may see: staff figures (HR, AO, COH), incident figures (PSO, Committee, COH)."""
    full, inc = can_view_v2(acting), can_view_safety(acting)
    return [m for m in REGISTRY.values() if (inc if m.domain == SAFETY else full)]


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
    today = timezone.localdate()
    acting = get_acting_employee(request.user)
    return {"dash_full": can_view_v2(acting), "dash_safety": can_view_safety(acting), "sections": Section.objects.filter(is_active=True).order_by("name"), "selected_section": ctx.section,
            "groups": SectionGroup.GROUPS, "selected_group": ctx.group, "get_params": request.GET,
            "query": request.GET.urlencode(), "period_label": ctx.label, "period": ctx.period,
            "f_year": ctx.start.year, "f_month": ctx.start.month, "f_quarter": (ctx.start.month - 1) // 3 + 1,
            "years": list(range(min(FIRST_YEAR, today.year), today.year + 1))[::-1], "months": MONTHS,
            "ctx_as_of": ctx.as_of, "as_of": timezone.localtime(), "biometric_latest": _biometric_latest(),
            "biometric_stale": _biometric_stale(today)}


def _biometric_stale(today):
    latest = _biometric_latest()
    limit = store.get_int("attention.biometric_days", today, 7)
    return latest is None or (today - latest).days > limit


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
            # A pill only when a target or rule judged the figure; "No target set" stays quiet.
            "pill": status in (ON, WATCH, ACT), "nodata": status == NO_DATA,
            "now": m.point_in_time or m.refresh.startswith("Live only"),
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

def _decorate(item):
    """Short text and sort key for an action item. Request items: 'Leave #59 at HR', age, days past target."""
    import re

    item.short = re.sub(r" \([^)]*\)", "", item.title.split(" for ")[0]) if item.rule == "sla" else item.title
    item.overdue = item.over_by if (item.over_by or 0) > 0 else None
    return item


def _attention_order(items):
    """Act now first; within it the most working days past target first (the oldest wait on top)."""
    sev = {ActionItem.ACT: 0, ActionItem.WATCH: 1}
    return sorted((_decorate(i) for i in items),
                  key=lambda i: (sev.get(i.severity, 2), -(i.over_by or -999), -(i.age_days or 0), i.first_seen))


@login_required
def overview(request):
    _guard(request)
    ctx = _ctx(request)
    prev = _prev(ctx)
    attention.sync(Ctx(ctx.start, ctx.end, ctx.label, period=ctx.period))
    pulse = [card(REGISTRY[k], ctx, prev) for k in PULSE_MEASURES]
    period_cards = [card(REGISTRY[k], ctx, prev) for k in PERIOD_MEASURES]
    items = _attention_order(_items_for(ctx))
    op02 = REGISTRY["OP-02"].run(ctx)[0]
    domains = []
    for code, label in DOMAINS:
        ms = [m for m in by_domain(code) if m.card]
        sts = [m.run(ctx)[1] for m in ms]
        n = max(len(ms), 1)
        counts = {"act": sts.count(ACT), "watch": sts.count(WATCH), "on": sts.count(ON),
                  "nodata": sts.count(NO_DATA), "none": sts.count("NO_TARGET")}
        domains.append({"code": code, "label": label, "total": len(ms), **counts,
                        "bar": [(k, round(v * 100 / n, 1)) for k, v in counts.items() if v]})
    _log(request, AccessLog.VIEW, "Overview", access_log.filters_text(request.GET))
    return render(request, "dashboard/v2/overview.html", {
        **_filters(request, ctx), "pulse": pulse, "period_cards": period_cards, "domains": domains,
        "top_items": items[:6], "act_count": sum(1 for i in items if i.severity == ActionItem.ACT),
        "item_count": len(items),
        "wait_chart": _bars([(k.split(" (")[0], v) for k, v in op02.breakdown], "Where open requests wait now",
                            "Step"),
        "trend_chart": _trend_chart("OP-01", ctx), "page": "overview"})


GAP_ROWS = {"Sex: Not recorded", "Age not recorded", "COSP - funding not set"}  # shown as banners instead
GAP_KINDS = {
    "sex": ("Sex at birth not recorded", lambda qs: qs.filter(sex_at_birth="")),
    "birthdate": ("Birth date not recorded", lambda qs: qs.filter(date_of_birth__isnull=True)),
    "funding": ("COSP funding source not set",
                lambda qs: qs.filter(employment_status=Employee.EMPLOYMENT_STATUS_COSP, cosp_under="")),
}


def _data_gaps(domain, ctx):
    """Missing upstream data that makes a figure incomplete, each with the place to fix it. Only real gaps."""
    from django.urls import reverse

    out = []
    if domain == "workforce":
        qs = ctx.employees()
        for kind, (label, f) in GAP_KINDS.items():
            n = f(qs).count()
            if n:
                out.append({"text": f"{n} active staff: {label[0].lower() + label[1:] if kind != 'funding' else label}.", "affects": {"sex": "WF-07",
                            "birthdate": "WF-06, WF-07", "funding": "WF-02"}[kind],
                            "link": reverse("dashboard:v2_gaps", args=[kind]), "link_text": "List them"})
        if not MinimumStaffing.objects.exists():
            out.append({"text": "No minimum staff per shift is set yet, so shift coverage cannot be checked.",
                        "affects": "WF-08", "link": reverse("dashboard:v2_settings") + "#minimum",
                        "link_text": "Set minimums"})
        untagged = Section.objects.filter(is_active=True).exclude(
            pk__in=SectionGroup.objects.values_list("section_id", flat=True)).count()
        if untagged:
            out.append({"text": f"{untagged} section(s) not tagged Clinical or Non-clinical.", "affects": "WF-03",
                        "link": reverse("dashboard:v2_settings") + "#groups", "link_text": "Tag sections"})
    if domain == "attendance":
        latest = _biometric_latest()
        if _biometric_stale(timezone.localdate()):
            out.append({"text": ("No biometric records imported yet." if latest is None else
                                 f"Biometric records stop at {latest:%b %d, %Y}."),
                        "affects": "AT-02, AT-07", "link": reverse("attendance:biometric_import"),
                        "link_text": "Import biometric file"})
        if REGISTRY["AT-02"].run(ctx)[1] == NO_DATA:
            out.append({"text": f"No approved duty schedule or attendance records for {ctx.label}, so absenteeism "
                                f"cannot be worked out.", "affects": "AT-02",
                        "link": reverse("schedules:list"), "link_text": "Duty schedules"})
    return out


def _pipeline(ctx):
    """The 5 BDH steps side by side: open now, age groups, past target, median days (finished), step target."""
    from .measures.operations import open_items

    today = ctx.today
    table = aging_table(ctx)
    late = {s: 0 for s in processing.BDH_STEPS}
    for _, st in open_items(ctx):
        if st[3] == "BREACHED":
            late[st[0]] += 1
    med = step_medians(ctx)
    worst = max(late.values())
    most_open = max(sum(table[s].values()) for s in processing.BDH_STEPS)
    steps = []
    for s in processing.BDH_STEPS:
        total = sum(table[s].values())
        hot = (late[s] > 0 and late[s] == worst) or (worst == 0 and total and total == most_open)
        steps.append({"code": s, "label": processing.STEP_LABELS[s].split(" (")[0],
                      "who": (processing.STEP_LABELS[s].split(" (")[1].rstrip(")") if " (" in processing.STEP_LABELS[s]
                              else ""),
                      "open": total, "late": late[s], "hot": bool(hot),
                      "buckets": [{"label": b, "n": table[s][b], "pct": (table[s][b] * 100 / total if total else 0),
                                   "cls": f"age{k}"} for k, b in enumerate(processing.AGING_BUCKETS)],
                      "median": _fmt(med[s][0]) if s in med else "—", "finished": med[s][2] if s in med else 0,
                      "target": processing.sla_days("ALL", s, today)})
    return steps


@login_required
def domain_page(request, domain):
    if domain == SAFETY:
        from .safety_page import page

        return page(request)
    _guard(request)
    if domain not in DOMAIN_LABELS:
        raise Http404
    ctx = _ctx(request)
    prev = _prev(ctx)
    cards = [card(m, ctx, prev) for m in by_domain(domain) if m.card or domain == "workforce"]
    for c in cards:
        c["breakdown"] = [(k, v) for k, v in c["breakdown"] if k not in GAP_ROWS]
    extra = {"gaps": _data_gaps(domain, ctx), "show_breakdowns": domain != "processing"}
    if domain == "processing":
        extra["pipeline"] = _pipeline(ctx)
        extra["buckets"] = processing.AGING_BUCKETS
        extra["type_rows"] = _type_rows(ctx)
        extra["any_inactive"] = any(not r["n"] for r in extra["type_rows"])
    _log(request, AccessLog.VIEW, DOMAIN_LABELS[domain], access_log.filters_text(request.GET))
    return render(request, "dashboard/v2/domain.html", {
        **_filters(request, ctx), "cards": cards, "domain": domain, "domain_label": DOMAIN_LABELS[domain],
        "page": domain, **extra})


@login_required
def gaps_list(request, kind):
    """Staff behind a data-gap banner, each linked to their record (where HR fixes it)."""
    _guard(request)
    if kind not in GAP_KINDS:
        raise Http404
    ctx = _ctx(request)
    label, f = GAP_KINDS[kind]
    people = f(ctx.employees()).prefetch_related("sections").order_by("surname", "first_name")
    _log(request, AccessLog.LIST, f"Data gap: {label}", access_log.filters_text(request.GET))
    return render(request, "dashboard/v2/gaps.html", {**_filters(request, ctx), "label": label, "people": people,
                                                       "page": "workforce", "hide_filters": True})


def _type_rows(ctx):
    from .measures.operations import _done

    cal = ctx.calendar()
    rows = []
    for rt in processing.REQUEST_TYPES:
        done = [t for t in _done(ctx) if t.type_code == rt.code]
        days = [processing.bdh_days(t, cal) for t in done]
        target = processing.sla_days(rt.code, "TOTAL", ctx.as_of)
        within = [d for d in days if target is not None and d <= target]
        rows.append({"label": rt.label, "n": len(done), "active": bool(done), "median": _fmt(processing.median(days)),
                     "p90": processing.percentile(days, 90), "target": target,
                     "within": (f"{len(within) * 100 // len(days)}%" if days and target is not None else "—"),
                     "returned": (f"{sum(1 for t in done if t.returned) * 100 // len(done)}%" if done else "—")})
    return rows


@login_required
def measure_list(request, measure_id):
    m = REGISTRY.get(measure_id)
    if m is None:
        raise Http404
    _guard_measure(request, m)
    ctx = _ctx(request)
    if m.needs or m.records is None:
        cols, rows = [], []
    else:
        cols, rows = m.records(ctx)
    res, status, target = m.run(ctx)
    if request.GET.get("format") == "xlsx":
        if m.domain == SAFETY:  # single reports stay in Kaagapay; the tab gives an Excel file of counts
            raise Http404
        _log(request, AccessLog.EXPORT, f"{m.id} record list", access_log.filters_text(request.GET))
        return _xlsx_response(f"Dashboard {m.id} {ctx.label}",
                              [(m.id, cols, [[str(c) if c is not None else "" for c in r["cells"]] for r in rows])])
    _log(request, AccessLog.LIST, f"{m.id} record list", access_log.filters_text(request.GET))
    return render(request, "dashboard/v2/list.html", {
        **_filters(request, ctx), "m": m, "c": card(m, ctx), "cols": cols, "rows": rows,
        "no_export": m.domain == SAFETY,
        "page": m.domain, "domain_label": DOMAIN_LABELS[m.domain]})


def month_series(m, ctx, n=12):
    """Last n months to the period end: locked or saved snapshot when there is one, else live.
    Months before Kaagapay's first request are "Not tracked" (no figure, not a zero) for figures counted
    over a period; figures as of a day (headcount) come from employee records and are always shown."""
    out = []
    end_y, end_m = ctx.end.year, ctx.end.month
    first = date(*months_ago(date(end_y, end_m, 1), n - 1), 1)
    shared = [] if m.domain == SAFETY else processing.all_tracks(processing.window_start(first))
    starts = [processing._local_date(t.submitted_at) for t in shared if t.submitted_at]
    tracked_from = min(starts).replace(day=1) if starts else None
    for k in range(n - 1, -1, -1):
        y, mo = months_ago(date(end_y, end_m, 1), k)
        month = date(y, mo, 1)
        snap = snapshots.figure(m.id, y, mo, ctx.section) if not ctx.group and m.domain != SAFETY else None
        label = month.strftime("%b %Y")
        if snap is not None:
            out.append({"label": label, "count": snap.value, "status": snap.status,
                        "source": "Locked" if snap.snapshot_month.is_locked else "Saved"})
            continue
        if month > ctx.today:
            continue
        if m.domain != SAFETY and not m.point_in_time and (tracked_from is None or month < tracked_from):
            out.append({"label": label, "count": None, "status": "", "source": "Not tracked"})
            continue
        mc = snapshots.month_ctx(y, mo, ctx.section)
        mc.group = ctx.group
        mc.today, mc.as_of = ctx.today, min(mc.end, ctx.today)
        if "incidents" in ctx.cache:
            mc.cache["incidents"] = ctx.cache["incidents"]
        mc.cache["tracks"] = [t for t in shared if processing.in_scope(t, None, mc.section_ids())]
        res, status, _ = m.run(mc)
        if m.domain == SAFETY and res.value is None:  # these figures know themselves when they were not tracked
            out.append({"label": label, "count": None, "status": "", "source": "Not tracked"})
            continue
        out.append({"label": label, "count": res.value, "status": status, "source": "Live"})
    return out


def _trend_chart(measure_id, ctx):
    m = REGISTRY[measure_id]
    series = month_series(m, ctx)
    return charts.line_chart(series, f"{m.name}, last 12 months", m.unit or "Count")


@login_required
def trends(request):
    acting = get_acting_employee(request.user)
    if not (getattr(settings, "DASHBOARD_V2", False) and can_view_safety(acting)):
        _guard(request)
    ctx = _ctx(request)
    # An incident figure "as of now" has no past months, so only the counted-over-a-period ones are offered.
    choices = [x for x in _measures_for(acting) if not x.needs and not (x.domain == SAFETY and x.point_in_time)]
    default = next((x for x in choices if x.id == "OP-03"), choices[0])
    m = next((x for x in choices if x.id == request.GET.get("measure")), default)
    series = [] if m.needs else month_series(m, ctx)
    same_last_year = None
    if series and not m.needs:
        ly = Ctx(date(ctx.start.year - 1, ctx.start.month, 1), date(ctx.end.year - 1, ctx.end.month, ctx.end.day)
                 if not (ctx.end.month == 2 and ctx.end.day == 29) else date(ctx.end.year - 1, 2, 28),
                 "", ctx.section, ctx.group, ctx.today, ctx.period)
        same_last_year = _fmt(m.run(ly)[0].value, m.unit)
    _log(request, AccessLog.VIEW, f"Trends {m.id}", access_log.filters_text(request.GET))
    return render(request, "dashboard/v2/trends.html", {
        **_filters(request, ctx), "m": m, "measures": choices,
        "series": [{**p, "value": _fmt(p["count"], m.unit), "status_label": STATUS_LABELS.get(p["status"], "")}
                   for p in series],
        "chart": charts.line_chart(series, f"{m.name}, last 12 months", m.unit or "Count"),
        "same_last_year": same_last_year, "page": "trends"})


def _readiness(m, today):
    """live / setup / waiting: does the figure have what it needs to show a judged value?"""
    if m.needs:
        return "waiting", f"Waits for the {m.needs} module"
    if m.id == "WF-08" and not MinimumStaffing.objects.exists():
        return "setup", "Needs minimum staff per shift (Settings)"
    if m.id == "WF-03" and not SectionGroup.objects.exists():
        return "setup", "Needs section tags (Settings)"
    if m.target_key and store.get(m.target_key, today) is None:
        return "setup", "Shows its value; target not set yet"
    return "live", "Ready"


@login_required
def dictionary(request):
    acting = _guard(request)
    today = timezone.localdate()
    order = list(DOMAIN_LABELS)
    rows = sorted(_measures_for(acting), key=lambda m: (order.index(m.domain), m.id))
    out = []
    for m in rows:
        state, why = _readiness(m, today)
        out.append({"m": m, "domain": DOMAIN_LABELS[m.domain], "state": state, "why": why})
    counts = {k: sum(1 for r in out if r["state"] == k) for k in ("live", "setup", "waiting")}
    return render(request, "dashboard/v2/dictionary.html", {
        **_filters(request, Ctx(today, today, "")), "rows": out, "counts": counts,
        "domains": [(c, DOMAIN_LABELS[c]) for c in order if any(m.domain == c for m in rows)],
        "hide_filters": True, "page": "dictionary"})


# -- Action Center ---------------------------------------------------------------

GROUPED_RULES = {"forced_leave", "cto_expiring", "absence", "missing_upload", "contract", "missed_checkin"}
GROUP_FROM = 4  # this many same-kind Watch items fold into one expandable row
TRIAGE = [("all", "All"), ("act", "Act now"), ("watch", "Watch"), ("unassigned", "Unassigned"), ("mine", "Mine")]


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
        qs = qs.filter(Q(section_id__in=ids) | Q(section__isnull=True))
    dom = request.GET.get("domain", "")
    if dom:
        qs = qs.filter(domain=dom)
    due = request.GET.get("due", "")
    today = timezone.localdate()
    if due == "overdue":
        qs = qs.filter(due_date__lt=today)
    elif due == "week":
        qs = qs.filter(due_date__range=(today, today + timedelta(days=7)))
    base = list(qs)
    counts = {"all": len(base), "act": sum(1 for i in base if i.severity == ActionItem.ACT),
              "watch": sum(1 for i in base if i.severity == ActionItem.WATCH),
              "unassigned": sum(1 for i in base if i.owner_id is None),
              "mine": sum(1 for i in base if acting and i.owner_id == acting.pk)}
    triage = request.GET.get("triage", "all")
    triage = triage if triage in dict(TRIAGE) else "all"
    pick = {"all": lambda i: True, "act": lambda i: i.severity == ActionItem.ACT,
            "watch": lambda i: i.severity == ActionItem.WATCH, "unassigned": lambda i: i.owner_id is None,
            "mine": lambda i: bool(acting) and i.owner_id == acting.pk}[triage]
    items = _attention_order(i for i in base if pick(i))
    by_rule = {}
    for i in items:
        if i.rule in GROUPED_RULES and i.severity == ActionItem.WATCH:
            by_rule.setdefault(i.rule, []).append(i)
    folded = {r for r, v in by_rule.items() if len(v) >= GROUP_FROM}
    rows = [{"item": i} for i in items if i.rule not in folded or i.severity != ActionItem.WATCH]
    groups = [{"rule": r, "label": attention.RULE_LABELS.get(r, r), "items": by_rule[r],
               "unassigned": sum(1 for i in by_rule[r] if i.owner_id is None),
               "ids": ",".join(str(i.pk) for i in by_rule[r])} for r in sorted(folded)]
    keep = request.GET.copy()
    keep.pop("triage", None)
    _log(request, AccessLog.VIEW, "Action Center", access_log.filters_text(request.GET))
    manager = can_manage_actions(acting)
    return render(request, "dashboard/v2/actions.html", {
        **_filters(request, ctx), "rows": rows, "groups": groups, "statuses": ActionItem.STATUSES,
        "domain_choices": [("workforce", "Workforce"), ("recruitment", "Recruitment"), ("talent", "Performance"),
                           ("processing", "Processing"), ("attendance", "Attendance"), ("compliance", "Compliance"),
                           ("governance", "Governance")],
        "triage": [(k, l, counts[k]) for k, l in TRIAGE if k != "mine" or counts["mine"]], "f_triage": triage,
        "keep_query": keep.urlencode(), "f_status": status, "f_domain": dom, "f_due": due, "today": today,
        "more_open": bool(dom or due or status != "live"), "manager": manager,
        "owners": _owner_choices() if manager else [], "rule_labels": attention.RULE_LABELS,
        "hide_filters": True, "page": "actions"})


@login_required
def actions_quick(request):
    """Inline '+ Assign' / '+ Due date' from the list (one item or a whole group). Managers only.
    Each change writes an automatic note naming who did it; status changes stay on the item page."""
    acting = _guard(request)
    if request.method != "POST":
        raise Http404
    if not can_manage_actions(acting):
        raise PermissionDenied("Only the AO, the COH or the HR Administrator assign items.")
    back = request.POST.get("next", "")
    if not back.startswith("/dashboard/actions/") or "//" in back:
        back = "/dashboard/actions/"
    ids = [int(x) for x in request.POST.get("ids", "").split(",") if x.strip().isdigit()][:500]
    items = list(ActionItem.objects.filter(pk__in=ids, status__in=ActionItem.LIVE))
    owner = None
    oid = request.POST.get("owner", "")
    if oid:
        owner = _owner_choices().filter(pk=int(oid) if oid.isdigit() else 0).first()
        if owner is None:
            messages.error(request, "Choose an owner from the list. Nothing was changed.")
            return redirect(back)
    due_d = None
    if request.POST.get("due_date"):
        try:
            due_d = date.fromisoformat(request.POST["due_date"])
        except ValueError:
            messages.error(request, "The due date is not a valid date. Nothing was changed.")
            return redirect(back)
    if not items or not (owner or due_d):
        messages.error(request, "Choose an owner or a due date. Nothing was changed.")
        return redirect(back)
    from accounts.processors import short_name

    who = short_name(acting) if acting else request.user.get_username()
    for item in items:
        changes = []
        if owner and owner.pk != item.owner_id:
            item.owner = owner
            changes.append(f"Owner: {owner}")
            if item.status == ActionItem.OPEN:
                item.status = ActionItem.ASSIGNED
        if due_d and due_d != item.due_date:
            item.due_date = due_d
            changes.append(f"Due: {due_d:%b %d, %Y}")
        if changes:
            item.save()
            text = "; ".join(changes)
            ActionNote.objects.create(item=item, note=f"{text} (set from the list by {who})", change=text,
                                      by=request.user)
            _log(request, AccessLog.ACTION, f"Action item {item.pk}", f"{text} (from the list)")
    messages.success(request, f"Saved for {len(items)} item{'s' if len(items) != 1 else ''}.")
    return redirect(back)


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

SETTING_GROUP_ORDER = [code for code, _ in DOMAINS] + ["attention"]


def _setting_group(key):
    if key.startswith("target."):
        m = REGISTRY.get(key.split(".", 1)[1])
        return m.domain if m else "attention"
    return "attention"


@login_required
def settings_page(request):
    acting = _guard(request)
    editable = can_edit_settings(acting)
    if request.method == "POST":
        if not editable:
            raise PermissionDenied("Only the HR Administrator can change dashboard settings.")
        if request.POST.get("kind") == "batch":
            return _save_batch(request)
        return _save_setting(request)
    today = timezone.localdate()
    labels = dict(DOMAINS)
    labels["attention"] = "Needs Attention rules"
    groups = {}
    for k, v in store.DEFAULTS.items():
        val = store.get(k, today)
        groups.setdefault(_setting_group(k), []).append(
            {"key": k, "label": v[1], "help": v[2], "value": "" if val is None else _fmt(val),
             "history": store.history(k).order_by("-effective_from", "-pk")[:3]})
    target_groups = [{"code": g, "label": labels[g], "rows": groups[g],
                      "set": sum(1 for r in groups[g] if r["value"] != "")}
                     for g in SETTING_GROUP_ORDER if g in groups]
    steps = processing.BDH_STEPS + ["TOTAL"]
    sla = [{"code": rt.code, "label": rt.label,
            "cells": [{"key": f"sla.{rt.code}.{st}",
                       "value": ("" if store.get(f"sla.{rt.code}.{st}", today) is None
                                 else _fmt(store.get(f"sla.{rt.code}.{st}", today)))} for st in steps]}
           for rt in [processing.RequestType("ALL", "Every type (default)", None)] + processing.REQUEST_TYPES]
    sections = Section.objects.filter(is_active=True).order_by("name")
    tags = dict(SectionGroup.objects.values_list("section_id", "group"))
    from schedules.models import ShiftCode

    return render(request, "dashboard/v2/settings.html", {
        **_filters(request, Ctx(today, today, "")), "hide_filters": True,
        "editable": editable, "target_groups": target_groups, "sla": sla,
        "steps": [processing.STEP_LABELS.get(st, "Total").split(" (")[0] for st in steps],
        "sections": [{"s": x, "group": tags.get(x.pk, "")} for x in sections], "groups": SectionGroup.GROUPS,
        "minimums": MinimumStaffing.objects.select_related("section", "unit", "shift")[:200],
        "units": Unit.objects.filter(is_active=True).select_related("section").order_by("section__name", "name"),
        "shifts": ShiftCode.objects.filter(is_active=True, is_duty=True), "today": today,
        "months": SnapshotMonth.objects.all()[:24], "page": "settings"})


def _same(a, b):
    a, b = (a or "").strip(), (b or "").strip()
    if a == b:
        return True
    try:
        return a != "" and b != "" and Decimal(a) == Decimal(b)
    except Exception:  # noqa: BLE001
        return False


@transaction.atomic
def _save_batch(request):
    """One save for every changed target, threshold, SLA cell and section tag. Targets and SLA days need
    the approval reference; each change is still its own history line and access-log row."""
    today = timezone.localdate()
    try:
        eff = date.fromisoformat(request.POST.get("effective_from", "") or today.isoformat())
    except ValueError:
        messages.error(request, "The effective date is not a valid date. Nothing was changed.")
        return redirect("dashboard:v2_settings")
    ref = " ".join(request.POST.get("approval_ref", "").split())[:120]
    values, tags = [], []
    for k, v in request.POST.items():
        if k.startswith("v__"):
            key = k[3:]
            if not (key in store.DEFAULTS or _valid_sla_key(key)):
                continue
            cur = store.get(key, today)
            if not _same(v, "" if cur is None else str(cur)):
                values.append((key, v.strip()))
        elif k.startswith("g__") and k[3:].isdigit():
            if v not in ("", *GROUPS):
                continue
            current = SectionGroup.objects.filter(section_id=int(k[3:])).values_list("group", flat=True).first() or ""
            if v != current:
                tags.append((int(k[3:]), v))
    if not values and not tags:
        messages.info(request, "No changes to save.")
        return redirect("dashboard:v2_settings")
    if values and not ref:
        messages.error(request, "Give the approval reference (office order or memo number) for the target and SLA "
                                "changes. Nothing was changed.")
        return redirect("dashboard:v2_settings")
    try:
        for key, v in values:
            store.change(request.user, key, v, eff, ref)
    except ValueError as e:
        transaction.set_rollback(True)
        messages.error(request, f"{e} Nothing was changed.")
        return redirect("dashboard:v2_settings")
    for key, v in values:
        _log(request, AccessLog.SETTING, "Settings", f"{key} = {v or '(cleared)'} from {eff} ref {ref}")
    for sid, g in tags:
        section = Section.objects.filter(pk=sid).first()
        if section is None:
            continue
        if g == "":
            SectionGroup.objects.filter(section=section).delete()
        else:
            SectionGroup.objects.update_or_create(section=section, defaults={"group": g, "set_by": request.user})
        _log(request, AccessLog.SETTING, "Settings", f"{section}: {GROUPS.get(g, 'no tag')}")
    n = len(values) + len(tags)
    messages.success(request, f"Saved {n} change{'s' if n != 1 else ''}.")
    return redirect("dashboard:v2_settings")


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
