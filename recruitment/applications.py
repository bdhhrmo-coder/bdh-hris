"""Applicants and applications, Recruitment Phase 2 (CLAUDE.md §29).

HR encodes every application (D1: no public form). An applicant is entered once; a possible duplicate (same
name and date of birth, or the same email or mobile number) is shown before a new record is made. Each
application gets a Control No. (YYYY-NNNN) and a document checklist from F03 Part A, for the documents the
Notice of Vacancy asked for. Documents are not uploaded (owner decision P1): they stay in the HR mailbox or on
paper; Kaagapay keeps only the checklist. A late application is flagged, never refused: the HRMPSB decides.

Who: HR Processors, HR Administrators and the HRMPSB secretariat encode; the AO and the COH view. Section
heads see no applicant data. Nobody encodes or checks their own application.
"""

from datetime import date

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from accounts.models import RoleAssignment as R

from .models import Applicant, Application as A, ApplicationAction, VacancyPosting as VP

ENCODERS = (R.HR_PROCESSOR, R.HR_ADMINISTRATOR, R.HRMPSB_SECRETARIAT)
VIEWERS = ENCODERS + (R.ADMINISTRATIVE_OFFICER, R.CHIEF_OF_HOSPITAL)


def may_encode(acting):
    return acting is not None and any(acting.has_role(r) for r in ENCODERS)


def sees_applicants(acting):
    return acting is not None and any(acting.has_role(r, viewing=True) for r in VIEWERS)


def own(acting, applicant):
    return acting is not None and applicant.employee_id == acting.pk


def may_check(acting, app):
    return may_encode(acting) and not own(acting, app.applicant)


# --- applicant details ------------------------------------------------------------------------------------

def _name(v, n=80):
    return " ".join((v or "").split())[:n]


def clean_applicant(data):
    errors = []
    out = {"surname": _name(data.get("surname")), "first_name": _name(data.get("first_name")),
           "middle_name": _name(data.get("middle_name")), "name_ext": _name(data.get("name_ext"), 10),
           "mobile": _name(data.get("mobile"), 30), "email": (data.get("email") or "").strip().lower()[:254],
           "address": _name(data.get("address"), 255)}
    if not out["surname"] or not out["first_name"]:
        errors.append("Type the applicant's surname and first name.")
    raw = data.get("birth_date")
    try:
        bd = raw if isinstance(raw, date) else (date.fromisoformat(raw) if raw else None)
    except ValueError:
        bd = None
    if bd is None:
        errors.append("Enter the date of birth.")
    elif bd >= timezone.localdate():
        errors.append("The date of birth must be in the past.")
    out["birth_date"] = bd
    if out["email"] and ("@" not in out["email"] or " " in out["email"]):
        errors.append("The email address does not look right.")
    if not out["email"] and not out["mobile"]:
        errors.append("Give an email address or a mobile number, so the notices can reach the applicant.")
    emp = data.get("employee")
    out["employee"] = emp if emp else None
    if errors:
        raise ValidationError(errors)
    return out


def _digits(v):
    return "".join(ch for ch in (v or "") if ch.isdigit())[-10:]


def duplicates(fields, exclude_pk=None):
    """Applicants who may be the same person: same surname, first name and date of birth, or the same email,
    or the same mobile number (last 10 digits)."""
    q = Q(surname__iexact=fields["surname"], first_name__iexact=fields["first_name"],
          birth_date=fields["birth_date"])
    if fields.get("email"):
        q |= Q(email__iexact=fields["email"])
    qs = Applicant.objects.filter(q)
    out = list(qs.exclude(pk=exclude_pk) if exclude_pk else qs)
    mob = _digits(fields.get("mobile"))
    if len(mob) >= 7:
        seen = {a.pk for a in out}
        for a in Applicant.objects.exclude(mobile="").exclude(pk__in=seen):
            if a.pk != exclude_pk and _digits(a.mobile) == mob:
                out.append(a)
    return out


# --- checklist and status ---------------------------------------------------------------------------------

def checklist_rows(app):
    """[(key, label, value)] for the documents the posting asked for."""
    values = app.checklist or {}
    return [(k, label, values.get(k, "")) for k, label in app.posting.checklist_items()]


def status_for(app):
    if app.status == A.WITHDRAWN:
        return A.WITHDRAWN
    values = [v for _, _, v in checklist_rows(app)]
    if values and all(v in (A.DOC_COMPLETE, A.DOC_NA) for v in values):
        return A.COMPLETE
    if any(values):
        return A.INCOMPLETE
    return A.RECEIVED


def missing(app):
    return [label for _, label, v in checklist_rows(app) if v not in (A.DOC_COMPLETE, A.DOC_NA)]


def keep_until(applicant):
    """D8: unsuccessful applicants' records are kept 3 years (display only; basis to confirm with the DPO)."""
    last = applicant.applications.select_related("posting").order_by("-posting__closing_date").first()
    if last is None:
        return None
    d = last.posting.closing_date
    years = settings.RECRUITMENT_RULES["KEEP_YEARS"]
    try:
        return d.replace(year=d.year + years)
    except ValueError:  # Feb 29
        return d.replace(year=d.year + years, day=28)


# --- saving -----------------------------------------------------------------------------------------------

def _log(app, user, action, notes=""):
    ApplicationAction.objects.create(application=app, action=action, notes=(notes or "")[:500], acted_by=user)


def _next_control_no():
    prefix = f"{timezone.localdate().year}-"
    last = A.objects.filter(control_no__startswith=prefix).order_by("-control_no").values_list(
        "control_no", flat=True).first()
    n = int(last.split("-", 1)[1]) + 1 if last else 1
    return f"{prefix}{n:04d}"


def may_receive_for(p):
    return p.status == VP.APPROVED


@transaction.atomic
def receive(acting, user, posting, received_on, how, applicant=None, applicant_data=None, confirm_new=False):
    """Record an application. Give an existing `applicant`, or `applicant_data` for a new one; a new record
    that looks like an existing applicant needs `confirm_new`. Returns the Application; raises
    ValidationError, with `.duplicates` set when possible duplicates stopped it."""
    if not may_encode(acting):
        raise ValidationError("HR or the HRMPSB secretariat encodes applications.")
    posting = VP.objects.select_for_update().get(pk=posting.pk)
    if not may_receive_for(posting):
        raise ValidationError("Applications are recorded only for an approved Notice of Vacancy.")
    errors = []
    if received_on is None:
        errors.append("Enter the date the application was received.")
    elif received_on > timezone.localdate():
        errors.append("The date received cannot be in the future.")
    if how not in dict(A.HOW_CHOICES):
        errors.append("Choose how the application was received.")
    fields = None
    if applicant is None:
        try:
            fields = clean_applicant(applicant_data or {})
        except ValidationError as exc:
            errors += exc.messages
    if errors:
        raise ValidationError(errors)
    if applicant is None:
        dups = duplicates(fields)
        if dups and not confirm_new:
            exc = ValidationError("This applicant may already be on file. Pick the record below, or tick "
                                  "\"This is a different person\".")
            exc.duplicates = dups
            raise exc
        applicant = Applicant.objects.create(created_by=user, **fields)
    if own(acting, applicant):
        raise ValidationError("You cannot encode your own application. Ask another HR person.")
    if A.objects.filter(posting=posting, applicant=applicant).exists():
        raise ValidationError(f"{applicant.full_name} already has an application for {posting.vacancy_id}.")
    app = A.objects.create(control_no=_next_control_no(), posting=posting, applicant=applicant,
                           received_on=received_on, received_how=how, created_by=user)
    note = f"{posting.vacancy_id}, received {received_on:%b %d, %Y}"
    if app.late:
        note += " (outside the posting period)"
    _log(app, user, "receive", note)
    return app


@transaction.atomic
def set_checklist(acting, user, app, values, complete_by=None):
    app = A.objects.select_for_update().select_related("posting", "applicant").get(pk=app.pk)
    if not may_check(acting, app):
        raise ValidationError("You cannot check this application.")
    if app.status == A.WITHDRAWN:
        raise ValidationError("The application was withdrawn.")
    allowed = dict(A.DOC_CHOICES)
    app.checklist = {k: values.get(k, "") for k, _ in app.posting.checklist_items() if values.get(k, "") in allowed}
    app.status = status_for(app)
    if complete_by and complete_by < app.received_on:
        raise ValidationError("The date to complete the documents cannot be before the date received.")
    app.complete_by = complete_by if app.status == A.INCOMPLETE else None
    app.save(update_fields=["checklist", "status", "complete_by"])
    rows = checklist_rows(app)
    n_ok = sum(1 for _, _, v in rows if v in (A.DOC_COMPLETE, A.DOC_NA))
    _log(app, user, "checklist", f"{n_ok} of {len(rows)} complete or not applicable: {app.get_status_display()}")
    return app


@transaction.atomic
def withdraw(acting, user, app, reason):
    app = A.objects.select_for_update().select_related("applicant").get(pk=app.pk)
    reason = " ".join((reason or "").split())
    if not may_check(acting, app) or app.status == A.WITHDRAWN:
        raise ValidationError("You cannot withdraw this application.")
    if not reason:
        raise ValidationError("Type the reason (e.g. the applicant's letter withdrawing it).")
    app.status = A.WITHDRAWN
    app.save(update_fields=["status"])
    _log(app, user, "withdraw", reason)
    return app


@transaction.atomic
def undo_withdraw(acting, user, app, reason):
    app = A.objects.select_for_update().select_related("applicant", "posting").get(pk=app.pk)
    reason = " ".join((reason or "").split())
    if not may_check(acting, app) or app.status != A.WITHDRAWN:
        raise ValidationError("Nothing to undo.")
    if not reason:
        raise ValidationError("Type the reason.")
    app.status = A.RECEIVED
    app.status = status_for(app)
    app.save(update_fields=["status"])
    _log(app, user, "reopen", reason)
    return app


@transaction.atomic
def edit_applicant(acting, user, applicant, data, confirm=False):
    if not may_encode(acting) or own(acting, applicant):
        raise ValidationError("You cannot change this applicant's details.")
    fields = clean_applicant(data)
    dups = duplicates(fields, exclude_pk=applicant.pk)
    if dups and not confirm:
        exc = ValidationError("Another applicant record has the same name and date of birth, email or mobile "
                              "number. Tick \"Save anyway\" if they are different people.")
        exc.duplicates = dups
        raise exc
    changed = [Applicant._meta.get_field(k).verbose_name for k, v in fields.items() if getattr(applicant, k) != v]
    for k, v in fields.items():
        setattr(applicant, k, v)
    applicant.save()
    last = applicant.applications.order_by("-pk").first()
    if last and changed:
        _log(last, user, "applicant_edit", "Changed: " + ", ".join(str(c) for c in changed))
    return applicant


# --- notice texts (D10: HR copies them into an email) ------------------------------------------------------

def _sign_off():
    return "Human Resource Management Unit\nBataraza District Hospital"


def received_text(app):
    p = app.posting
    return (f"Dear {app.applicant.first_name} {app.applicant.surname},\n\n"
            f"We received your application for {p.position_title} ({p.vacancy_id}) on "
            f"{app.received_on:%B %d, %Y}. Your Control No. is {app.control_no}. Please mention it when you "
            "contact us about this application.\n\n"
            "We will screen all applications after the deadline and tell you the result.\n\n"
            "Thank you,\n" + _sign_off())


def incomplete_text(app):
    p = app.posting
    lines = "\n".join(f"- {m}" for m in missing(app))
    by = f" on or before {app.complete_by:%B %d, %Y}" if app.complete_by else ""
    return (f"Dear {app.applicant.first_name} {app.applicant.surname},\n\n"
            f"Thank you for applying for {p.position_title} ({p.vacancy_id}), Control No. {app.control_no}. "
            f"The following documents are missing or incomplete:\n{lines}\n\n"
            f"Please submit them{by}. Applications with incomplete documents may not be considered.\n\n"
            "Thank you,\n" + _sign_off())


def notices(app):
    out = [("received", "Application received", received_text(app))]
    if app.status == A.INCOMPLETE:
        out.append(("incomplete", "Documents incomplete", incomplete_text(app)))
    from . import screening
    text = screening.result_text(app)
    if text:
        out.append(("result", "Result of the preliminary evaluation", text))
    from . import selection
    text = selection.result_text(app)
    if text:
        out.append(("selection", "Result of the selection", text))
    return out
