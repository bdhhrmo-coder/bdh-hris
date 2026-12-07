"""Homepage Stage 2 extra: the "My Requests" table (owner plan 2026-12-06, decision H5: no Reference column).

The person's OWN requests across the modules, newest first, each with its existing status wording and, while it
is still moving, the OFFICE it is waiting at ("Now with"). The office is worked out from the status the request
already has and the step order the module already uses (CLAUDE.md §6.2); nothing is stored and no rule changes.
A person's name is never shown: only an office ("HR", "Administrative Officer", ...).
"""

from django.urls import reverse

from accounts.models import RoleAssignment as R
from attendance.models import AttendanceCorrectionRequest as AC
from cto.models import CTOClaim, CTOUsageApplication as CU
from datechange.models import DateChangeRequest as DC
from exchange.models import DutyExchangeRequest as EX
from leave.models import LeaveApplication as LA
from official_requests.models import OfficialRequest as OR

UNIT_HEAD = "Unit Head"
SECTION_HEAD = "Section Head"
HR = "HR"
AO = "Administrative Officer"
COH = "Chief of Hospital"
CAPITOL = "the Capitol"
RETURNED_TO_YOU = "You (returned for correction)"

PER_TYPE = 6   # newest rows read from each module before they are merged


def _dates(start, end):
    if not start:
        return ""
    if not end or end == start:
        return f"{start:%b %d, %Y}"
    if start.year == end.year:
        return f"{start:%b %d} – {end:%b %d, %Y}"
    return f"{start:%b %d, %Y} – {end:%b %d, %Y}"


class _Offices:
    """The person's own first and AO-level offices, worked out once per page from the shared lookup
    (leave/permissions.py endorsers_for: unit head, else section head, else the AO, else the COH)."""

    def __init__(self, me):
        from leave.permissions import _section_level_endorsers, _unit_level_endorsers

        self.is_coh = me.has_role(R.CHIEF_OF_HOSPITAL)
        self.is_ao = me.has_role(R.ADMINISTRATIVE_OFFICER)
        self.ao = COH if self.is_ao else AO          # the AO's own request: the COH takes the AO step
        if self.is_coh:
            self.first = HR                          # the COH's own requests are recorded by HR
        elif _unit_level_endorsers([me]):
            self.first = UNIT_HEAD
        elif _section_level_endorsers([me]):
            self.first = SECTION_HEAD
        else:
            self.first = self.ao                     # a section head goes to the AO; the AO to the COH


def _chain(status, o, *, after_hr=None, capitol=False):
    """Office for the usual chain: Supervisor step(s) -> HR -> AO -> COH (-> Capitol)."""
    return {
        "SUBMITTED": o.first,
        "ENDORSED_BY_UNIT_HEAD": SECTION_HEAD,
        "ENDORSED_BY_SUPERVISOR": HR,
        "PROCESSED_BY_HR": after_hr or o.ao,
        "RECOMMENDED_BY_AO": COH,
        "FOR_CAPITOL_APPROVAL": CAPITOL if capitol else None,
        "FORWARDED_TO_CAPITOL": CAPITOL if capitol else None,
        "RETURNED": RETURNED_TO_YOU,
    }.get(status)


def _row(kind, what, dates, filed, status_label, stage, url, status):
    if status in ("RETURNED",):
        tone = "returned"
    elif stage:
        tone = "pending"
    elif status in ("REJECTED", "CANCELLED", "CONSENT_DECLINED", "LAPSED"):
        tone = "closed"
    else:
        tone = "done"
    return {"kind": kind, "what": what, "dates": dates, "filed": filed, "status": status_label,
            "stage": stage, "url": url, "tone": tone}


def my_recent_requests(me, user, limit=6):
    """The person's own requests, newest first (at most `limit`)."""
    if me is None:
        return []
    o = _Offices(me)
    rows = []

    for a in LA.objects.filter(employee=me).select_related("leave_type").order_by("-submitted_at")[:PER_TYPE]:
        if a.status == LA.SUBMITTED and a.route == LA.ROUTE_REGULAR and o.is_coh:
            stage = HR
        else:
            stage = _chain(a.status, o, capitol=True)
        rows.append(_row("Leave", a.leave_type.name, a.dates_label, a.submitted_at, a.status_label, stage,
                         reverse("leave:leave_detail", args=[a.pk]), a.status))

    for c in CU.standalone().filter(employee=me).order_by("-submitted_at")[:PER_TYPE]:
        rows.append(_row("CTO", "CTO use", _dates(c.start_date, c.end_date), c.submitted_at,
                         c.get_status_display(), _chain(c.status, o), reverse("cto:cto_detail", args=[c.pk]),
                         c.status))

    for c in (CTOClaim.objects.filter(employee=me, is_opening=False).exclude(status=CTOClaim.DRAFT)
              .prefetch_related("lines").order_by("-created_at")[:PER_TYPE]):
        days = sorted(line.work_date for line in c.lines.all())
        stage = (c.get_current_step_display() if c.status == CTOClaim.PENDING and c.current_step
                 else RETURNED_TO_YOU if c.status == CTOClaim.RETURNED else None)
        rows.append(_row("CTO claim", "Claim for work done", _dates(days[0], days[-1]) if days else "",
                         c.created_at, c.get_status_display(), stage,
                         reverse("cto:claim_detail", args=[c.pk]), c.status))

    for x in (EX.objects.filter(employee_a=me) | EX.objects.filter(employee_b=me)).order_by("-filed_at")[:PER_TYPE]:
        if x.status == EX.PENDING_CONSENT:
            stage = "You (your consent)" if x.employee_b_id == me.pk else "Your exchange partner (consent)"
        elif x.status == EX.SUBMITTED:
            stage = "Supervisor / Unit Head"
        elif x.status == EX.ENDORSED_BY_ONE_UNIT_HEAD:
            stage = "The other Unit Head"
        elif x.status == EX.RETURNED and x.employee_a_id != me.pk:
            stage = "Your exchange partner (returned)"
        else:
            stage = _chain(x.status, o)
        rows.append(_row("Exchange of Duty", "", _dates(min(x.date_a, x.date_b), max(x.date_a, x.date_b)),
                         x.filed_at, x.get_status_display(), stage,
                         reverse("exchange:exchange_detail", args=[x.pk]), x.status))

    for c in (AC.objects.filter(employee=me, correction_type=AC.FORMAL).prefetch_related("lines")
              .order_by("-submitted_at")[:PER_TYPE]):
        stage = {AC.SUBMITTED: "ICTU" if c.validator == AC.VALIDATOR_ICTU else HR,
                 AC.VALIDATED: o.ao, AC.ENDORSED_BY_SUPERVISOR: HR, AC.PROCESSED_BY_HR: o.ao,
                 AC.RETURNED: RETURNED_TO_YOU}.get(c.status)
        rows.append(_row("Attendance correction", "", c.dates_summary, c.submitted_at, c.get_status_display(),
                         stage, reverse("attendance:correction_detail", args=[c.pk]), c.status))

    for r in (OR.objects.filter(employee=me).select_related("batch").order_by("-submitted_at")[:PER_TYPE]):
        if r.batch_id:
            # A group request: its route depends on who filed it (CLAUDE.md §6.2); the step is not named here.
            stage = "In approval (group request)" if r.status not in OR.TERMINAL_STATUSES else None
            if r.status == OR.RETURNED:
                stage = "The filer (returned)"
            url = reverse("official_requests:batch_detail", args=[r.batch_id])
        else:
            if r.recorded_only and r.status == OR.SUBMITTED:
                stage = HR
            elif r.request_type == OR.TRAVEL and r.status == OR.ENDORSED_BY_SUPERVISOR:
                stage = o.ao                       # a Local Official Errand: the AO approves (F59)
            else:
                stage = _chain(r.status, o, capitol=True)
            url = reverse("official_requests:request_detail", args=[r.pk])
        rows.append(_row(r.get_request_type_display(), "", _dates(r.start_date, r.end_date), r.submitted_at,
                         r.status_label, stage, url, r.status))

    for d in (DC.objects.filter(employee=me).select_related("leave_application")
              .order_by("-submitted_at")[:PER_TYPE]):
        if d.status == DC.SUBMITTED and d.kind == DC.KIND_LEAVE and o.is_coh \
                and d.leave_application.route == LA.ROUTE_REGULAR:
            stage = HR
        else:
            stage = _chain(d.status, o)
        rows.append(_row("Date change", "Leave" if d.kind == DC.KIND_LEAVE else "CTO", d.new_dates_label,
                         d.submitted_at, d.status_label, stage, reverse("datechange:detail", args=[d.pk]),
                         d.status))

    from outonpass.availability import in_use

    if in_use():
        from outonpass.models import OutOnPass as OP

        for p in OP.objects.filter(employee=me).order_by("-filed_at")[:PER_TYPE]:
            if p.status == OP.SUBMITTED:
                stage = HR if p.recorded_only else o.first
            elif p.status == OP.ENDORSED:
                stage = o.ao if p.kind == OP.ORDINARY else COH
            elif p.status == OP.RETURNED:
                stage = RETURNED_TO_YOU
            else:
                stage = None
            rows.append(_row("Out-on-Pass", p.get_kind_display(), _dates(p.pass_date, None), p.filed_at,
                             p.get_status_display(), stage, reverse("outonpass:detail", args=[p.pk]), p.status))

    rows.sort(key=lambda r: r["filed"], reverse=True)
    return rows[:limit]
