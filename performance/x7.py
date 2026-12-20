"""X7 "Module tasks not done by the window close", filed by the system
(gap 2, owner decision 2026-12-01, Option B; 2a and 2b agreed).

Counted tasks: the rating forms a person was asked to fill in for someone
else (Form A or Form B, not their own self-assessment), the COSP Performance
Form, and the peer picking for their staff. Forms closed because of "no
working contact" or a conflict are not tasks left undone. One incident per
person per window (or per COSP period), with counts only, so no rater's
identity is shown. X7 applies to the supervisor track only: for anyone else
the filing is refused and skipped, so rank-and-file staff get no deduction.
The incident then follows the normal route (HR validates, the person
explains, the AO decides); nothing is deducted automatically."""

from collections import defaultdict
from datetime import date

from django.conf import settings

from django.core.exceptions import ValidationError
from django.utils import timezone

from . import raters, rules
from .models import DeductionCriterion, EvaluationPeriod as P, PeriodEvent, RaterAssignment as A

SOURCE = "unfinished module tasks at the window close"


def _criterion():
    return DeductionCriterion.objects.filter(code="X7", is_active=True).first()


def _open_forms(periods):
    """{rater: number of rating forms for others still open}."""
    out = defaultdict(int)
    for a in A.objects.filter(period__in=periods, status__in=A.LIVE, form__in=["A", "B"]).exclude(
            group=A.SELF).select_related("rater"):
        out[a.rater] += 1
    return out


def _words(forms, cosp, peers):
    parts = []
    if forms:
        parts.append(f"{forms} rating form(s) not submitted")
    if cosp:
        parts.append(f"{cosp} COSP Performance Form(s) not submitted")
    if peers:
        parts.append(f"peers not picked for {peers} staff member(s)")
    return "; ".join(parts)


def _file(person, day, what, where):
    from .deductions import file as file_deduction

    crit = _criterion()
    if crit is None:
        return None
    try:
        return file_deduction(None, None, person, crit, day, f"{where}: {what}.", crit.options()[0],
                              auto_source=SOURCE, today=day)
    except ValidationError:
        return None  # not on the supervisor track (or the COH): X7 does not apply


def file_for_window(window, today=None):
    """Called when HR closes a rating window. Returns the incidents filed."""
    today = today or timezone.localdate()
    periods = P.objects.filter(window=window).exclude(status=P.CANCELLED)
    forms = _open_forms(periods)
    peers = defaultdict(int)
    for period in periods.filter(period_type=P.SEMESTRAL).select_related("employee"):
        need = int(rules.num("peers_per_ratee", period))
        if raters.counted_peers(period).count() >= need:
            continue
        for sup in raters.immediate_supervisors(period.employee, period.end_date):
            if sup.pk != period.employee_id:
                peers[sup] += 1
    filed = []
    for person in set(forms) | set(peers):
        d = _file(person, today, _words(forms.get(person, 0), 0, peers.get(person, 0)), window.name)
        if d is not None:
            filed.append(d)
    return filed


def file_for_cosp_due(today=None):
    """Daily job: COSP periods whose forms were due (end + COSP rating days)
    and still had open tasks. Each period is checked once."""
    today = today or timezone.localdate()
    start = getattr(settings, "PM_X7_AUTO_FROM", date(2026, 12, 1))  # never back-files older periods
    filed = []
    qs = P.objects.filter(window=None).exclude(status__in=[P.PLANNED, P.CANCELLED]).select_related("employee")
    for period in qs:
        due = raters.due_date(period)
        if due >= today or due < start:
            continue
        if PeriodEvent.objects.filter(period=period, action="x7_checked").exists():
            continue
        forms = _open_forms([period])
        cosp = defaultdict(int)
        form = getattr(period, "cosp_form", None)
        if form is None or form.submitted_at is None:
            for sup in raters.immediate_supervisors(period.employee, period.end_date):
                cosp[sup] += 1
        where = f"{period.get_period_type_display()} of {period.employee.full_name}"
        here = 0
        for person in set(forms) | set(cosp):
            d = _file(person, today, _words(forms.get(person, 0), cosp.get(person, 0), 0), where)
            if d is not None:
                filed.append(d)
                here += 1
        rules.log(period, "x7_checked", None, f"{here} X7 incident(s) filed for unfinished tasks")
    return filed
