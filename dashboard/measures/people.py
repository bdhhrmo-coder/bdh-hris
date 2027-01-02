"""Domains 2, 3 and 6: Recruitment and Onboarding (RC), Performance and
Development (PM, LD), Compliance and Governance (CG)."""

from datetime import timedelta

from django.urls import reverse

from .base import Measure, Result, pct, register


# RC-01 ------------------------------------------------------------------------

def contracts_ending(ctx):
    """Current COSP contract periods ending within the threshold with no later period entered."""
    from dashboard import store
    from outonpass.models import CospContractPeriod

    days = store.get_int("attention.contract_days", ctx.as_of, 60)
    horizon = ctx.as_of + timedelta(days=days)
    active = ctx.employee_ids()
    live = CospContractPeriod.objects.filter(voided_at__isnull=True)
    ending = live.filter(end_date__range=(ctx.as_of, horizon), employee_id__in=active).select_related("employee")
    later = set(live.filter(end_date__gt=horizon).values_list("employee_id", flat=True))
    return [c for c in ending.order_by("end_date") if c.employee_id not in later]


def rc01(ctx):
    rows = contracts_ending(ctx)
    return Result(value=len(rows), count=len(rows), note="with no next contract period entered")


def rc01_records(ctx):
    return ["Employee", "Contract ends"], [
        {"cells": [str(c.employee), c.end_date], "link": reverse("employees:employee_detail", args=[c.employee_id])}
        for c in contracts_ending(ctx)]


# PM ---------------------------------------------------------------------------

def _periods(ctx):
    from performance.models import EvaluationPeriod as P

    qs = P.objects.exclude(status__in=[P.CANCELLED, P.PLANNED]).filter(end_date__range=(ctx.start, ctx.end))
    return ctx.scope_employees(qs)


def pm01(ctx):
    from performance.models import EvaluationPeriod as P

    qs = _periods(ctx)
    due = qs.count()
    final = qs.filter(status=P.FINAL).count()
    return Result(value=pct(final, due), count=final, base=due, note=f"{final} of {due} evaluations final")


def pm01_records(ctx):
    cols = ["Employee", "Period", "Ends", "Status"]
    return cols, [{"cells": [str(p.employee), p.get_period_type_display(), p.end_date, p.get_status_display()],
                   "link": reverse("performance:period", args=[p.pk])}
                  for p in _periods(ctx).select_related("employee").order_by("end_date")]


def _overdue_raters(ctx):
    from performance.models import RaterAssignment as A

    qs = A.objects.filter(status__in=A.LIVE, due_on__lt=ctx.as_of)
    return ctx.scope_employees(qs, field="period__employee")


def pm02(ctx):
    n = _overdue_raters(ctx).count()
    return Result(value=n, count=n)


def pm02_records(ctx):
    """Rater names are confidential for peer/subordinate groups, so the list
    shows the rater group and due date only, never who rates whom."""
    from collections import Counter

    c = Counter((a.get_group_display(), a.due_on) for a in _overdue_raters(ctx))
    return ["Rater group", "Due on", "Forms overdue"], [
        {"cells": [g, d, n], "link": ""} for (g, d), n in sorted(c.items(), key=lambda x: x[0][1])]


def pm03(ctx):
    from performance import monitoring, scoring
    from performance.models import EvaluationPeriod as P

    periods = [p for p in _periods(ctx).filter(status__in=[P.RELEASED, P.FINAL]) if p.tpe_total is not None]
    small = monitoring.min_n()
    if len(periods) < small:
        return Result(note=f"Shown only for {small} or more released ratings (privacy).")
    bands = {}
    for p in periods:
        b = scoring.description(p.tpe_total, p)
        bands[b] = bands.get(b, 0) + 1
    br = [(b, bands.get(b, 0) if bands.get(b, 0) >= small or bands.get(b, 0) == 0 else f"fewer than {small}")
          for b in scoring.DESCRIPTIONS]
    return Result(value=len(periods), count=len(periods), note="released or final ratings", breakdown=br)


def _plans(ctx):
    from performance.models import DevPlan

    return ctx.scope_employees(DevPlan.objects.filter(period__in=_periods(ctx)), field="period__employee")


def pm04(ctx):
    from performance.models import DevPlan

    qs = _plans(ctx)
    total = qs.count()
    agreed = qs.exclude(status=DevPlan.DRAFT).count()
    return Result(value=pct(agreed, total), count=agreed, base=total)


def pm05_qs(ctx):
    from performance.models import DevCheckin

    qs = DevCheckin.objects.filter(planned_on__range=(ctx.start, ctx.end)).filter(status=DevCheckin.MISSED)
    return ctx.scope_employees(qs, field="goal__plan__period__employee")


def pm05(ctx):
    n = pm05_qs(ctx).count()
    return Result(value=n, count=n)


def pm05_records(ctx):
    return ["Employee", "Planned on", "Status"], [
        {"cells": [str(k.goal.plan.period.employee), k.planned_on, k.get_status_display()
                   if hasattr(k, "get_status_display") else k.status],
         "link": reverse("performance:plan", args=[k.goal.plan_id])}
        for k in pm05_qs(ctx).select_related("goal__plan__period__employee")]


# CG-01 ------------------------------------------------------------------------

def missing_uploads(ctx):
    """Open requests whose mandatory documents are not uploaded yet."""
    from dashboard import processing
    from documents.models import DocumentRequirement
    from documents.requirements import requirement_status_for

    if not DocumentRequirement.objects.filter(is_mandatory=True).exists():
        return []
    model_of = _models()
    out = []
    for t in ctx.tracks():
        seg = processing.open_segment(t)
        if seg is None or t.type_code not in model_of:
            continue
        obj = model_of[t.type_code].objects.filter(pk=t.pk).first()
        if obj is None:
            continue
        missing = [r["label"] for r in requirement_status_for(obj) if r["is_mandatory"] and not r["satisfied"]]
        if missing:
            out.append((t, missing))
    return out


def _models():
    from attendance.models import AttendanceCorrectionRequest
    from cto.models import CTOClaim, CTOUsageApplication
    from exchange.models import DutyExchangeRequest
    from leave.models import LeaveApplication
    from official_requests.models import OfficialRequest

    return {"LEAVE": LeaveApplication, "CTO_USE": CTOUsageApplication, "CTO_CLAIM": CTOClaim,
            "EXCHANGE": DutyExchangeRequest, "CORRECTION": AttendanceCorrectionRequest,
            "OFFICIAL": OfficialRequest}


def cg01(ctx):
    rows = missing_uploads(ctx)
    return Result(value=len(rows), count=len(rows), note="open requests")


def cg01_records(ctx):
    return ["Request", "Missing"], [{"cells": [t.label, ", ".join(m)], "link": t.link}
                                    for t, m in missing_uploads(ctx)]


register(
    Measure("RC-01", "COSP contracts ending", "recruitment",
            "COSP staff whose contract ends soon with no next contract period entered.",
            "Active COSP staff whose current contract period (not voided) ends within the threshold in Settings "
            "(default 60 days) and who have no later period.", "COSP contract periods (Out-on-Pass setup)",
            point_in_time=True, problem_level="WATCH", compute=rc01, records=rc01_records),
    Measure("RC-02", "Time to fill", "recruitment", "Days from vacancy posting to assumption of duty.",
            "Median days from posting to assumption.", "None yet", unit="days", needs="Recruitment"),
    Measure("RC-03", "Applicants per vacancy", "recruitment", "Applicants received per vacancy posted.",
            "Applicants / vacancies posted.", "None yet", needs="Recruitment"),
    Measure("RC-04", "Onboarding completion", "recruitment", "New hires with every onboarding step done.",
            "New hires with all steps done / new hires x 100.", "None yet", unit="%",
            needs="Recruitment and onboarding"),
    Measure("PM-01", "Evaluation completion", "talent", "Evaluation periods ending in the period that are final.",
            "Final evaluation periods / periods ending in the period (not cancelled or planned) x 100.",
            "Performance evaluation periods", unit="%", better="higher", target_key="target.PM-01",
            compute=pm01, records=pm01_records),
    Measure("PM-02", "Overdue rater forms", "talent", "Rater forms still to do after their due date.",
            "Rater assignments To do or In progress with a due date before the day.", "Performance rater assignments",
            point_in_time=True, problem_level="WATCH", compute=pm02, records=pm02_records),
    Measure("PM-03", "Rating distribution", "talent", "Released ratings by performance description.",
            "Count of released or final ratings per description; groups under the privacy minimum are hidden.",
            "Performance evaluation periods", compute=pm03, records=None),
    Measure("PM-04", "Development plans agreed", "talent", "Development plans past the draft stage.",
            "Plans agreed or closed / plans for periods ending in the period x 100.", "Development plans",
            unit="%", better="higher", target_key="target.PM-04", compute=pm04, records=None),
    Measure("PM-05", "Missed development check-ins", "talent", "Check-ins planned in the period and marked missed.",
            "Count of development check-ins planned in the period with status Missed.", "Development check-ins",
            problem_level="WATCH", compute=pm05, records=pm05_records),
    Measure("LD-01", "Training hours per employee", "talent", "Training hours attended per active employee.",
            "Hours attended / active staff.", "None yet (Activities has invites, not attendance)", unit="hours",
            needs="Learning and Development"),
    Measure("LD-02", "Competency gaps", "talent", "Staff below the required level of a competency.",
            "Count of staff-competency pairs below the required level.", "None yet",
            needs="Learning and Development"),
    Measure("CG-01", "Requests missing required uploads", "compliance",
            "Open requests whose mandatory supporting documents are not uploaded.",
            "Open requests where a mandatory document requirement is not satisfied.",
            "Document requirements, uploaded documents", point_in_time=True, problem_level="WATCH",
            compute=cg01, records=cg01_records),
    Measure("CG-02", "Licenses and certificates expiring", "compliance",
            "Staff whose license or certificate expires within 90 days or has expired.",
            "Count of active staff with a license valid-until date within 90 days or past.", "None yet",
            needs="License register"),
    Measure("CG-03", "201 file completeness", "compliance", "Staff whose 201 file has every required document.",
            "Staff with all required 201 documents / active staff x 100.", "None yet", unit="%",
            needs="201 file checklist"),
)
