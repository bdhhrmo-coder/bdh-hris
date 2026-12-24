"""Review level, due dates, flags and the summary (F02 Rev 0 columns K, L, R, S and the Summary sheet). Same
logic as the F02 Excel, checked against its own results (testdata/f02_excel_cases.json); the system also skips
the holidays on the Holidays page. Everything is worked out when shown, never stored."""

from datetime import date, datetime, time, timedelta

from django.conf import settings
from django.utils import timezone

from employees.holidays import add_working_days

from .models import CATEGORIES, HARMS, PERSONS, IncidentReport as IR

RCA, UNIT_REVIEW, TREND = "RCA (PSC)", "Unit review", "Trend/ unit action"
OVERDUE, SIR_NEEDED = "Review overdue", "SIR needed"
LATE, HEAD_OVERDUE, NOT_CLASSIFIED = "Late report", "Unit Head comments overdue", "Not yet classified"

# AO-10 Section 5. The PSO confirms it: Severe is 5 when the harm is permanent; a non-patient incident is
# rated directly with A01 Table B.
SUGGESTED_SEVERITY = {"Death": 5, "Severe": 4, "Moderate": 3, "Mild": 2, "No harm": 1, "Near miss": 1}


def _rule(name):
    return settings.INCIDENT_RULES[name]


def review_level(r):
    if r.sentinel or (r.severity or 0) >= 4:
        return RCA
    if r.severity == 3:
        return UNIT_REVIEW
    return TREND if r.severity else ""


def review_due(r):
    level = review_level(r)
    if level == RCA:
        return r.received_on + timedelta(days=_rule("RCA_DAYS"))
    if level == UNIT_REVIEW:
        return add_working_days(r.received_on, _rule("UNIT_REVIEW_WORKING_DAYS"))
    return None


def days_open(r, today=None):
    return ((r.closed_on or today or timezone.localdate()) - r.received_on).days


def head_due(r):
    """Part E: one working day after the report was received."""
    return add_working_days(r.received_on, _rule("HEAD_WORKING_DAYS"))


def is_late(r):
    """F01 is due within 24 hours. A paper report counts from its date received (no time is kept)."""
    if r.source == IR.PAPER or r.occurred_time is None:
        return (r.received_on - r.occurred_on).days > 1
    happened = timezone.make_aware(datetime.combine(r.occurred_on, r.occurred_time))
    return (r.submitted_at or timezone.now()) - happened > timedelta(hours=_rule("REPORT_HOURS"))


def sir_needed(r):
    """F02: every RCA case. AO-09: also moderate harm or more where the review found a system cause."""
    if r.sir_no.strip():
        return False
    return review_level(r) == RCA or (r.system_cause == IR.YES and (r.severity or 0) >= 3)


def flags(r, today=None):
    if r.status == IR.NOT_LOGGED:
        return []
    today = today or timezone.localdate()
    out = []
    due = review_due(r)
    if due and r.status != IR.CLOSED and today > due:
        out.append(OVERDUE)
    if sir_needed(r):
        out.append(SIR_NEEDED)
    if r.is_logged and not r.severity:
        out.append(NOT_CLASSIFIED)
    if r.is_open and not r.pso_only and not r.head_comments and today > head_due(r):
        out.append(HEAD_OVERDUE)
    if is_late(r):
        out.append(LATE)
    return out


def needs_attention(r, today=None):
    """What counts as waiting for the PSO: a new report, or one with something the PSO must do."""
    return r.status == IR.SUBMITTED or bool({OVERDUE, SIR_NEEDED, NOT_CLASSIFIED} & set(flags(r, today)))


def missing_to_close(r):
    out = []
    if not r.category:
        out.append("the final category")
    if not r.harm:
        out.append("the harm level")
    if not r.severity:
        out.append("the A01 severity")
    if not r.closed_on:
        out.append("the date closed")
    if not r.feedback.strip():
        out.append("the feedback to the reporter")
    return out


# -- counting: the ONE place incidents are counted, for the Incident Summary and the Dashboard's Patient Safety tab

def logged_reports():
    """Reports with an IR number, any year. Reports waiting for the PSO or not logged are never counted."""
    return IR.objects.filter(status__in=IR.LOG_STATUSES)


def between(reports, start, end):
    """The reports whose DATE OF INCIDENT is from start to end, both included."""
    return [r for r in reports if start <= r.occurred_on <= end]


def is_open(r):
    return r.status != IR.CLOSED


def is_overdue(r, today=None):
    return OVERDUE in flags(r, today)


def is_unclassified(r):
    return not r.category or not r.harm


def last_12_months(reports, today):
    """(first day, the reports) of the 12 months the ROA Register uses."""
    first = today - timedelta(days=364)
    return first, between(reports, first, today)


def _by_month(reports, attr, names):
    rows = []
    for name in names:
        months = [0] * 12
        for r in reports:
            if getattr(r, attr) == name:
                months[r.occurred_on.month - 1] += 1
        rows.append({"name": name, "months": months, "total": sum(months)})
    total = [sum(r["months"][m] for r in rows) for m in range(12)]
    return {"rows": rows, "months": total, "total": sum(total)}


def summary(year, today=None):
    """F02 Summary sheet: logged reports only, counted by date of incident. Counts only."""
    today = today or timezone.localdate()
    logged = list(logged_reports())
    in_year = between(logged, date(year, 1, 1), date(year, 12, 31))
    first, recent = last_12_months(logged, today)
    return {
        "year": year,
        "tables": [("By category", _by_month(in_year, "category", CATEGORIES)),
                   ("By harm level", _by_month(in_year, "harm", HARMS)),
                   ("By person affected", _by_month(in_year, "person", PERSONS))],
        "in_year": len(in_year),
        "unclassified": sum(1 for r in in_year if is_unclassified(r)),
        "open": sum(1 for r in logged if is_open(r)),
        "overdue": sum(1 for r in logged if is_overdue(r, today)),
        "sentinel": sum(1 for r in in_year if r.sentinel),
        "rca": sum(1 for r in in_year if review_level(r) == RCA),
        "last12": [(c, n) for c in CATEGORIES if (n := sum(1 for r in recent if r.category == c))],
        "last12_from": first, "today": today,
    }


def parse_time(value):
    try:
        h, m = value.split(":")[:2]
        return time(int(h), int(m))
    except (ValueError, AttributeError):
        return None
