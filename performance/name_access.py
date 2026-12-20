"""Who sees the names of peers and subordinates (owner decisions 2026-12-01).

1A: names of identified raters (self, supervisor, top management) stay visible to
    HR staff. Names of peers and subordinates, their individual answers and raw
    comments are hidden from everyone by default; flags and comments are screened
    without names ("Peer 1", "Subordinate 2").
1a: access approved by the COH lasts until the period is Final.
1b: HR staff = HR Processors and HR Administrators; never on their own period.
2A: for due process, HR files a disclosure request with the case reference, the
    COH decides, and HR releases the names in writing and records it.
Every request, decision and release goes to the Audit Log (module Performance)."""

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from accounts.models import RoleAssignment as R
from notifications.services import notify

from . import rules
from .models import EvaluationPeriod as P, NameAccess as N, RaterAssignment as A

REVIEWS_URL = "/performance/reviews/"
GROUP_WORD = {A.PEER: "Peer", A.POOLED: "Pooled peer", A.SUBORDINATE: "Subordinate", A.SUP_PEER: "Supervisor peer"}


def _hr_not_own(acting, period):
    return acting is not None and rules.is_hr(acting) and acting.pk != period.employee_id


def has_access(acting, period):
    if not _hr_not_own(acting, period) or period.status == P.FINAL:
        return False
    return N.objects.filter(period=period, kind=N.ACCESS, requested_by=acting, status=N.APPROVED).exists()


def label_assignments(acting, period, assignments):
    """Sets a.shown_name on each assignment: the name, or "Peer 2" when hidden."""
    full = has_access(acting, period)
    seen = {}
    out = list(assignments)
    for a in sorted(out, key=lambda x: (x.group, x.pk)):
        if a.group in A.CONFIDENTIAL and not full:
            seen[a.group] = seen.get(a.group, 0) + 1
            a.shown_name = f"{GROUP_WORD.get(a.group, 'Rater')} {seen[a.group]}"
            a.name_hidden = True
        else:
            a.shown_name = a.rater.full_name
            a.name_hidden = False
    return out


def _cohs(period):
    from leave.permissions import employees_with_role

    return [e for e in employees_with_role(R.CHIEF_OF_HOSPITAL) if e.pk != period.employee_id]


@transaction.atomic
def request_access(acting, user, period, reason):
    if not _hr_not_own(acting, period):
        raise ValidationError("Only HR staff ask for access, never on their own period.")
    if period.status == P.FINAL:
        raise ValidationError("This period is Final; access ends when a period is Final.")
    if not (reason or "").strip():
        raise ValidationError("Give the reason.")
    if N.objects.filter(period=period, kind=N.ACCESS, requested_by=acting, status__in=[N.PENDING, N.APPROVED]).exists():
        raise ValidationError("You already have a request waiting or approved for this period.")
    req = N.objects.create(period=period, kind=N.ACCESS, requested_by=acting, reason=reason.strip())
    rules.log(period, "names_access_requested", user, reason.strip())
    notify(_cohs(period), f"Request for access to raters' names: {period.employee.full_name} "
                          f"({period.get_period_type_display()}).", REVIEWS_URL)
    return req


@transaction.atomic
def request_disclosure(acting, user, period, requested_for, case_ref, reason):
    if not _hr_not_own(acting, period):
        raise ValidationError("HR files a disclosure request, never on their own period.")
    if not (requested_for or "").strip() or not (case_ref or "").strip() or not (reason or "").strip():
        raise ValidationError("Give who asked for it, the contest or case reference, and the reason.")
    req = N.objects.create(period=period, kind=N.DISCLOSE, requested_by=acting, reason=reason.strip(),
                           requested_for=requested_for.strip(), case_ref=case_ref.strip())
    rules.log(period, "identity_requested", user, f"for {req.requested_for}; ref. {req.case_ref}")
    notify(_cohs(period), f"Request to disclose raters' identity (due process): {period.employee.full_name}, "
                          f"ref. {req.case_ref}.", REVIEWS_URL)
    return req


def coh_may_decide(acting, req):
    return (acting is not None and rules.is_coh(acting) and acting.pk not in (req.period.employee_id,
                                                                               req.requested_by_id))


@transaction.atomic
def decide(acting, user, req, approve, note=""):
    if req.status != N.PENDING:
        raise ValidationError("This request was already decided.")
    if not coh_may_decide(acting, req):
        raise ValidationError("The Chief of Hospital decides (never on a request that concerns them).")
    if not approve and not (note or "").strip():
        raise ValidationError("Type the reason for denying it.")
    req.status = N.APPROVED if approve else N.DENIED
    req.decided_by, req.decided_at, req.decision_note = acting, timezone.now(), (note or "").strip()
    req.save()
    word = "approved" if approve else "denied"
    action = ("names_access_" if req.kind == N.ACCESS else "identity_") + word
    rules.log(req.period, action, user, req.decision_note)
    what = "access to raters' names" if req.kind == N.ACCESS else "disclosure of raters' identity"
    notify(req.requested_by, f"Your request for {what} ({req.period.employee.full_name}) was {word}."
                             + (f' "{req.decision_note}"' if req.decision_note else ""), f"/performance/periods/{req.period_id}/")


@transaction.atomic
def mark_released(acting, user, req, released_to):
    if req.kind != N.DISCLOSE or req.status != N.APPROVED or req.released_at:
        raise ValidationError("Only an approved disclosure not yet released can be marked released.")
    if not _hr_not_own(acting, req.period):
        raise ValidationError("HR releases it, never on their own period.")
    if not (released_to or "").strip():
        raise ValidationError("Say to whom the names were released in writing.")
    req.released_to, req.released_by, req.released_at = released_to.strip(), acting, timezone.now()
    req.save(update_fields=["released_to", "released_by", "released_at"])
    rules.log(req.period, "identity_released", user, f"released in writing to {req.released_to}; ref. {req.case_ref}")


def disclosed_names(acting, req):
    """The names HR releases in writing, shown only to HR staff on an approved disclosure."""
    if req.kind != N.DISCLOSE or req.status != N.APPROVED or not _hr_not_own(acting, req.period):
        return []
    return [(a.get_group_display(), a.rater.full_name) for a in req.period.raters.filter(
        group__in=A.CONFIDENTIAL, status=A.SUBMITTED).select_related("rater").order_by("group", "rater__surname")]


def waiting_for_coh(acting):
    if acting is None or not rules.is_coh(acting):
        return []
    return [r for r in N.objects.filter(status=N.PENDING).select_related("period__employee", "requested_by")
            if coh_may_decide(acting, r)]
