"""Job order steps (plan section 4). Every step is logged (JobOrderAction -> history, stamps, Audit Log) and
told in-app to the next person (plan section 7; no email). The system records, times and reminds; each
approval stays a person's."""

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from accounts import branding
from accounts.one_at_a_time import lock_numbering
from notifications.services import notify

from . import access, clocks
from .models import JobOrder as J, JobOrderAction, JobOrderHold, PriorityTarget, ServiceType

NEEDS_REMARK = "Please type a remark explaining why. Nothing was changed."


def _url(job):
    return reverse("joborders:detail", args=[job.pk])


def _log(job, action, user, notes=""):
    JobOrderAction.objects.create(job=job, action=action, resulting_status=job.status, notes=(notes or "")[:500],
                                  acted_by=user)


def _remark(notes):
    notes = (notes or "").strip()
    if not notes:
        raise ValidationError(NEEDS_REMARK)
    return notes


def next_reference(year):
    """JO-YYYY-NNNN, reset each January (Admin Tracker rule)."""
    lock_numbering("JO")
    prefix = f"JO-{year}-"
    last = J.objects.filter(reference__startswith=prefix).order_by("-reference").values_list("reference", flat=True)
    n = int(last[0].rsplit("-", 1)[1]) + 1 if last else 1
    return f"{prefix}{n:04d}"


def _label(job):
    return f"Job order {job.reference} ({job.service_type.name}, {job.office})"


# -- filing ---------------------------------------------------------------------------------------------------

def _route_after_filing(job, user, action):
    """Where a new (or resubmitted) job order goes first."""
    now = timezone.now()
    if job.emergency_path:
        # Emergency path (plan C7): straight to GSU / ICTU; the AO approves and the office head notes afterwards.
        job.status = J.APPROVED
        clocks.start_work_clock(job, job.call_received_at or now)
        if not access.needs_endorsement(job):
            clocks.start_arta(job, now)
        job.save()
        _log(job, action, user, "Emergency: sent straight to " + job.service_type.get_receiving_office_display())
        notify(list(access.receivers(job)), f"EMERGENCY {_label(job)} was filed. The requester will phone the "
                                            "technician on duty.", _url(job))
        notify(list(access.approvers(job)), f"Emergency {_label(job)} was filed; please approve it.", _url(job))
        notify(access.office_heads(job), f"Emergency {_label(job)} was filed by your staff; please note it within "
                                         "1 working day.", _url(job))
        return
    if access.needs_endorsement(job):
        job.status = J.FILED
        job.save()
        _log(job, action, user)
        notify(access.office_heads(job), f"{_label(job)} is waiting for you to note it.", _url(job))
        return
    # A section head's own job order (the AO notes and approves in one step), the COH's own (the AO approves).
    job.status = J.ENDORSED
    clocks.start_arta(job, now)
    job.save()
    _log(job, action, user, "No office head step: goes to the AO.")
    notify(list(access.approvers(job)), f"{_label(job)} is waiting for your approval.", _url(job))


def pilot_error(employee):
    sections = getattr(settings, "JOB_ORDER_PILOT_SECTIONS", [])
    if sections and not employee.sections.filter(name__in=sections).exists():
        return f"During the pilot only staff of the pilot offices file job orders in {branding.short()}."
    return ""


@transaction.atomic
def file_job(employee, user, cleaned):
    err = pilot_error(employee)
    if err:
        raise ValidationError(err)
    job = J(employee=employee, filed_by=user, **cleaned)
    job.reference = next_reference(timezone.localdate().year)
    job.save()
    _route_after_filing(job, user, "file")
    return job


@transaction.atomic
def resubmit(job, employee, user, cleaned):
    if job.status != J.RETURNED or job.employee_id != employee.pk:
        raise PermissionDenied
    for k, v in cleaned.items():
        setattr(job, k, v)
    for f in ("endorsed_at", "approved_at", "assigned_at", "arta_started_at", "arta_due", "work_clock_from",
              "response_due_at", "completion_due_at", "escalated_at"):
        setattr(job, f, None)
    job.arta_extension_reason = job.arta_suspension_reason = ""
    job.technician = None
    _route_after_filing(job, user, "resubmit")
    return job


# -- approval side --------------------------------------------------------------------------------------------

@transaction.atomic
def endorse(job, acting, user, notes=""):
    if not access.may_endorse(acting, job) or job.endorsed_at is not None:
        raise PermissionDenied
    now = timezone.now()
    job.endorsed_at = now
    clocks.start_arta(job, now)
    if job.status == J.FILED:
        job.status = J.ENDORSED
        job.save()
        _log(job, "endorse", user, notes)
        notify(list(access.approvers(job)), f"{_label(job)} was noted by the office head and is waiting for "
                                            "your approval.", _url(job))
    elif job.emergency_path:
        job.save()
        _log(job, "endorse", user, notes or "Emergency: noted afterwards.")
    else:
        raise PermissionDenied


@transaction.atomic
def approve(job, acting, user, notes=""):
    if not access.may_approve(acting, job) or job.approved_at is not None:
        raise PermissionDenied
    now = timezone.now()
    if job.emergency_path and job.status not in (J.RETURNED, J.REJECTED, J.CANCELLED):
        job.approved_at = now
        job.save()
        _log(job, "approve", user, notes or "Emergency: approved afterwards.")
        notify(job.employee, f"{_label(job)} was approved.", _url(job))
        return
    if job.status != J.ENDORSED:
        raise PermissionDenied
    job.approved_at = now
    job.status = J.APPROVED
    clocks.start_work_clock(job, now)
    job.save()
    _log(job, "approve", user, notes)
    notify(list(access.receivers(job)), f"{_label(job)} was approved; please assign a technician.", _url(job))
    notify(job.employee, f"{_label(job)} was approved and sent to "
                         f"{job.service_type.get_receiving_office_display()}.", _url(job))


def may_return(acting, job):
    if job.status == J.FILED:
        return access.may_endorse(acting, job)
    if job.status == J.ENDORSED:
        return access.may_approve(acting, job)
    if job.status == J.APPROVED and not job.emergency_path:
        return access.may_receive(acting, job)
    return False


def may_reject(acting, job):
    if job.status == J.FILED:
        return access.may_endorse(acting, job)
    if job.status == J.ENDORSED:
        return access.may_approve(acting, job)
    if job.emergency_path and job.started_at is None and job.status in (J.APPROVED, J.ASSIGNED):
        return access.may_approve(acting, job)  # never once work has started (plan C7)
    return False


@transaction.atomic
def return_job(job, acting, user, notes):
    if not may_return(acting, job):
        raise PermissionDenied
    notes = _remark(notes)
    job.status = J.RETURNED
    job.save()
    _log(job, "return", user, notes)
    notify(job.employee, f"{_label(job)} was returned to you: {notes}", _url(job))


@transaction.atomic
def reject_job(job, acting, user, notes):
    if not may_reject(acting, job):
        raise PermissionDenied
    notes = _remark(notes)
    job.status = J.REJECTED
    job.save()
    _log(job, "reject", user, notes)
    notify(job.employee, f"{_label(job)} was disapproved: {notes}", _url(job))
    if job.technician_id:
        notify(job.technician, f"{_label(job)} was disapproved; no work is needed.", _url(job))


def may_cancel(acting, job):
    return (acting is not None and job.employee_id == acting.pk and job.started_at is None
            and job.status in (J.FILED, J.ENDORSED, J.APPROVED, J.ASSIGNED, J.RETURNED))


@transaction.atomic
def cancel_job(job, acting, user, notes=""):
    if not may_cancel(acting, job):
        raise PermissionDenied
    job.status = J.CANCELLED
    job.save()
    _log(job, "cancel", user, notes)
    if job.technician_id:
        notify(job.technician, f"{_label(job)} was cancelled by the requester.", _url(job))


@transaction.atomic
def extend_arta(job, acting, user, new_date, notes):
    """Once, by the AO, with a reason and a new date, before deciding (plan section 5)."""
    if not access.may_approve(acting, job) or job.status != J.ENDORSED or job.arta_extension_reason:
        raise PermissionDenied
    notes = _remark(notes)
    if new_date is None or job.arta_due is None or new_date <= job.arta_due:
        raise ValidationError("The new date must be after the current due date.")
    job.arta_due = new_date
    job.arta_extension_reason = notes
    job.save()
    _log(job, "extend", user, f"ARTA due date moved to {new_date:%b %d, %Y}: {notes}")
    notify(job.employee, f"The approval of {_label(job)} was extended to {new_date:%b %d, %Y}: {notes}", _url(job))


@transaction.atomic
def suspend_arta(job, acting, user, notes):
    """Force majeure, by an HR Administrator, with a reason."""
    if not access.may_manage_settings(acting) or job.employee_id == acting.pk or job.arta_started_at is None \
            or job.arta_suspension_reason:
        raise PermissionDenied
    job.arta_suspension_reason = _remark(notes)
    job.save()
    _log(job, "suspend_arta", user, job.arta_suspension_reason)


# -- receiving and work ---------------------------------------------------------------------------------------

def may_assign(acting, job):
    return access.may_receive(acting, job) and job.status in (J.APPROVED, J.ASSIGNED, J.IN_PROGRESS, J.ON_HOLD)


@transaction.atomic
def assign(job, acting, user, technician):
    if not may_assign(acting, job):
        raise PermissionDenied
    allowed = {t.pk for t in access.technicians(job.service_type.receiving_office)}
    if technician is None or technician.pk not in allowed:
        raise ValidationError("Choose a technician from the list.")
    if job.employee_id and technician.pk == job.employee_id:
        raise ValidationError("The requester cannot be assigned to their own job order.")
    first = job.technician_id is None
    old = job.technician
    job.technician = technician
    if first:
        job.assigned_at = timezone.now()
    if job.status == J.APPROVED:
        job.status = J.ASSIGNED
    job.save()
    _log(job, "assign" if first else "reassign", user,
         f"Assigned to {technician.full_name}" + ("" if first else f" (was {old.full_name})"))
    notify(technician, f"{_label(job)} was assigned to you.", _url(job))
    if first:
        notify(job.employee, f"{_label(job)} was assigned to a technician.", _url(job))


def may_change_priority(acting, job):
    if job.status in (J.DONE, J.CLOSED, J.REJECTED, J.CANCELLED, J.RETURNED):
        return False
    if job.is_pm:
        return False
    return access.may_receive(acting, job) or (access.may_approve(acting, job)
                                               and (job.status == J.ENDORSED or job.emergency_path))


@transaction.atomic
def change_priority(job, acting, user, priority, notes):
    if not may_change_priority(acting, job):
        raise PermissionDenied
    notes = _remark(notes)
    if priority not in dict(PriorityTarget.PRIORITY_CHOICES) or priority == job.priority:
        raise ValidationError("Choose a different priority.")
    old = job.get_priority_display()
    if job.emergency_path and access.may_approve(acting, job):
        job.reclassified = True
    job.priority = priority
    if job.work_clock_from is not None:
        clocks.start_work_clock(job, timezone.now())  # the targets restart (plan section 3)
    job.save()
    _log(job, "priority", user, f"{old} -> {job.get_priority_display()}: {notes}")
    notify(job.employee, f"The priority of {_label(job)} was changed to {job.get_priority_display()}: {notes}",
           _url(job))


def _tech_ok(acting, job, *statuses):
    return access.is_technician_of(acting, job) and job.status in statuses


@transaction.atomic
def start(job, acting, user):
    if not _tech_ok(acting, job, J.ASSIGNED):
        raise PermissionDenied
    job.status = J.IN_PROGRESS
    job.started_at = timezone.now()
    job.save()
    _log(job, "start", user)


@transaction.atomic
def hold(job, acting, user, notes, requisition_no=""):
    if not _tech_ok(acting, job, J.IN_PROGRESS):
        raise PermissionDenied
    notes = _remark(notes)
    now = timezone.now()
    job.status = J.ON_HOLD
    job.on_hold_since = now
    job.hold_reason = notes
    if requisition_no:
        job.requisition_no = requisition_no.strip()[:40]
    job.save()
    JobOrderHold.objects.create(job=job, started_at=now, reason=notes)
    _log(job, "hold", user, notes + (f" (Requisition Slip no. {job.requisition_no})" if requisition_no else ""))
    notify(job.employee, f"{_label(job)} is on hold: {notes}", _url(job))


@transaction.atomic
def resume(job, acting, user):
    if not _tech_ok(acting, job, J.ON_HOLD):
        raise PermissionDenied
    now = timezone.now()
    job.held_seconds = clocks.held_seconds(job, now)
    job.on_hold_since = None
    job.status = J.IN_PROGRESS
    job.save()
    JobOrderHold.objects.filter(job=job, ended_at__isnull=True).update(ended_at=now)
    _log(job, "resume", user)
    notify(job.employee, f"Work on {_label(job)} has resumed.", _url(job))


@transaction.atomic
def mark_done(job, acting, user, notes, materials=""):
    if not _tech_ok(acting, job, J.IN_PROGRESS):
        raise PermissionDenied
    notes = (notes or "").strip()
    if job.priority in (PriorityTarget.HIGH, PriorityTarget.EMERGENCY) and not notes:
        raise ValidationError("Technician notes are required for High and Emergency job orders.")
    job.work_notes = notes
    job.materials = (materials or "").strip()
    job.status = J.DONE
    job.done_at = timezone.now()
    job.reminders_sent = 0
    job.save()
    _log(job, "done", user, notes)
    notify([job.employee] + access.office_heads(job) if job.employee else access.office_supervisors(job),
           f"{_label(job)} is done. Please confirm the work.", _url(job))


@transaction.atomic
def confirm(job, acting, user, notes=""):
    if not access.may_confirm(acting, job):
        raise PermissionDenied
    job.status = J.CLOSED
    job.closed_at = timezone.now()
    job.save()
    _log(job, "confirm", user, notes)
    notify(job.technician, f"{_label(job)} was confirmed and closed.", _url(job))


def may_reopen(acting, job):
    if job.status != J.CLOSED or job.closed_at is None or acting is None:
        return False
    if (timezone.now() - job.closed_at).days >= settings.JOB_ORDER_RULES["REOPEN_DAYS"]:
        return False
    return job.employee_id == acting.pk or acting.pk in {e.pk for e in access.office_heads(job)} \
        or acting.pk in {e.pk for e in access.office_supervisors(job)}


@transaction.atomic
def reopen(job, acting, user, notes):
    if not may_reopen(acting, job):
        raise PermissionDenied
    notes = _remark(notes)
    job.status = J.IN_PROGRESS
    job.reopen_count += 1
    job.done_at = job.closed_at = None
    job.save()
    _log(job, "reopen", user, notes)
    notify([job.technician] + list(access.receivers(job)), f"{_label(job)} was reopened: {notes}", _url(job))


# -- the daily job --------------------------------------------------------------------------------------------

def escalate_overdue(now=None):
    """One notice per job to the AO and the GSU head / ICTU when a target passes (plan C10)."""
    now = now or timezone.now()
    n = 0
    for job in J.objects.filter(status__in=J.WORK_STATUSES, escalated_at__isnull=True).select_related(
            "service_type", "section", "unit"):
        if clocks.is_overdue(job, now):
            job.escalated_at = now
            job.save(update_fields=["escalated_at"])
            _log(job, "escalate", None, "Target passed: the AO and the receiving office were told.")
            notify(list(access.approvers(job)) + list(access.receivers(job)),
                   f"OVERDUE: {_label(job)} is past its target.", _url(job))
            n += 1
    return n


def confirmation_reminders(today=None):
    """Working days 2 and 5 after "done", to the requester and office head (plan C8). Never closes by itself."""
    from employees.holidays import working_days

    today = today or timezone.localdate()
    days = settings.JOB_ORDER_RULES["CONFIRM_REMINDER_DAYS"]
    n = 0
    for job in J.objects.filter(status=J.DONE).select_related("service_type", "section", "unit"):
        done_day = timezone.localtime(job.done_at).date()
        elapsed = working_days(done_day, today) - 1  # working days after the day it was done
        due = [d for d in days if elapsed >= d]
        if len(due) > job.reminders_sent:
            job.reminders_sent = len(due)
            job.save(update_fields=["reminders_sent"])
            people = [job.employee] + access.office_heads(job) if job.employee else access.office_supervisors(job)
            notify(people, f"Reminder: please confirm the work on {_label(job)}.", _url(job))
            n += 1
    return n


def receiving_label(office):
    return dict(ServiceType.OFFICE_CHOICES).get(office, office)
