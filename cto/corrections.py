"""
CTO corrections (owner decisions 2026-12-09, Option B for both; CLAUDE.md §26).

1. An exception claim may correct a documented error behind a REJECTED
   carry-over reason (wrong employee, wrong date, encoding mistake). It
   cites the reason, the kind of error and where the error is documented,
   and follows the normal exception route (AO -> COH). It never re-argues
   the reason: the rejection itself stays final.
2. After the opening-balance lock, an HR Administrator reduces an opening
   line with a reason and evidence. AO endorses, COH approves; only then is
   the line reduced, never below what is already held or used.
3. Before the lock, Supervisors review their staff's opening lines and may
   record that they did (a record only).

The system records, checks and notifies; the AO and COH decide.
"""

from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.urls import reverse

from accounts.models import RoleAssignment as RA

from .carryover import remaining_days
from .models import CTOCarryOverReason, CTOClaimLine, CTOOpeningReview, CTOReduction
from .opening import entry_is_open, opening_entry_actors


# --- 1. Correction of a rejected carry-over reason ---------------------------

def rejected_reasons(employee):
    return CTOCarryOverReason.objects.filter(employee=employee, status=CTOCarryOverReason.REJECTED)


def correction_errors(employee, reason_record, error_kind, error_reference):
    """Empty list when the claim is not a correction, or when it is a valid one."""
    if reason_record is None:
        if error_kind or (error_reference or "").strip():
            return ["Pick the rejected carry-over decision this claim corrects, or leave the error fields blank."]
        return []
    errors = []
    if reason_record.employee_id != employee.pk or reason_record.status != CTOCarryOverReason.REJECTED:
        errors.append("Only a rejected carry-over decision of the same employee can be corrected.")
    if not error_kind:
        errors.append("Say what the documented error was (wrong employee, wrong date or encoding mistake).")
    if not (error_reference or "").strip():
        errors.append("Give the reference where the error is documented.")
    return errors


# --- 2. Reductions after the lock --------------------------------------------

REDUCIBLE_STATES = (CTOClaimLine.CREDITED, CTOClaimLine.CARRY_PENDING)


def reduction_filers(employee):
    """Same people who enter opening lines: another HR Administrator, else the AO."""
    return opening_entry_actors(employee)


def can_file_reductions(actor):
    return actor is not None and (actor.is_hr_administrator() or actor.has_role(RA.ADMINISTRATIVE_OFFICER))


def reducible_lines(employee):
    return (CTOClaimLine.objects.filter(claim__employee=employee, claim__is_opening=True, state__in=REDUCIBLE_STATES)
            .order_by("work_date", "id"))


def _parties(red):
    return [red.filed_by, red.line.claim.employee]


def step_actors(red):
    """Who acts now: the AO (the COH when the AO is the filer or the employee), then the COH."""
    from leave.permissions import ao_step_actors, coh_step_actors

    if red.status == CTOReduction.FILED:
        return ao_step_actors(_parties(red))
    if red.status == CTOReduction.ENDORSED:
        return coh_step_actors(_parties(red))
    return []


def is_one_step(red):
    """True when the COH takes the AO step (the AO is the filer or the employee): one decision."""
    from leave.permissions import _with_role_except

    return red.status == CTOReduction.FILED and not _with_role_except(RA.ADMINISTRATIVE_OFFICER, _parties(red))


def can_act(actor, red):
    return actor is not None and actor.pk in {e.pk for e in step_actors(red)}


def waiting_for(actor):
    if actor is None or not (actor.has_role(RA.ADMINISTRATIVE_OFFICER) or actor.has_role(RA.CHIEF_OF_HOSPITAL)):
        return []
    qs = CTOReduction.objects.filter(status__in=CTOReduction.OPEN).select_related("line__claim__employee")
    return [r for r in qs if can_act(actor, r)]


def _url(red):
    return reverse("cto:reductions") + f"#red-{red.pk}"


def file_reduction(actor, line, days, reason, evidence, today):
    employee = line.claim.employee
    if entry_is_open(today):
        raise ValidationError("Before the lock a wrong opening line is voided and entered again on "
                              "CTO Opening Balances. A reduction is only for after the lock.")
    if actor not in reduction_filers(employee):
        raise ValidationError("Only another HR Administrator (the AO when there is none) may file a reduction "
                              "for this employee. Nobody files one for themselves.")
    if not line.claim.is_opening or line.state not in REDUCIBLE_STATES:
        raise ValidationError("Only an opening line that is still in the balance can be reduced.")
    if not (reason or "").strip():
        raise ValidationError("A reason is required.")
    if not (evidence or "").strip():
        raise ValidationError("An evidence reference is required (record, memo or paper reference).")
    days = Decimal(days or 0)
    if days <= 0:
        raise ValidationError("The reduction must be more than zero days.")
    left = remaining_days(line)
    if days > left:
        raise ValidationError(f"Only {left} day(s) of this line are not yet held or used; the reduction "
                              f"cannot be larger.")
    if line.reductions.filter(status__in=CTOReduction.OPEN).exists():
        raise ValidationError("A reduction of this line is already waiting for a decision.")
    red = CTOReduction.objects.create(line=line, days=days, reason=reason.strip(),
                                      evidence_reference=evidence.strip(), filed_by=actor)
    red.actions.create(action="file", acted_by=actor,
                       notes=f"{days} day(s) off the line earned {line.work_date:%b %d, %Y}. {red.reason} "
                             f"(evidence: {red.evidence_reference})")
    _notify_next(red)
    return red


def _notify_next(red):
    from notifications.services import notify

    notify(step_actors(red), f"CTO reduction for {red.employee}: {red.days} day(s) waits for your decision.",
           _url(red))


def act(actor, red, action, notes):
    """action: 'endorse' (AO), 'approve' (COH), 'reject' (either; remark required)."""
    from leave.permissions import oic_repeat_guard
    from notifications.services import notify

    if not can_act(actor, red):
        raise ValidationError("This reduction is not waiting for you. Nothing was changed.")
    notes = (notes or "").strip()
    if action == "reject" and not notes:
        raise ValidationError("A remark is required to disapprove. Nothing was changed.")
    one_step = is_one_step(red)
    if red.status == CTOReduction.FILED and not one_step:
        role, allowed = RA.ADMINISTRATIVE_OFFICER, ("endorse", "reject")
    else:
        role, allowed = RA.CHIEF_OF_HOSPITAL, ("approve", "reject")
    if action not in allowed:
        raise ValidationError("That action is not available at this step.")
    err, notes = oic_repeat_guard(actor, red, role, notes, action=action,
                                  acted_earlier=red.actions.filter(acted_by=actor).exclude(action="file").exists(),
                                  earlier_verb="acting on")
    if err:
        raise ValidationError(err)
    with transaction.atomic():
        seen = red.status
        red = CTOReduction.objects.select_for_update().get(pk=red.pk)
        if red.status != seen:  # someone else acted a moment earlier
            raise ValidationError("This reduction was already acted on. Nothing was changed.")
        if action == "reject":
            red.status = CTOReduction.REJECTED
            red.save(update_fields=["status"])
            red.actions.create(action="reject", acted_by=actor, notes=notes)
        elif action == "endorse":
            red.status = CTOReduction.ENDORSED
            red.save(update_fields=["status"])
            red.actions.create(action="endorse", acted_by=actor, notes=notes)
        else:
            line = CTOClaimLine.objects.select_for_update().get(pk=red.line_id)
            left = remaining_days(line)
            if red.days > left:
                raise ValidationError(f"Since this was filed, CTO was held or used against the line; only {left} "
                                      f"day(s) are left. Disapprove it and file a new one. Nothing was changed.")
            red.days_before = line.credited_days
            line.credited_days = line.credited_days - red.days
            red.days_after = line.credited_days
            line.save(update_fields=["credited_days"])
            red.status = CTOReduction.APPROVED
            red.save(update_fields=["status", "days_before", "days_after"])
            red.actions.create(action="approve", acted_by=actor,
                               notes=f"Line {red.days_before} -> {red.days_after} day(s). {notes}".strip())
            line.claim.actions.create(action="reduce", acted_by=getattr(actor, "user", None),
                                      notes=f"Reduction #{red.pk} approved: line earned {line.work_date} "
                                            f"{red.days_before} -> {red.days_after} day(s).")
    if red.status == CTOReduction.ENDORSED:
        _notify_next(red)
    elif red.status in (CTOReduction.APPROVED, CTOReduction.REJECTED):
        word = "approved" if red.status == CTOReduction.APPROVED else "disapproved"
        filer = red.filed_by
        notify([filer, red.employee], f"CTO reduction of {red.days} day(s) for {red.employee} was {word}.",
               _url(red))
    return red


def visible_reductions(actor):
    """HR Administrators and the AO/COH see all; the employee sees their own."""
    qs = CTOReduction.objects.select_related("line__claim__employee", "filed_by").prefetch_related("actions__acted_by")
    if actor.is_hr_administrator() or actor.has_role(RA.ADMINISTRATIVE_OFFICER, viewing=True) \
            or actor.has_role(RA.CHIEF_OF_HOSPITAL, viewing=True):
        return qs
    return qs.filter(line__claim__employee=actor)


# --- 3. Section heads review the opening lines before the lock ----------------

def review_areas(actor):
    """(section, unit) pairs from the actor's Supervisor lines in force (viewing included)."""
    areas = []
    for ra in actor.active_role_assignments(viewing=True):
        if ra.role == RA.SUPERVISOR and (ra.section_id or ra.unit_id):
            pair = (ra.section, ra.unit)
            if pair not in areas:
                areas.append(pair)
    return areas


def area_staff(section, unit):
    from employees.headcount import current_staff

    q = Q(units=unit) if unit else Q(sections=section)
    return current_staff().filter(q).distinct().order_by("surname", "first_name")


def area_label(section, unit):
    return str(unit) if unit else str(section)


def mark_reviewed(actor, section, unit, note, today):
    if not entry_is_open(today):
        raise ValidationError("The opening-balance lock has passed. Corrections now go through a reduction.")
    if (section, unit) not in review_areas(actor):
        raise ValidationError("You can mark only your own section or unit as reviewed.")
    return CTOOpeningReview.objects.create(reviewer=actor, section=section, unit=unit, note=(note or "").strip())
