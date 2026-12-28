"""The Dashboard's Patient Safety tab: trend, distributions with comparison, repeated patterns, review status.
The month-by-month tables stay on the Incident Summary, the page for reporting; they are not repeated here."""

from collections import defaultdict
from datetime import date, timedelta

from django.shortcuts import render
from django.views.decorators.cache import never_cache

from homepage.role_tabs import bar_chart
from incidents import rules
from incidents.models import CATEGORIES, HARMS, PERSONS, IncidentReport as IR

from . import access_log, charts
from .exports import _xlsx_response
from .measures import SAFETY, Ctx, by_domain
from .measures.safety import in_period, incidents, tracked_from
from .models import AccessLog

UNCLASSIFIED = "Not yet classified"
REPEATED = 2  # the same category in the same unit this many times in 12 months


def _last_year(ctx):
    """The same month, quarter or year, one year before."""
    end = date(ctx.end.year - 1, ctx.end.month, 1)
    end = date(end.year + (end.month == 12), end.month % 12 + 1, 1) - timedelta(days=1)
    start = date(ctx.start.year - 1, ctx.start.month, 1)
    label = {"year": str(start.year), "quarter": f"Q{(start.month - 1) // 3 + 1} {start.year}"}.get(
        ctx.period, f"{start:%B %Y}")
    return Ctx(start, end, label, ctx.section, ctx.group, ctx.today, ctx.period)


def _periods(ctx):
    """This period, the one before, and the same one last year (left out when it is the one before)."""
    out = [ctx, ctx.previous()] + ([] if ctx.period == "year" else [_last_year(ctx)])
    for c in out[1:]:
        c.cache["incidents"] = ctx.cache["incidents"]
    return out


def _distribution(title, attr, names, periods):
    """One row per name that has a report in any of the periods; every report is in exactly one row, so the
    total is the period's Incidents reported. A period with no figure shows a dash, never 0."""
    found = [in_period(c) for c in periods]
    rows = []
    for name in list(names) + [""]:
        counts = [None if rs is None else sum(1 for r in rs if getattr(r, attr) == name) for rs in found]
        if any(counts):
            rows.append({"name": name or UNCLASSIFIED, "counts": counts})
    listed = {r["name"] for r in rows}
    return {"title": title, "rows": rows, "total": [None if rs is None else len(rs) for rs in found],
            "none": sum(1 for n in names if n not in listed),
            "chart": bar_chart([{"label": r["name"], "count": r["counts"][0] or 0} for r in rows],
                               f"{title}, {periods[0].label}", "No incident reports in this period",
                               width=460, left=190, chars=32, limit=len(names) + 1)}


def _reviews(ctx):
    """Open reports now, by review level and status."""
    levels = [(rules.RCA, rules.RCA), (rules.UNIT_REVIEW, rules.UNIT_REVIEW), (rules.TREND, rules.TREND),
              ("", UNCLASSIFIED)]
    still = [r for r in incidents(ctx) if rules.is_open(r)]
    rows = []
    for level, label in levels:
        mine = [r for r in still if rules.review_level(r) == level]
        rows.append({"name": label, "counts": [sum(1 for r in mine if r.status == s) for s in OPEN_STATUSES]
                     + [len(mine), sum(1 for r in mine if rules.is_overdue(r, ctx.today))]})
    return {"rows": rows, "total": [sum(r["counts"][k] for r in rows) for k in range(len(OPEN_STATUSES) + 2)]}


OPEN_STATUSES = [IR.OPEN, IR.REVIEW, IR.ACTIONS]
REVIEW_HEADS = [dict(IR.STATUS_CHOICES)[s] for s in OPEN_STATUSES] + ["All open", "Overdue"]


def _repeated(ctx):
    first, recent = rules.last_12_months(incidents(ctx), ctx.today)
    groups = defaultdict(list)
    for r in recent:
        if r.category:
            groups[(r.category, str(r.area))].append(r.occurred_on)
    rows = [{"category": c, "area": a, "count": len(days), "latest": max(days)}
            for (c, a), days in groups.items() if len(days) >= REPEATED]
    return first, sorted(rows, key=lambda x: (-x["count"], x["category"], x["area"]))


def _excel(ctx, cards, tables, heads, trend, reviews, repeated):
    dash = lambda v: "Not tracked" if v is None else v  # noqa: E731
    scope = [["Period", ctx.label], ["Section", ctx.section.name if ctx.section else "All sections"],
             ["Section group", ctx.group.replace("_", "-").capitalize() or "All"], ["Counted by", "Date of incident, logged reports only"]]
    sheets = [("Figures", ["Figure", "Count"],
               scope + [[f"{c['m'].id} {c['m'].name}" + (" (as of today)" if c["now"] else ""), dash(c["res"].value)]
                        for c in cards]),
              ("Months", ["Month", "Incidents reported"], [[p["label"], dash(p["count"])] for p in trend])]
    for t in tables:
        sheets.append((t["title"], ["", *heads], [[r["name"], *map(dash, r["counts"])] for r in t["rows"]]
                       + [["Total", *map(dash, t["total"])]]))
    sheets.append(("Open reviews now", ["Review level", *REVIEW_HEADS],
                   [[r["name"], *r["counts"]] for r in reviews["rows"]] + [["Total", *reviews["total"]]]))
    sheets.append(("Repeated, 12 months", ["Category", "Area", "Reports", "Latest"],
                   [[r["category"], r["area"], r["count"], f"{r['latest']:%b %d, %Y}"] for r in repeated]))
    return _xlsx_response(f"Patient Safety counts {ctx.label}", sheets)


@never_cache
def page(request):
    from . import views_v2 as v

    v._guard_safety(request)
    ctx = v._ctx(request)
    cards = [v.card(m, ctx) for m in by_domain(SAFETY)]
    trend = v.month_series(v.REGISTRY["PS-01"], ctx)
    periods = _periods(ctx)
    heads = [c.label + (" (so far)" if c.start <= ctx.today < c.end else "") for c in periods]
    tables = [_distribution("By category", "category", CATEGORIES, periods),
              _distribution("By harm level", "harm", HARMS, periods),
              _distribution("By person affected", "person", PERSONS, periods)]
    reviews = _reviews(ctx)
    since, repeated = _repeated(ctx)
    filters = access_log.filters_text(request.GET)
    if request.GET.get("format") == "xlsx":
        v._log(request, AccessLog.EXPORT, "Patient Safety counts", filters)
        return _excel(ctx, cards, tables, heads, trend, reviews, repeated)
    v._log(request, AccessLog.VIEW, "Patient Safety", filters)
    now = in_period(ctx)
    return render(request, "dashboard/v2/safety.html", {
        **v._filters(request, ctx), "page": "safety", "tables": tables, "heads": heads,
        "period_cards": [c for c in cards if not c["now"]], "now_cards": [c for c in cards if c["now"]],
        "trend_chart": charts.line_chart(trend, "Incidents reported, last 12 months", "Reports",
                                         "Not tracked in these months"),
        "untracked": any(p["count"] is None for p in trend), "tracked_from": tracked_from(ctx),
        "unclassified": sum(1 for r in now or [] if rules.is_unclassified(r)),
        "reviews": reviews, "review_heads": REVIEW_HEADS, "repeated": repeated, "since": since,
        "repeated_from": REPEATED})
