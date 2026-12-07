"""Deductions (PMS step 5; CLAUDE.md §13C, rebuilt 2026-11-26).

Route: anyone files with evidence (never about themselves) -> another HR
Processor/Administrator validates -> the employee explains within the
explanation window -> the AO approves or dismisses (the COH when the AO is the
employee or the filer) -> the employee may ask for a review within the review
window: HR review -> AO endorses (an HR Administrator when the AO approved
it) -> the COH decides -> otherwise Final when the window closes.
Only Final deductions dated inside a period count; per-criterion caps first,
then the period cap (scoring.py)."""

from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from accounts.models import RoleAssignment as R
from employees.holidays import add_working_days
from notifications.services import notify

from . import rules
from .models import CriterionChange, Deduction as D, DeductionCriterion, DeductionEvent, EvaluationPeriod as P

URL = "/performance/incidents/"


def _log(d, action, user, note=""):
    DeductionEvent.objects.create(deduction=d, action=action, note=(note or "")[:500], user=user)


def _ao_list(exclude):
    from leave.permissions import employees_with_role

    ids = {e.pk for e in exclude}
    aos = [e for e in employees_with_role(R.ADMINISTRATIVE_OFFICER) if e.pk not in ids]
    if aos:
        return aos
    return [e for e in employees_with_role(R.CHIEF_OF_HOSPITAL) if e.pk not in ids]


def _step_people(d, role):
    """Who acts next on a deduction review (gap 1, owner decision 2026-12-01):
    never the employee or the filer."""
    from leave.permissions import employees_with_role, hr_employees

    parties = {d.employee_id, d.filed_by_id}
    if role == "HR":
        people = hr_employees()
    elif role == "HR_ADMIN":
        people = employees_with_role(R.HR_ADMINISTRATOR)
    elif role == "AO":
        people = employees_with_role(R.ADMINISTRATIVE_OFFICER)
    else:
        people = employees_with_role(R.CHIEF_OF_HOSPITAL)
    return [e for e in people if e.pk not in parties]


def decider_ok(acting, d):
    """The AO approves; the COH when the AO is the employee or the filer."""
    ao_involved = any(p.has_role(R.ADMINISTRATIVE_OFFICER) for p in (d.employee, d.filed_by))
    if ao_involved:
        return rules.is_coh(acting) and acting.pk not in (d.employee_id, d.filed_by_id)
    return rules.is_ao(acting) and acting.pk not in (d.employee_id, d.filed_by_id)


def usable_criteria(employee):
    track = rules.track_for(employee, timezone.localdate())
    qs = DeductionCriterion.objects.filter(is_active=True).exclude(points_options="")
    if track != P.SUPERVISOR:
        qs = qs.exclude(applies_to=DeductionCriterion.SUPERVISOR)
    return qs


def mr_filing_days():
    return int(getattr(settings, "PM_MR_FILING_DAYS", 15))


def remedy_last_day(received_on):
    """Last day to file a motion for reconsideration or an appeal: 15 calendar days from receipt
    (settings.PM_MR_FILING_DAYS); a last day on a Saturday, Sunday or holiday moves to the next working day
    (BDH-ADM-HR-04 Rev 2 §5.8; holidays as kept on the Holidays page)."""
    from employees.holidays import is_working_day

    last_day = received_on + timedelta(days=mr_filing_days())
    while not is_working_day(last_day):
        last_day += timedelta(days=1)
    return last_day


def mr_period_error(received_on, today, what="decision"):
    """Owner decisions 2026-12-06 (4B) and 2026-12-07 (4 = A; BDH-ADM-HR-04 Rev 2 §7.8.1): a decision counts only
    once the period for a motion for reconsideration or an appeal has run out with neither filed."""
    if received_on is None:
        raise ValidationError(f"Give the date the employee received the {what}, so the system can check that "
                              f"the period to file a Motion for Reconsideration or an appeal has run out.")
    if received_on > today:
        raise ValidationError(f"The date the {what} was received cannot be in the future.")
    last_day = remedy_last_day(received_on)
    if today <= last_day:
        raise ValidationError(f"The employee may still file a Motion for Reconsideration or an appeal until "
                              f"{last_day:%b %d, %Y} ({mr_filing_days()} days from receipt of the {what}). It is "
                              f"not final yet. File this incident after that date.")


def finality_error(employee, mr_status, received_on, today):
    """Owner decision 2026-12-07 (4 = A). Regular staff: no remedy filed, or MR denied, counts only after the
    period lapses (a CSC appeal is still open after a denied MR, §7.9.1). COSP: no MR filed counts after the
    period; the COH's denial of the MR is final (§7.9.2; the COSP IRR's further remedies to be confirmed).
    An appeal decided against the employee with finality counts at once."""
    if mr_status not in (D.MR_NONE, D.MR_DENIED, D.MR_APPEAL):
        raise ValidationError("Only a final decision counts: say whether a Motion for Reconsideration or an "
                              "appeal was filed. A decision with an MR or appeal still pending, or granted, "
                              "cannot be filed.")
    if mr_status == D.MR_NONE:
        mr_period_error(received_on, today)
    elif mr_status == D.MR_DENIED and employee.employment_status != employee.EMPLOYMENT_STATUS_COSP:
        mr_period_error(received_on, today, what="resolution denying the MR")


@transaction.atomic
def file(acting, user, employee, criterion, incident_date, description, points, evidence_ref="", final_ref="",
         auto_source="", today=None, mr_status="", received_on=None):
    if acting is not None and acting.pk == employee.pk:
        raise ValidationError("You cannot file a deduction about yourself.")
    if not criterion.is_active or not criterion.points_options:
        raise ValidationError("That criterion is not in use.")
    if criterion.applies_to == DeductionCriterion.SUPERVISOR and \
            rules.track_for(employee, incident_date) != P.SUPERVISOR:
        raise ValidationError("That criterion applies to supervisors only.")
    points = Decimal(str(points))
    if points not in criterion.options():
        raise ValidationError(f"Points must be one of {criterion.points_options}.")
    if not (description or "").strip():
        raise ValidationError("Describe what happened.")
    if not auto_source and not (evidence_ref or "").strip():
        raise ValidationError("Give the evidence (a reference; files can be attached after filing).")
    if criterion.needs_final_ref and not (final_ref or "").strip():
        raise ValidationError("This criterion needs the final decision's reference.")
    today = today or timezone.localdate()
    if criterion.needs_final_ref:
        finality_error(employee, mr_status, received_on, today)
    if incident_date > today:
        raise ValidationError("The incident date cannot be in the future.")
    d = D.objects.create(employee=employee, criterion=criterion, incident_date=incident_date,
                         description=description.strip(), evidence_ref=(evidence_ref or "").strip(),
                         final_decision_ref=(final_ref or "").strip(), points=points,
                         mr_status=mr_status if criterion.needs_final_ref else "",
                         decision_received_on=received_on if criterion.needs_final_ref and mr_status != D.MR_APPEAL else None,
                         filed_by=acting if acting is not None else employee, auto_source=auto_source)
    _log(d, "file", user, auto_source)
    from leave.permissions import hr_employees

    notify([h for h in hr_employees() if h.pk not in (employee.pk, d.filed_by_id)],
           f"A performance incident was filed about {employee.full_name}: please validate.", URL)
    return d


@transaction.atomic
def validate(acting, user, d, approve, note="", points=None, in_attendance=False):
    if d.status != D.FILED:
        raise ValidationError("Not waiting for validation.")
    if not rules.is_hr(acting) or acting.pk in (d.employee_id, d.filed_by_id):
        raise ValidationError("Another HR person validates (never the filer or the employee).")
    if not approve:
        if not (note or "").strip():
            raise ValidationError("Type the reason for dismissing it.")
        d.status = D.DISMISSED
        d.save(update_fields=["status"])
        _log(d, "dismiss_hr", user, note)
        notify([d.employee, d.filed_by], f"The performance incident about {d.employee.full_name} was dismissed at "
                                         "validation.", URL)
        return d
    if points is not None and Decimal(str(points)) != d.points:
        points = Decimal(str(points))
        if points not in d.criterion.options():
            raise ValidationError(f"Points must be one of {d.criterion.points_options}.")
        if not (note or "").strip():
            raise ValidationError("Type the reason for changing the points.")
        d.points = points
    if in_attendance and d.criterion.code == "R7":
        # v1.1 §5.4: R7 resting on absences already counted under Attendance is shown, not deducted again.
        d.in_attendance = True
        note = ((note or "") + " [rests on absences already counted under Attendance]").strip()
    d.status = D.VALIDATED
    d.explanation_due = add_working_days(timezone.localdate(), int(rules.number_for("explanation_days")))
    d.save(update_fields=["status", "points", "explanation_due", "in_attendance"])
    _log(d, "validate", user, note)
    notify(d.employee, f"A performance incident was filed about you ({d.criterion}). You may explain by "
                       f"{d.explanation_due:%b %d, %Y}.", URL)
    return d


def explain(acting, user, d, text):
    if acting.pk != d.employee_id:
        raise ValidationError("Only the employee explains.")
    if d.status != D.VALIDATED:
        raise ValidationError("Not waiting for your explanation.")
    if not (text or "").strip():
        raise ValidationError("Type your explanation.")
    d.explanation = text.strip()
    d.save(update_fields=["explanation"])
    _log(d, "explain", user)
    notify(_ao_list([d.employee, d.filed_by]), f"An explanation was given on a performance incident about "
                                               f"{d.employee.full_name}.", URL)


@transaction.atomic
def decide(acting, user, d, approve, note=""):
    if d.status != D.VALIDATED:
        raise ValidationError("Not waiting for a decision.")
    if not decider_ok(acting, d):
        raise ValidationError("The AO decides (the COH when the AO is the employee or the filer).")
    if not d.explanation and timezone.localdate() <= d.explanation_due:
        raise ValidationError("Wait for the explanation, or until the explanation window closes.")
    if not approve and not (note or "").strip():
        raise ValidationError("Type the reason for dismissing it.")
    if approve:
        d.status = D.APPROVED
        d.review_due = add_working_days(timezone.localdate(), int(rules.number_for("deduction_review_days")))
    else:
        d.status = D.DISMISSED
    d.save(update_fields=["status", "review_due"])
    _log(d, "approve" if approve else "dismiss", user, note)
    notify(d.employee, f"The performance incident ({d.criterion}) was {'approved' if approve else 'dismissed'}."
                       + (f" You may ask for a review by {d.review_due:%b %d, %Y}." if approve else ""), URL)


def request_review(acting, user, d, grounds):
    if acting.pk != d.employee_id:
        raise ValidationError("Only the employee asks for a review.")
    if d.status != D.APPROVED or timezone.localdate() > d.review_due:
        raise ValidationError("The review window is closed.")
    if not (grounds or "").strip():
        raise ValidationError("Give the grounds.")
    d.status, d.review_grounds = D.REVIEW_HR, grounds.strip()
    d.save(update_fields=["status", "review_grounds"])
    _log(d, "review_request", user, grounds)
    notify(_step_people(d, "HR"), f"Review requested on a performance incident about {d.employee.full_name}: "
                                  "please review.", URL)


def _approved_by_ao(d):
    ev = d.events.filter(action="approve").last()
    emp = getattr(ev.user, "employee", None) if ev else None
    return emp is not None and emp.has_role(R.ADMINISTRATIVE_OFFICER)


@transaction.atomic
def review_step(acting, user, d, note="", stands=True):
    parties = (d.employee_id, d.filed_by_id)
    if acting.pk in parties:
        raise ValidationError("Not on an incident you are part of.")
    if not (note or "").strip():
        raise ValidationError("Type a note.")
    if d.status == D.REVIEW_HR:
        if not rules.is_hr(acting):
            raise ValidationError("HR reviews first.")
        d.status = D.REVIEW_AO
        action = "review_hr"
        nxt = _step_people(d, "HR_ADMIN" if _approved_by_ao(d) else "AO")
        notify(nxt, f"Performance incident review waiting for your endorsement: {d.employee.full_name}.", URL)
    elif d.status == D.REVIEW_AO:
        ok = rules.is_hr_admin(acting) if _approved_by_ao(d) else rules.is_ao(acting)
        if not ok:
            raise ValidationError("The AO endorses (an HR Administrator when the AO approved it).")
        d.status = D.REVIEW_COH
        action = "review_endorse"
        notify(_step_people(d, "COH"), f"Performance incident review waiting for your decision: "
                                       f"{d.employee.full_name}.", URL)
    elif d.status == D.REVIEW_COH:
        if not rules.is_coh(acting):
            raise ValidationError("The COH decides.")
        action = "review_decide"
        if stands:
            _make_final(d, user)
        else:
            d.status = D.DISMISSED
    else:
        raise ValidationError("Not under review.")
    d.save(update_fields=["status", "final_at"])
    _log(d, action, user, ("stands: " if stands else "dismissed: ") + note if action == "review_decide" else note)
    if action == "review_decide":
        notify(d.employee, f"The review of the performance incident ({d.criterion}) was decided: "
                           f"{'the deduction stands' if stands else 'dismissed'}.", URL)


def _make_final(d, user=None):
    d.status, d.final_at = D.FINAL, timezone.now()
    # A computed-but-unreleased period containing it is computed again.
    for p in P.objects.filter(employee=d.employee, start_date__lte=d.incident_date, end_date__gte=d.incident_date,
                              status__in=[P.COMPUTED, P.UNDER_REVIEW]):
        p.status = P.OPEN
        p.save(update_fields=["status"])
        rules.log(p, "reopened", user, "A deduction became final; compute again.")


def finalize_due(today=None):
    today = today or timezone.localdate()
    n = 0
    for d in D.objects.filter(status=D.APPROVED, review_due__lt=today):
        _make_final(d)
        d.save(update_fields=["status", "final_at"])
        _log(d, "final", None, "review window closed")
        n += 1
    return n


def counts_in(d, period):
    """Decision 3 (owner, 2026-11-26, Option B): a Final deduction counts in one
    period only, the earliest period covering its date that was not yet released
    when it was claimed (at compute). Elsewhere it is a note."""
    if d.period_id:
        return d.period_id == period.pk
    covering = P.objects.filter(employee_id=d.employee_id, start_date__lte=d.incident_date,
                                end_date__gte=d.incident_date).exclude(status=P.CANCELLED).order_by("end_date", "pk")
    for p in covering:
        if p.pk == period.pk or p.released_at is None:
            return p.pk == period.pk
    return False


def period_deductions(period):
    """(rows, total) of Final deductions dated inside the period that count in it.
    Per-criterion caps first; the period cap is applied by the caller. A row with
    `note` is shown but not deducted (R7 already counted under Attendance)."""
    qs = D.objects.filter(employee=period.employee, status=D.FINAL, incident_date__gte=period.start_date,
                          incident_date__lte=period.end_date).select_related("criterion").order_by("incident_date")
    if period.released_at:
        qs = qs.filter(final_at__lte=period.released_at)
    rows, per_crit = [], {}
    for d in qs:
        if d.criterion.applies_to == DeductionCriterion.SUPERVISOR and period.track != P.SUPERVISOR:
            continue
        if not counts_in(d, period):
            continue
        if d.in_attendance and period.track == P.RANK:
            rows.append({"d": d, "points": Decimal("0"), "capped": False,
                         "note": "already counted under Attendance; not deducted again"})
            continue
        used = per_crit.get(d.criterion_id, Decimal("0"))
        pts = d.points
        capped = False
        if d.criterion.cap is not None and used + pts > d.criterion.cap:
            pts, capped = max(Decimal("0"), d.criterion.cap - used), True
        per_crit[d.criterion_id] = used + pts
        rows.append({"d": d, "points": pts, "capped": capped, "note": ""})
    return rows, sum((r["points"] for r in rows), Decimal("0"))


def claim(period):
    """Called when a period is computed: its counted deductions belong to it."""
    rows, _ = period_deductions(period)
    ids = [r["d"].pk for r in rows if r["d"].period_id is None]
    D.objects.filter(pk__in=ids).update(period=period)


def elsewhere_notes(period):
    """Final deductions dated in this period that count in another period (decision 3)."""
    qs = D.objects.filter(employee=period.employee, status=D.FINAL, incident_date__gte=period.start_date,
                          incident_date__lte=period.end_date).select_related("criterion", "period")
    return [d for d in qs if d.period_id and d.period_id != period.pk]


def late_notes(period):
    """Deductions that became Final after the period's release (notes only)."""
    if not period.released_at:
        return []
    return list(D.objects.filter(employee=period.employee, status=D.FINAL, incident_date__gte=period.start_date,
                                 incident_date__lte=period.end_date, final_at__gt=period.released_at)
                .exclude(period__isnull=False))


def waiting_for(acting):
    out = []
    qs = D.objects.exclude(status__in=[D.FINAL, D.DISMISSED, D.APPROVED]).select_related("employee", "criterion",
                                                                                         "filed_by")
    for d in qs:
        if acting.pk in (d.employee_id, d.filed_by_id):
            if d.status == D.VALIDATED and acting.pk == d.employee_id and not d.explanation:
                out.append((d, "Explain"))
            continue
        if d.status == D.FILED and rules.is_hr(acting):
            out.append((d, "Validate"))
        elif d.status == D.VALIDATED and decider_ok(acting, d):
            out.append((d, "Decide"))
        elif d.status == D.REVIEW_HR and rules.is_hr(acting):
            out.append((d, "Review (HR)"))
        elif d.status == D.REVIEW_AO and (rules.is_hr_admin(acting) if _approved_by_ao(d) else rules.is_ao(acting)):
            out.append((d, "Endorse review"))
        elif d.status == D.REVIEW_COH and rules.is_coh(acting):
            out.append((d, "Decide review"))
    return out


def change_criterion(acting, user, criterion, points_options, cap, is_active, approval_ref):
    from decimal import InvalidOperation

    if not rules.is_hr_admin(acting):
        raise ValidationError("Only an HR Administrator changes the criteria.")
    if not (approval_ref or "").strip():
        raise ValidationError("Type the PMT/COH approval reference.")
    try:
        cleaned = ",".join(f"{Decimal(x.strip()):.2f}" for x in points_options.split(",") if x.strip())
        cap = Decimal(cap) if str(cap).strip() else None
    except InvalidOperation:
        raise ValidationError("Points and cap must be numbers.")
    for field, new in (("points_options", cleaned), ("cap", cap), ("is_active", bool(is_active))):
        old = getattr(criterion, field)
        if str(old) != str(new):
            CriterionChange.objects.create(criterion=criterion, field=field, old_value=str(old), new_value=str(new),
                                           approval_ref=approval_ref.strip(), changed_by=user)
            setattr(criterion, field, new)
    criterion.approval_ref = approval_ref.strip()
    criterion.save()
