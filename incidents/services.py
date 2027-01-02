"""Every step on an incident report. Notices carry the reference only, never what the report says."""

from django.core.exceptions import ValidationError
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from accounts.one_at_a_time import lock_numbering
from notifications.services import notify

from . import access, rules
from .models import IncidentAction, IncidentFocal, IncidentReport as IR


def record(report, action, user, notes=""):
    return IncidentAction.objects.create(report=report, action=action, acted_by=user, notes=notes[:300])


def _url(r):
    return reverse("incidents:detail", args=[r.pk])


def _tell(people, message, r, skip=None):
    notify([p for p in people if skip is None or p.pk != skip.pk], message, _url(r))


def next_ir_no(year):
    """IR-YYYY-NNN, by the year received; numbering restarts every year (F02 Guide)."""
    lock_numbering("IR")
    last = 0
    for no in IR.objects.filter(ir_no__startswith=f"IR-{year}-").values_list("ir_no", flat=True):
        last = max(last, int(no.rsplit("-", 1)[1]))
    return f"IR-{year}-{last + 1:03d}"


def _alert(r, skip=None):
    """Severe harm, death or a sentinel event (AO-10 Step 2)."""
    people = access.psos() + access.cohs() + ([] if r.pso_only else access.area_heads(r))
    _tell(people, f"URGENT: a serious incident was reported ({r.reference}). Open it now.", r, skip)


def _tell_concerned(r, skip=None):
    for focal in IncidentFocal.objects.filter(employee__isnull=False).exclude(kind=IncidentFocal.SAFETY):
        if access.concern_reports(focal.kind).filter(pk=r.pk).exists():
            _tell([focal.employee], f"An incident report that concerns the {focal.get_kind_display()} "
                                    f"was received ({r.reference}).", r, skip)


def _announce(r, reporter):
    if r.is_serious:
        _alert(r, reporter)
    else:
        # With no PSO designated a report must not go unseen: the COH is told instead.
        _tell(access.psos() or access.cohs(), f"New incident report to log ({r.reference}).", r, reporter)
        if not r.pso_only:
            _tell(access.area_heads(r), f"An incident was reported in your area ({r.reference}). "
                                        "Your comments are due within 1 working day.", r, reporter)
    _tell_concerned(r, reporter)


@transaction.atomic
def submit(r, acting, user):
    """Online report: the date received is today; the PSO gives the number."""
    r.source, r.reporter, r.encoded_by = IR.ONLINE, acting, user
    r.received_on, r.status = timezone.localdate(), IR.SUBMITTED
    r.save()
    record(r, "submit", user)
    _announce(r, acting)
    return r


@transaction.atomic
def encode_paper(r, acting, user):
    """Paper or anonymous report, typed by the PSO: numbered at once."""
    r.source, r.encoded_by, r.status = IR.PAPER, user, IR.SUBMITTED
    r.save()
    record(r, "encode", user)
    _number(r, user)
    if r.is_serious:
        _alert(r, acting)
    elif not r.pso_only and not r.head_comments:
        _tell(access.area_heads(r), f"An incident was reported in your area ({r.reference}). "
                                    "Your comments are due within 1 working day.", r, acting)
    _tell_concerned(r, acting)
    return r


def _number(r, user):
    # One number at a time: lock this year's numbered reports, and the unique IR No. is the last guard.
    list(IR.objects.select_for_update().filter(ir_no__startswith=f"IR-{r.received_on.year}-").values_list("pk", flat=True))
    r.ir_no, r.status, r.logged_at = next_ir_no(r.received_on.year), IR.OPEN, timezone.now()
    r.save(update_fields=["ir_no", "status", "logged_at"])
    record(r, "log", user)


@transaction.atomic
def log(r, user):
    r = IR.objects.select_for_update().get(pk=r.pk)
    if r.status not in (IR.SUBMITTED, IR.NOT_LOGGED):
        raise ValidationError(f"Already logged as {r.reference}.")
    r.not_logged_reason = ""
    r.save(update_fields=["not_logged_reason"])
    _number(r, user)
    if r.reporter_id:
        _tell([r.reporter], f"Your incident report was received and numbered {r.ir_no}.", r)
    return r


@transaction.atomic
def not_logged(r, user, reason):
    r = IR.objects.select_for_update().get(pk=r.pk)
    if r.status != IR.SUBMITTED:
        raise ValidationError("Only a report that has no number yet can be left out of the log.")
    if not reason.strip():
        raise ValidationError("Type the reason (for example: same as IR-2027-004). Nothing was changed.")
    r.status, r.not_logged_reason = IR.NOT_LOGGED, reason.strip()[:300]
    r.save(update_fields=["status", "not_logged_reason"])
    record(r, "not_logged", user)
    if r.reporter_id:
        _tell([r.reporter], f"Your incident report ({r.reference}) was not logged. Open it to see why.", r)
    return r


@transaction.atomic
def head_comment(r, acting, user, text):
    if not access.may_comment(acting, r):
        raise ValidationError("Only the head of the area may comment, while the report is open.")
    if not text.strip():
        raise ValidationError("Type your comments and the corrective action taken. Nothing was changed.")
    r.head_comments, r.head_by, r.head_at = text.strip(), user, timezone.now()
    r.save(update_fields=["head_comments", "head_by", "head_at"])
    record(r, "head", user)
    _tell(access.psos(), f"Unit Head comments were added to {r.reference}.", r, acting)


def changed_labels(old, new, names):
    return [str(IR._meta.get_field(n).verbose_name) for n in names if getattr(old, n) != getattr(new, n)]


@transaction.atomic
def pso_update(r, acting, user, names):
    """Part F and the F02 columns. `r` holds the new values from the form (already checked)."""
    old = IR.objects.select_for_update().get(pk=r.pk)
    if not old.is_logged:
        raise ValidationError("Give the report its IR number first.")
    changed = changed_labels(old, r, names)
    if not changed:
        return []
    r.save(update_fields=list(names))
    if r.status == IR.CLOSED and old.status != IR.CLOSED:
        action = "close"
    elif old.status == IR.CLOSED and r.status != IR.CLOSED:
        action = "reopen"
    else:
        action = "update"
    record(r, action, user, "Fields: " + ", ".join(changed))
    if r.is_serious and not old.is_serious:
        _alert(r, acting)
    if action == "close":
        if r.reporter_id:
            _tell([r.reporter], f"Your incident report {r.ir_no} was closed. Open it to read the feedback.", r)
        if not r.pso_only:
            notify([h for h in access.area_heads(r) if h.pk != r.reporter_id],
                   f"Incident report {r.ir_no} in your area was closed by the Patient Safety Officer.",
                   reverse("incidents:area"))
    return changed


@transaction.atomic
def correct(r, user, names):
    """The PSO fixes Parts A to C (a wrong date, a name that must come out). The log keeps field names only."""
    old = IR.objects.select_for_update().get(pk=r.pk)
    changed = changed_labels(old, r, names)
    if changed:
        r.save(update_fields=list(names))
        record(r, "correct", user, "Fields: " + ", ".join(changed))
    return changed


@transaction.atomic
def set_focal(kind, employee, user):
    row, _ = IncidentFocal.objects.get_or_create(kind=kind)
    if row.employee_id == getattr(employee, "pk", None):
        return False
    row.employee = employee
    row.save()
    record(None, "focal", user, f"{row.get_kind_display()}: {employee.full_name if employee else 'none'}")
    return True


def pso_count(acting):
    if not access.is_pso(acting):
        return 0
    rows = IR.objects.exclude(status=IR.NOT_LOGGED).exclude(status=IR.CLOSED, sir_no__gt="")
    return sum(1 for r in rows if rules.needs_attention(r))


def head_count(acting):
    return area_waiting(acting).count() if access.is_area_head(acting) else 0


def area_waiting(acting):
    return access.area_reports(acting).filter(head_comments="")
