"""Homepage Stage 2 extra: the "My Requests" table (owner plan 2026-12-06, decision H5: no Reference column).

The person's OWN requests across the modules, newest first, each with its existing status wording and, while it
is still moving, the office it is waiting at, in one Status column ("Waiting: HR"; fix-r3 item 2, 2026-12-07,
accounts/stage.py). Worked out from the status the request already has and the step order the module already
uses (CLAUDE.md §6.2); nothing is stored and no rule changes. A person's name is never shown: only an office.
"""

from django.urls import reverse
from django.utils import timezone

from accounts.stage import pending_stage, stage_label

from attendance.models import AttendanceCorrectionRequest as AC
from cto.models import CTOClaim, CTOUsageApplication as CU
from datechange.models import DateChangeRequest as DC
from exchange.models import DutyExchangeRequest as EX
from leave.models import LeaveApplication as LA
from official_requests.models import OfficialRequest as OR

PER_TYPE = 6   # newest rows read from each module before they are merged


def _dates(start, end):
    if not start:
        return ""
    if not end or end == start:
        return f"{start:%b %d, %Y}"
    if start.year == end.year:
        return f"{start:%b %d} – {end:%b %d, %Y}"
    return f"{start:%b %d, %Y} – {end:%b %d, %Y}"


def _row(kind, what, dates, filed, obj, url):
    """Status follows the shared stage wording (fix-r3 item 2, accounts/stage.py): "Waiting: HR", ...,
    "Returned to employee", "Disapproved"."""
    stage = pending_stage(obj)
    if obj.status == "RETURNED":
        tone = "returned"
    elif stage:
        tone = "pending"
    elif obj.status in ("REJECTED", "CANCELLED", "CONSENT_DECLINED", "LAPSED"):
        tone = "closed"
    else:
        tone = "done"
    return {"kind": kind, "what": what, "dates": dates, "filed": filed, "status": stage or stage_label(obj),
            "stage": stage, "url": url, "tone": tone}


def my_recent_requests(me, user, limit=6):
    """The person's own requests, newest first (at most `limit`)."""
    if me is None:
        return []
    rows = []

    for a in LA.objects.filter(employee=me).select_related("leave_type").order_by("-submitted_at")[:PER_TYPE]:
        rows.append(_row("Leave", a.leave_type.name, a.dates_label, a.submitted_at, a,
                         reverse("leave:leave_detail", args=[a.pk])))

    for c in CU.standalone().filter(employee=me).order_by("-submitted_at")[:PER_TYPE]:
        rows.append(_row("CTO", "CTO use", _dates(c.start_date, c.end_date), c.submitted_at, c,
                         reverse("cto:cto_detail", args=[c.pk])))

    for c in (CTOClaim.objects.filter(employee=me, is_opening=False).exclude(status=CTOClaim.DRAFT)
              .prefetch_related("lines").order_by("-created_at")[:PER_TYPE]):
        days = sorted(line.work_date for line in c.lines.all())
        rows.append(_row("CTO claim", "Claim for work done", _dates(days[0], days[-1]) if days else "",
                         c.created_at, c, reverse("cto:claim_detail", args=[c.pk])))

    for x in (EX.objects.filter(employee_a=me) | EX.objects.filter(employee_b=me)).order_by("-filed_at")[:PER_TYPE]:
        row = _row("Exchange of Duty", "", _dates(min(x.date_a, x.date_b), max(x.date_a, x.date_b)),
                   x.filed_at, x, reverse("exchange:exchange_detail", args=[x.pk]))
        if x.status == EX.PENDING_CONSENT and x.employee_b_id == me.pk:
            row["status"] = row["stage"] = "Waiting: your consent"
        rows.append(row)

    for c in (AC.objects.filter(employee=me, correction_type=AC.FORMAL).prefetch_related("lines")
              .order_by("-submitted_at")[:PER_TYPE]):
        rows.append(_row("Attendance correction", "", c.dates_summary, c.submitted_at, c,
                         reverse("attendance:correction_detail", args=[c.pk])))

    for r in (OR.objects.filter(employee=me).select_related("batch").order_by("-submitted_at")[:PER_TYPE]):
        url = (reverse("official_requests:batch_detail", args=[r.batch_id]) if r.batch_id
               else reverse("official_requests:request_detail", args=[r.pk]))
        rows.append(_row(r.get_request_type_display(), "", _dates(r.start_date, r.end_date), r.submitted_at, r,
                         url))

    for d in (DC.objects.filter(employee=me).select_related("leave_application")
              .order_by("-submitted_at")[:PER_TYPE]):
        rows.append(_row("Date change", "Leave" if d.kind == DC.KIND_LEAVE else "CTO", d.new_dates_label,
                         d.submitted_at, d, reverse("datechange:detail", args=[d.pk])))

    from outonpass.availability import in_use

    if in_use():
        from outonpass.models import OutOnPass as OP

        for p in OP.objects.filter(employee=me).order_by("-filed_at")[:PER_TYPE]:
            rows.append(_row("Out-on-Pass", p.get_kind_display(), _dates(p.pass_date, None), p.filed_at, p,
                             reverse("outonpass:detail", args=[p.pk])))

    from joborders.availability import in_use as jo_in_use

    if jo_in_use():
        from joborders.models import JobOrder as JO

        for j in JO.objects.filter(employee=me).select_related("service_type").order_by("-filed_at")[:PER_TYPE]:
            rows.append(_row("Job Order", j.service_type.name, "", j.filed_at, j,
                             reverse("joborders:detail", args=[j.pk])))

    from vehicles.availability import in_use as veh_in_use

    if veh_in_use():
        from vehicles.models import VehicleRequest as VR

        for v in VR.objects.filter(employee=me, kind="SERVICE").order_by("-filed_at")[:PER_TYPE]:
            rows.append(_row("Vehicle Request", v.destination, _dates(timezone.localtime(v.depart_at).date(), None),
                             v.filed_at, v, reverse("vehicles:detail", args=[v.pk])))

    rows.sort(key=lambda r: r["filed"], reverse=True)
    return rows[:limit]
