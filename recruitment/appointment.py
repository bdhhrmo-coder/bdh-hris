"""Appointment and handoff, Recruitment Phase 5 (CLAUDE.md §29E). Built 2027-01-02 for a later release.

Lean on purpose (D5): the Onboarding and Offboarding Module does not exist yet, so this part only records what
happens between the final selection and the new hire's first days, and hands over:

- the start date and contract / appointment reference, once the outcome is final (COSP: approved by the COH;
  plantilla: appointed by the Governor, D2);
- the pre-employment requirements (BDH-ADM-AO-01F51) as a checklist with a due date, and a copyable notice (D10);
- the employee record: an HR Administrator creates it from the applicant's details (D5), typing the Employee ID,
  or links an existing record (a returning employee, or a BDH employee who applied). Possible duplicates (same
  name and date of birth, email or mobile) are shown first and a new record needs "this is a different person";
- the orientation (BDH-ADM-HR-01F18): date of each part, who oriented, the dates the employee signed and the AO
  confirmed (signatures stay on paper); printable F18 filled in;
- a handoff checklist worked out from the records (login account, plantilla holder, orientation). An HR
  Administrator marks it handed over once the employee record exists; the rest is shown, never a block.

Nothing here changes the plantilla list (D4: the Provincial HRMO owns it) or creates a login account (the System
Administrator does, as for every employee). Who: HR Processors and HR Administrators record; only an HR
Administrator creates or links the employee record and marks the handover. Nobody on their own application.
"""

from datetime import date

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from accounts.models import RoleAssignment as R
from employees.models import Employee

from . import applications as AP
from . import requests as RQ
from .models import (Appointment as AM, AppointmentAction, ORIENTATION_PARTS, PlantillaItem, REQUIREMENTS,
                     RecruitmentRequest as RR, Selection as SEL)

REQ_COMPLETE, REQ_PENDING, REQ_NA = "C", "P", "NA"
REQ_CHOICES = [(REQ_COMPLETE, "Submitted"), (REQ_PENDING, "Pending"), (REQ_NA, "Not applicable")]


def _clean(v, n):
    return " ".join((v or "").split())[:n]


def _date(raw, label, allow_future=True, required=True):
    if not raw:
        if required:
            raise ValidationError(f"Enter the {label}.")
        return None
    try:
        d = raw if isinstance(raw, date) else date.fromisoformat(raw)
    except ValueError:
        raise ValidationError(f"Enter the {label}.")
    if not allow_future and d > timezone.localdate():
        raise ValidationError(f"The {label} cannot be in the future.")
    return d


def _log(a, user, action, notes=""):
    AppointmentAction.objects.create(appointment=a, action=action, notes=notes[:500], acted_by=user)


def plantilla(s):
    return s.posting.request.track == RR.PLANTILLA


def is_final(s):
    """The outcome is final: COSP approved by the COH; plantilla appointed by the Governor."""
    return s.status == SEL.APPOINTED or (s.status == SEL.APPROVED and not plantilla(s))


def _own(acting, s):
    return AP.own(acting, s.application.applicant)


def may_record(acting, s):
    return RQ.is_hr(acting) and not _own(acting, s)


def may_manage_employee(acting, s):
    return acting is not None and acting.has_role(R.HR_ADMINISTRATOR) and not _own(acting, s)


def _open(a):
    if a.handed_off_on:
        raise ValidationError("It was handed over. Undo the handover first.")


@transaction.atomic
def record(acting, user, s, data):
    s = SEL.objects.select_for_update().select_related("posting__request", "application__applicant").get(pk=s.pk)
    if not may_record(acting, s):
        raise ValidationError("HR records the appointment, never on their own application.")
    if not is_final(s):
        raise ValidationError("The selection is not final yet (COSP: approved by the COH; plantilla: appointed "
                              "by the Governor).")
    start = _date(data.get("reporting_on"), "start date")
    ref = _clean(data.get("reference"), 120) or (s.capitol_ref if plantilla(s) else "")
    a = getattr(s, "appointment", None)
    if a is None:
        a = AM.objects.create(selection=s, reporting_on=start, reference=ref, recorded_by=user,
                              requirements={k: REQ_PENDING for k, _ in REQUIREMENTS})
        _log(a, user, "record", f"start {start:%b %d, %Y}" + (f"; ref. {ref}" if ref else ""))
    else:
        _open(a)
        a.reporting_on, a.reference = start, ref
        a.save(update_fields=["reporting_on", "reference"])
        _log(a, user, "edit", f"start {start:%b %d, %Y}" + (f"; ref. {ref}" if ref else ""))
    return a


@transaction.atomic
def set_requirements(acting, user, a, data):
    a = AM.objects.select_for_update().select_related("selection__application__applicant").get(pk=a.pk)
    if not may_record(acting, a.selection):
        raise ValidationError("HR checks the requirements, never on their own application.")
    _open(a)
    values = {}
    for k, _ in REQUIREMENTS:
        v = data.get(f"req_{k}", REQ_PENDING)
        values[k] = v if v in dict(REQ_CHOICES) else REQ_PENDING
    a.requirements = values
    a.requirements_due = _date(data.get("requirements_due"), "due date", required=False)
    a.save(update_fields=["requirements", "requirements_due"])
    _log(a, user, "requirements", f"{len(pending(a))} pending")


def requirement_rows(a):
    have = a.requirements or {}
    return [(k, label, have.get(k, REQ_PENDING)) for k, label in REQUIREMENTS]


def pending(a):
    return [label for k, label, v in requirement_rows(a) if v == REQ_PENDING]


# --- employee record -----------------------------------------------------------------------------------------

def _digits(v):
    d = "".join(ch for ch in (v or "") if ch.isdigit())
    return d[-10:] if len(d) >= 10 else ""


def duplicates(a):
    """Existing employee records that may be the same person (name + date of birth, email, mobile), and the
    employee the applicant was linked to when they applied (a BDH employee)."""
    ap = a.selection.application.applicant
    q = Q(surname__iexact=ap.surname, first_name__iexact=ap.first_name, date_of_birth=ap.birth_date)
    if ap.email:
        q |= Q(email__iexact=ap.email)
    if ap.employee_id:
        q |= Q(pk=ap.employee_id)
    found = list(Employee.objects.filter(q))
    mob = _digits(ap.mobile)
    if mob:
        seen = {e.pk for e in found}
        found += [e for e in Employee.objects.exclude(telephone_mobile="").exclude(pk__in=seen)
                  if _digits(e.telephone_mobile) == mob]
    return found


@transaction.atomic
def create_employee(acting, user, a, data):
    a = AM.objects.select_for_update().select_related("selection__posting__request", "selection__application__applicant") \
        .get(pk=a.pk)
    s = a.selection
    if not may_manage_employee(acting, s):
        raise ValidationError("Only an HR Administrator creates the employee record (D5), never their own.")
    _open(a)
    if a.employee_id:
        raise ValidationError("The employee record is already created or linked.")
    emp_id = _clean(data.get("employee_id"), 20)
    if not emp_id:
        raise ValidationError("Type the Employee ID to give the new employee.")
    if Employee.objects.filter(employee_id__iexact=emp_id).exists():
        raise ValidationError(f"Employee ID {emp_id} is already used.")
    if duplicates(a) and data.get("confirm_new") != "1":
        raise ValidationError("Possible existing record found. Link it, or tick \"This is a different person\".")
    ap, p = s.application.applicant, s.posting
    try:
        with transaction.atomic():
            e = Employee.objects.create(
                employee_id=emp_id, surname=ap.surname, first_name=ap.first_name, middle_name=ap.middle_name,
                name_extension=ap.name_ext, date_of_birth=ap.birth_date, email=ap.email,
                telephone_mobile=ap.mobile, residential_address=ap.address, position=p.position_title,
                item_plantilla_no=p.item_no if plantilla(s) else "", salary_grade=p.salary_grade,
                employment_status=(Employee.EMPLOYMENT_STATUS_REGULAR if plantilla(s)
                                   else Employee.EMPLOYMENT_STATUS_COSP),
                date_hired=a.reporting_on, is_active=True)
    except IntegrityError:
        raise ValidationError(f"Employee ID {emp_id} is already used.")
    if p.section_id:
        e.sections.add(p.section_id)
    ap.employee = e
    ap.save(update_fields=["employee"])
    a.employee, a.employee_linked = e, False
    a.save(update_fields=["employee", "employee_linked"])
    _log(a, user, "create_employee", f"Employee ID {emp_id}")
    return e


@transaction.atomic
def link_employee(acting, user, a, employee_pk):
    a = AM.objects.select_for_update().select_related("selection__application__applicant").get(pk=a.pk)
    s = a.selection
    if not may_manage_employee(acting, s):
        raise ValidationError("Only an HR Administrator links the employee record, never their own.")
    _open(a)
    if a.employee_id:
        raise ValidationError("The employee record is already created or linked.")
    e = next((x for x in duplicates(a) if str(x.pk) == str(employee_pk)), None)
    if e is None:
        raise ValidationError("Choose one of the records found.")
    ap = s.application.applicant
    if ap.employee_id != e.pk:
        ap.employee = e
        ap.save(update_fields=["employee"])
    a.employee, a.employee_linked = e, True
    a.save(update_fields=["employee", "employee_linked"])
    _log(a, user, "link_employee", f"Employee ID {e.employee_id}. Update the record on the employee page.")
    return e


# --- orientation (F18) ----------------------------------------------------------------------------------------

@transaction.atomic
def set_orientation(acting, user, a, data):
    a = AM.objects.select_for_update().select_related("selection__application__applicant").get(pk=a.pk)
    if not may_record(acting, a.selection):
        raise ValidationError("HR records the orientation, never on their own application.")
    _open(a)
    parts = {}
    for k, label in ORIENTATION_PARTS:
        on = _date(data.get(f"part_{k}"), f"date {label} was completed", allow_future=False, required=False)
        by = _clean(data.get(f"by_{k}"), 100)
        if on:
            if not by:
                raise ValidationError(f"Type who oriented the employee on {label}.")
            parts[k] = {"on": on.isoformat(), "by": by}
    a.orientation = parts
    a.oriented_on = _date(data.get("oriented_on"), "date of orientation", allow_future=False, required=False)
    a.acknowledged_on = _date(data.get("acknowledged_on"), "date the employee signed the F18",
                              allow_future=False, required=False)
    a.confirmed_on = _date(data.get("confirmed_on"), "date the AO confirmed the F18", allow_future=False,
                           required=False)
    if (a.acknowledged_on or a.confirmed_on) and len(parts) < len(ORIENTATION_PARTS):
        raise ValidationError("Record the date of every part of the orientation before the F18 signatures.")
    if a.confirmed_on and not a.acknowledged_on:
        raise ValidationError("The employee signs the F18 before the AO confirms it.")
    a.save(update_fields=["orientation", "oriented_on", "acknowledged_on", "confirmed_on"])
    _log(a, user, "orientation", f"{len(parts)} of {len(ORIENTATION_PARTS)} parts")


def orientation_rows(a):
    have = a.orientation or {}
    out = []
    for k, label in ORIENTATION_PARTS:
        x = have.get(k) or {}
        on = date.fromisoformat(x["on"]) if x.get("on") else None
        out.append((k, label, on, x.get("by", "")))
    return out


def completed_on(a):
    """F18 "Date orientation completed": the last part's date, once every part is done."""
    dates = [on for _, _, on, _ in orientation_rows(a)]
    return max(dates) if dates and all(dates) else None


# --- handoff ----------------------------------------------------------------------------------------------------

def handoff_checks(a):
    """(label, done, note) worked out from the records; shown, never a block except the employee record."""
    s, e = a.selection, a.employee
    out = [
        ("Appointment recorded (start date)", True, f"{a.reporting_on:%b %d, %Y}"),
        ("Pre-employment requirements complete (F51)", not pending(a),
         f"{len(pending(a))} pending" if pending(a) else ""),
        ("Employee record created or linked (HR Administrator)", e is not None,
         f"Employee ID {e.employee_id}" if e else ""),
        ("Login account made (System Administrator)", bool(e and e.user_id), ""),
    ]
    if plantilla(s):
        item = PlantillaItem.objects.filter(item_no=s.posting.item_no).first() if s.posting.item_no else None
        holder = getattr(getattr(item, "current", None), "employee_id", None) if item else None
        out.append(("Plantilla List: holder updated (from the Provincial HRMO copy or the item page)",
                    bool(e and holder == e.pk), s.posting.item_no or "no item no."))
    out.append(("Orientation completed, F18 signed and confirmed", bool(completed_on(a) and a.acknowledged_on
                                                                          and a.confirmed_on), ""))
    return out


@transaction.atomic
def handoff(acting, user, a):
    a = AM.objects.select_for_update().select_related("selection__application__applicant").get(pk=a.pk)
    if not may_manage_employee(acting, a.selection):
        raise ValidationError("Only an HR Administrator marks the handover, never their own.")
    _open(a)
    if a.employee_id is None:
        raise ValidationError("Create or link the employee record first.")
    a.handed_off_on, a.handed_off_by = timezone.localdate(), user
    a.save(update_fields=["handed_off_on", "handed_off_by"])
    open_items = [label for label, done, _ in handoff_checks(a) if not done]
    _log(a, user, "handoff", ("Still open: " + "; ".join(open_items)) if open_items else "All items done")


@transaction.atomic
def reopen(acting, user, a, reason):
    a = AM.objects.select_for_update().select_related("selection__application__applicant").get(pk=a.pk)
    reason = _clean(reason, 300)
    if not may_manage_employee(acting, a.selection):
        raise ValidationError("Only an HR Administrator undoes the handover.")
    if not a.handed_off_on:
        raise ValidationError("It was not handed over.")
    if not reason:
        raise ValidationError("Type the reason.")
    a.handed_off_on, a.handed_off_by = None, None
    a.save(update_fields=["handed_off_on", "handed_off_by"])
    _log(a, user, "reopen", reason)


def status_text(a):
    if a.handed_off_on:
        return "Handed over"
    if a.employee_id is None:
        return "Waiting: employee record"
    if not (completed_on(a) and a.acknowledged_on and a.confirmed_on):
        return "Waiting: orientation"
    return "Ready to hand over"


# --- notice text (D10) -----------------------------------------------------------------------------------------

def requirements_text(a):
    items = pending(a)
    if not items:
        return None
    s = a.selection
    ap, p = s.application.applicant, s.posting
    lines = "\n".join(f"- {x}" for x in items)
    by = f" on or before {a.requirements_due:%B %d, %Y}" if a.requirements_due else ""
    return (f"Dear {ap.first_name} {ap.surname},\n\nWelcome to Bataraza District Hospital. To finalize your "
            f"employment as {p.position_title}, starting {a.reporting_on:%B %d, %Y}, please submit the following "
            f"pre-employment requirements{by}:\n{lines}\n\nIncomplete submission may delay the processing of your "
            "employment.\n\nThank you,\n" + AP._sign_off())
