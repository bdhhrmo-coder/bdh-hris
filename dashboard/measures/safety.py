"""
Patient Safety figures (PS): the Dashboard's view of the incident reports (Athan's brief of 2026-12-24).

Nothing is counted here in its own way: which reports count, the date used, open, overdue, RCA and "SIR
needed" all come from incidents/rules.py, the same functions the Incident Summary uses, so the two pages can
never disagree. Counts only, no percentages (the numbers are small) and no target. Confidential: see
SAFETY in base.py and permissions.can_view_safety.
"""

from collections import Counter

from .base import SAFETY, WATCH, Measure, Result, register


def incidents(ctx):
    """Logged reports of every year, limited to the Section and group filters."""
    from incidents import rules

    if "incidents" not in ctx.cache:
        ctx.cache["incidents"] = list(rules.logged_reports().select_related("section", "unit"))
    ids = ctx.section_ids()
    return [r for r in ctx.cache["incidents"] if ids is None or r.section_id in ids]


def tracked_from(ctx):
    """First day Kaagapay took incident reports: the start date in the settings, else the oldest report."""
    from incidents.availability import start_date

    incidents(ctx)
    return start_date() or min((r.occurred_on for r in ctx.cache["incidents"]), default=ctx.today)


def in_period(ctx):
    """The period's reports by date of incident, or None when the period has no figure: it is still ahead, or it
    ended before Kaagapay took incident reports (that is "not tracked", never zero)."""
    from incidents import rules

    key = ("incidents_in_period",)
    if key not in ctx.cache:
        found = rules.between(incidents(ctx), ctx.start, ctx.end)
        missing = ctx.start > ctx.today or ctx.end < tracked_from(ctx)
        ctx.cache[key] = None if missing and not found else found
    return ctx.cache[key]


NOT_TRACKED = "not tracked in this period"


def _period(pick, note=None):
    def compute(ctx):
        reports = in_period(ctx)
        if reports is None:
            return Result(note=NOT_TRACKED)
        rows = [r for r in reports if pick(r)]
        return Result(len(rows), note=note(rows, reports) if note else "")
    return compute


def _now(pick, note=None):
    def compute(ctx):
        rows = [r for r in incidents(ctx) if pick(r, ctx.today)]
        return Result(len(rows), note=note(rows) if note else "")
    return compute


COLUMNS = ["IR No.", "Date of incident", "Area", "Category", "Harm level", "A01 severity", "Status", "Review due"]


def _records(pick, period=True):
    """Which reports, never what they say. Each opens the report itself, which checks access again."""
    from incidents import rules

    def records(ctx):
        from django.urls import reverse

        found = (in_period(ctx) or []) if period else incidents(ctx)
        found = [r for r in found if (pick(r) if period else pick(r, ctx.today))]
        rows = []
        for r in sorted(found, key=lambda r: (r.occurred_on, r.pk), reverse=True):
            due = rules.review_due(r)
            rows.append({"cells": [r.ir_no, f"{r.occurred_on:%b %d, %Y}", str(r.area),
                                   r.category or "Not yet classified", r.harm or "Not yet classified",
                                   r.severity or "", r.get_status_display(), f"{due:%b %d, %Y}" if due else ""],
                         "link": reverse("incidents:detail", args=[r.pk])})
        return COLUMNS, rows
    return records


def _all(r):
    return True


def _serious(r):
    return r.is_serious


def _rca(r):
    from incidents import rules

    return rules.review_level(r) == rules.RCA


def _late(r):
    from incidents import rules

    return rules.is_late(r)


def _open(r, today):
    from incidents import rules

    return rules.is_open(r)


def _overdue(r, today):
    from incidents import rules

    return rules.is_overdue(r, today)


def _sir(r, today):
    from incidents import rules

    return rules.sir_needed(r)


def _serious_note(rows, _):
    harm = Counter(r.harm or r.initial_harm for r in rows)
    return f"{harm['Severe']} severe, {harm['Death']} death; {sum(r.sentinel for r in rows)} sentinel"


def _rca_note(rows, _):
    from incidents import rules

    still = sum(1 for r in rows if rules.is_open(r))
    return f"{still} open, {len(rows) - still} closed"


LIVE = "Live only (always as of now)"
SOURCE = "Incident reports (logged)"
LIVE_PERIOD = "Live (when the page loads); never saved"

register(
    Measure("PS-01", "Incidents reported", SAFETY, "Logged incident reports whose incident happened in the period.",
            "Count of reports with an IR number, by date of incident. Same count as the Incident Summary.", SOURCE,
            refresh=LIVE_PERIOD, compute=_period(_all), records=_records(_all)),
    Measure("PS-02", "Severe harm, death or sentinel", SAFETY, "The most serious incidents in the period.",
            "PS-01 where the harm level is Severe or Death, or the event is sentinel. Until the PSO classifies a "
            "report, the reporter's first harm assessment is used.", SOURCE, refresh=LIVE_PERIOD,
            compute=_period(_serious, _serious_note), records=_records(_serious)),
    Measure("PS-03", "RCA cases", SAFETY, "Incidents in the period that need a root cause analysis.",
            "PS-01 where the event is sentinel or the A01 severity is 4 or 5.", SOURCE, refresh=LIVE_PERIOD,
            compute=_period(_rca, _rca_note), records=_records(_rca)),
    Measure("PS-04", "Late reports", SAFETY, "Incidents in the period reported more than 24 hours after they happened.",
            "PS-01 with the Late report flag of the Incident Log.", SOURCE, refresh=LIVE_PERIOD,
            compute=_period(_late, lambda rows, base: f"of {len(base)} reported"), records=_records(_late)),
    Measure("PS-05", "Open incident reports", SAFETY, "Logged reports not yet closed, from any year.",
            "Count of reports with status Open, Under review or Actions ongoing.", SOURCE, refresh=LIVE,
            point_in_time=True, compute=_now(_open), records=_records(_open, period=False)),
    Measure("PS-06", "Reviews overdue", SAFETY, "Open reports past their review due date, from any year.",
            "Count of reports with the Review overdue flag (RCA: 30 days; unit review: 7 working days).", SOURCE,
            refresh=LIVE, point_in_time=True, problem_level=WATCH, compute=_now(_overdue),
            records=_records(_overdue, period=False)),
    Measure("PS-07", "SIR still needed", SAFETY, "Reports that need an SIR (AO-09) and have no SIR number yet.",
            "Count of reports with the SIR needed flag of the Incident Log, from any year.", SOURCE, refresh=LIVE,
            point_in_time=True, problem_level=WATCH, compute=_now(_sir), records=_records(_sir, period=False)),
)
