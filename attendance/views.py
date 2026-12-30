from accounts import branding
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render

from accounts.one_at_a_time import one_at_a_time
from printouts.http import pdf_response

from .deductions import sync_undertime_deduction
from .forms import ActionForm, BiometricImportForm, MinorEmployeeForm, formset_rows, line_formset, save_lines
from .importer import import_biometric_file
from .models import AttendanceCorrectionRequest, AttendanceCorrectionRequestAction, AttendanceRecord, BiometricColumnMapping
from .notifications import notify_status_change
from .permissions import (
    available_actions,
    can_view_correction_request,
    get_acting_employee,
    is_administrative_officer,
    is_hr,
    is_hr_administrator,
    is_hr_processor,
    is_validator_for,
    visible_correction_requests_for,
)


@login_required
def biometric_import(request):
    acting_employee = get_acting_employee(request.user)
    if not is_hr(acting_employee):
        raise PermissionDenied("Only HR may import biometric attendance data.")

    mapping = BiometricColumnMapping.get_active()
    batch = None
    if request.method == "POST":
        form = BiometricImportForm(request.POST, request.FILES)
        if form.is_valid():
            if mapping is None:
                messages.error(request, "No active biometric column mapping is configured. Contact HR Admin.")
            else:
                batch = import_biometric_file(form.cleaned_data["file"].file, form.cleaned_data["file"].name, mapping, request.user)
                messages.success(
                    request,
                    f"Imported {batch.imported_count} record(s), skipped {batch.skipped_count} "
                    f"(already manually corrected), {batch.error_count} error(s).",
                )
    else:
        form = BiometricImportForm()

    return render(request, "attendance/biometric_import.html", {"form": form, "mapping": mapping, "batch": batch})


@login_required
def my_attendance(request):
    acting_employee = get_acting_employee(request.user)
    if acting_employee is None:
        raise PermissionDenied("No employee record is linked to your account.")
    records = acting_employee.attendance_records.all()
    corrections = acting_employee.attendance_correction_requests.prefetch_related("lines")
    # The correction section starts closed, unless one was returned and needs the employee's action.
    has_returned = corrections.filter(status=AttendanceCorrectionRequest.RETURNED).exists()
    return render(request, "attendance/my_attendance.html",
                  {"records": records, "corrections": corrections, "has_returned": has_returned})


def _line_editor_context(formset, *, formal):
    return {
        "formset": formset,
        "rows": formset_rows(formset),
        "formal": formal,
        "max_lines": AttendanceCorrectionRequest.MAX_LINES,
        "reason_choices": AttendanceCorrectionRequest.REASON_CATEGORY_CHOICES,
        "ictu_reasons": sorted(AttendanceCorrectionRequest.ICTU_VALIDATED_REASONS),
        "detail_reasons": sorted(AttendanceCorrectionRequest.REASONS_NEEDING_DETAILS),
    }


def _render_fk(request, key, context, *, formset, emp_form=None, correction=None):
    """Kaagapay form framework (one column) for the correction pages, when `key` is switched on
    (settings.FORMKIT_FORMS). Same line editor, same POST; layout only. Returns None when off."""
    from formkit.spec import enabled
    if not enabled(key):
        return None
    from dataclasses import replace

    from django.urls import reverse
    from django.utils.html import format_html

    from accounts.templatetags.badges import stage_badge
    from formkit.spec import Section, formkit_context

    from .formspec import FORMAL_ROUTE, FORMAL_SPEC, MINOR_ROUTE, MINOR_SPEC, line_errors
    formal = key == "attendance"
    spec, route = (FORMAL_SPEC, FORMAL_ROUTE) if formal else (MINOR_SPEC, MINOR_ROUTE)
    if correction is not None:
        spec = replace(spec, sections=tuple(s for s in spec.sections if s.key == "lines")
                       + (Section("note", "Note to the approver", template="attendance/fk/_resubmit_note.html"),))
        crumbs = (("Request", reverse("attendance:correction_detail", args=[correction.pk])), ("Edit and resubmit", None))
        cancel, status = reverse("attendance:correction_detail", args=[correction.pk]), stage_badge(correction)
    elif formal:
        crumbs = (("My Attendance", reverse("attendance:my_attendance")), ("Request a correction", None))
        cancel, status = reverse("attendance:my_attendance"), ""
    else:
        crumbs = (("Attendance corrections", reverse("attendance:correction_queue")), ("Minor correction", None))
        cancel, status = reverse("attendance:correction_queue"), ""
    if not status:
        status = format_html('<span class="badge fk-badge-new">New, not yet filed</span>')
    context.update(formkit_context(replace(spec, breadcrumb=crumbs), emp_form, status_html=status, route=route,
                                   cancel_url=cancel, extra_errors=line_errors(formset)))
    return render(request, "attendance/correction_fk.html", context)


def _log(correction, action, user, notes=""):
    AttendanceCorrectionRequestAction.objects.create(
        request=correction, action=action, resulting_status=correction.status, notes=notes, acted_by=user,
    )


@login_required
def formal_correction_apply(request):
    acting_employee = get_acting_employee(request.user)
    if acting_employee is None:
        raise PermissionDenied("No employee record is linked to your account.")

    formset = line_formset(request.POST if request.method == "POST" else None, formal=True, employee=acting_employee)
    if request.method == "POST" and formset.is_valid():
        with transaction.atomic():
            correction = AttendanceCorrectionRequest.objects.create(
                employee=acting_employee, correction_type=AttendanceCorrectionRequest.FORMAL, filed_by=request.user,
            )
            save_lines(correction, formset)
            _log(correction, "submit", request.user)
        notify_status_change(correction)
        messages.success(request, "Attendance correction request submitted.")
        return redirect("attendance:my_attendance")

    context = _line_editor_context(formset, formal=True)
    return (_render_fk(request, "attendance", context, formset=formset)
            or render(request, "attendance/formal_correction_apply.html", context))


def _finalize_correction(correction, actor_user):
    """Single point of commitment: only here does the correction actually
    write to AttendanceRecord (one per line) and sync the undertime->VL
    deduction."""
    from .models import entry_summary

    for line in correction.lines.all():
        existing = AttendanceRecord.objects.filter(employee=correction.employee, date=line.date).first()
        # fix-r3 item 4 (decision 9 = A): keep the entry this approval replaces.
        line.earlier_entry = entry_summary(existing)[:200]
        line.earlier_saved = True
        line.save(update_fields=["earlier_entry", "earlier_saved"])
        record, _ = AttendanceRecord.objects.get_or_create(
            employee=correction.employee, date=line.date, defaults={"recorded_by": actor_user},
        )
        # Undertime is still worked out from the first in and last regular
        # out; the break and OT logs are stored as given (2026-11-03).
        record.time_in = None if line.is_absent else line.first_in
        record.time_out = None if line.is_absent else line.last_out
        for name in ("am_out", "pm_in", "ot_in", "ot_out"):
            setattr(record, name, None if line.is_absent else getattr(line, name))
        record.is_absent = line.is_absent
        record.source = AttendanceRecord.SOURCE_MANUAL
        record.recorded_by = actor_user
        record.notes = f"Corrected via {correction.get_correction_type_display()} request #{correction.pk}."
        record.save()
        sync_undertime_deduction(record, actor_user)


@login_required
def minor_correction_create(request):
    acting_employee = get_acting_employee(request.user)
    if not is_hr_processor(acting_employee) and not is_hr_administrator(acting_employee):
        raise PermissionDenied("Only HR may file a minor administrative attendance correction.")

    if request.method == "POST":
        emp_form = MinorEmployeeForm(request.POST)
        employee = emp_form.cleaned_data["employee"] if emp_form.is_valid() else None
        if employee is not None and employee.pk == acting_employee.pk:
            # Never on one's own attendance (owner decision 2026-10-26).
            emp_form.add_error("employee", "Another HR staff member must file a correction of your own attendance.")
            employee = None
        formset = line_formset(request.POST, formal=False, employee=employee)
        if employee is not None and formset.is_valid():
            with transaction.atomic():
                correction = AttendanceCorrectionRequest.objects.create(
                    employee=employee, correction_type=AttendanceCorrectionRequest.MINOR, filed_by=request.user,
                )
                save_lines(correction, formset)
                _log(correction, "submit", request.user)
                if is_hr_administrator(acting_employee):
                    # HR Administrator filing it themselves IS the
                    # authorization (§3) - no point routing it back to the
                    # same role. Only the final APPROVED status is notified.
                    _finalize_correction(correction, request.user)
                    correction.status = AttendanceCorrectionRequest.APPROVED
                    correction.save(update_fields=["status", "updated_at"])
                    _log(correction, "approve", request.user, "Self-authorized by HR Administrator.")
            notify_status_change(correction)
            if correction.status == AttendanceCorrectionRequest.APPROVED:
                messages.success(request, "Correction recorded and authorized.")
            else:
                messages.success(request, "Correction filed. Awaiting HR Administrator authorization.")
            return redirect("attendance:correction_queue")
    else:
        emp_form = MinorEmployeeForm()
        formset = line_formset(None, formal=False)

    context = {"emp_form": emp_form, **_line_editor_context(formset, formal=False)}
    return (_render_fk(request, "attendance_minor", context, formset=formset, emp_form=emp_form)
            or render(request, "attendance/minor_correction_create.html", context))


def _is_filer(acting_employee, user, correction):
    if correction.correction_type == AttendanceCorrectionRequest.FORMAL:
        return acting_employee is not None and acting_employee.pk == correction.employee_id
    return correction.filed_by_id == user.pk


@login_required
@one_at_a_time(AttendanceCorrectionRequest)
def correction_edit(request, pk):
    """The filer fixes a RETURNED request and sends it again. It starts
    over from the first approval step (owner decision 2026-10-07); the
    return and its remark stay in the history."""
    acting_employee = get_acting_employee(request.user)
    correction = get_object_or_404(AttendanceCorrectionRequest, pk=pk)
    if not _is_filer(acting_employee, request.user, correction):
        raise PermissionDenied("Only the person who filed this request can edit it.")
    if correction.status != AttendanceCorrectionRequest.RETURNED:
        messages.error(request, "Only a returned request can be edited.")
        return redirect("attendance:correction_detail", pk=pk)

    formal = correction.correction_type == AttendanceCorrectionRequest.FORMAL
    formset = line_formset(request.POST if request.method == "POST" else None, formal=formal,
                           employee=correction.employee, request_obj=correction)
    if request.method == "POST" and formset.is_valid():
        with transaction.atomic():
            save_lines(correction, formset)
            correction.status = AttendanceCorrectionRequest.SUBMITTED
            correction.save(update_fields=["status", "updated_at"])
            _log(correction, "resubmit", request.user, request.POST.get("resubmit_note", "").strip()[:255])
        notify_status_change(correction)
        messages.success(request, "Request resubmitted. It starts again from the first approval step.")
        return redirect("attendance:correction_detail", pk=pk)

    context = {"correction": correction, "latest_return": correction.latest_return(),
               **_line_editor_context(formset, formal=formal)}
    return (_render_fk(request, "attendance" if formal else "attendance_minor", context, formset=formset,
                       correction=correction)
            or render(request, "attendance/correction_edit.html", context))


@login_required
def correction_queue(request):
    acting_employee = get_acting_employee(request.user)
    requests = (visible_correction_requests_for(acting_employee).select_related("employee")
                .prefetch_related("lines").order_by("submitted_at", "pk"))  # oldest first (owner, 2026-10-06)
    return render(request, "attendance/correction_queue.html", {"requests": requests})


@login_required
def correction_detail(request, pk):
    """Lines, return history and - for whoever acts next - the
    Approve/Validate/Return buttons (whole request only)."""
    acting_employee = get_acting_employee(request.user)
    correction = get_object_or_404(AttendanceCorrectionRequest.objects.select_related("employee"), pk=pk)
    if not (can_view_correction_request(acting_employee, correction) or _is_filer(acting_employee, request.user, correction)):
        raise PermissionDenied("You are not authorized to view this correction request.")
    return render(request, "attendance/correction_detail.html", {
        "correction": correction,
        "lines": correction.sorted_lines,
        "history": correction.actions.select_related("acted_by__employee").order_by("acted_at", "pk"),
        "actions": available_actions(acting_employee, correction),
        "can_edit": correction.is_returned and _is_filer(acting_employee, request.user, correction),
        "action_form": ActionForm(),
    })


_NEXT_STATUS = {
    "validate": AttendanceCorrectionRequest.VALIDATED,
    "process": AttendanceCorrectionRequest.PROCESSED_BY_HR,
    "approve": AttendanceCorrectionRequest.APPROVED,
    "return": AttendanceCorrectionRequest.RETURNED,
    "reject": AttendanceCorrectionRequest.REJECTED,
}


@login_required
@one_at_a_time(AttendanceCorrectionRequest)
def correction_action(request, pk):
    """Single POST endpoint for every routing step. The whole request is
    acted on - there is no line-by-line approval (Batch 2, Item 6)."""
    if request.method != "POST":
        return redirect("attendance:correction_detail", pk=pk)
    acting_employee = get_acting_employee(request.user)
    if acting_employee is None:
        raise PermissionDenied("No employee record is linked to your account.")
    correction = get_object_or_404(AttendanceCorrectionRequest, pk=pk)
    form = ActionForm(request.POST)
    action = request.POST.get("action")
    if action not in {code for code, _ in available_actions(acting_employee, correction)}:
        raise PermissionDenied("You are not authorized to take this action on this request.")
    if not form.is_valid():
        messages.error(request, " ".join(e for errs in form.errors.values() for e in errs))
        return redirect("attendance:correction_detail", pk=pk)

    from accounts.models import RoleAssignment as RA
    from leave.permissions import oic_repeat_guard

    R = AttendanceCorrectionRequest
    ao_step = correction.correction_type == R.FORMAL and correction.status in (R.VALIDATED, R.PROCESSED_BY_HR)
    oic_error, notes = oic_repeat_guard(acting_employee, correction, RA.ADMINISTRATIVE_OFFICER if ao_step else None,
                                        form.cleaned_data["notes"], action=action)
    if oic_error:  # Item 5
        messages.error(request, oic_error)
        return redirect("attendance:correction_detail", pk=pk)
    with transaction.atomic():
        if action == "approve":
            _finalize_correction(correction, request.user)
        correction.status = _NEXT_STATUS[action]
        correction.save(update_fields=["status", "updated_at"])
        _log(correction, action, request.user, notes)
    notify_status_change(correction)
    messages.success(request, "Action recorded.")
    return redirect("attendance:correction_queue")


@login_required
def print_correction_form(request, pk):
    """Missed Log Justification Form, BDH-ADM-AO-01F10 Rev. 2 (see
    attendance/correction_form.py). FORMAL corrections only - MINOR ones
    are HR's internal record fixes and have no employee form."""
    from .correction_form import render_pdf

    acting_employee = get_acting_employee(request.user)
    correction = get_object_or_404(AttendanceCorrectionRequest, pk=pk, correction_type=AttendanceCorrectionRequest.FORMAL)
    if not can_view_correction_request(acting_employee, correction):
        raise PermissionDenied("You are not authorized to view this correction request.")
    return pdf_response(
        request, lambda: render_pdf(correction, printed_by=request.user),
        f"Missed-Log-Justification_{correction.employee.surname}_{correction.pk}.pdf", "attendance:my_attendance",
    )


@login_required
def approved_corrections(request):
    """fix-r3 item 4 (owner decisions 8 = A, 9 = A, 10 = A; 2026-12-07): HR Processors and HR Administrators
    only. Read-only list of approved corrections by corrected date, with Print and Excel. Nothing is stored;
    HR still verifies and posts each one to the official daily time record."""
    from datetime import date as _date

    from employees.models import Employee

    from . import approved

    acting_employee = get_acting_employee(request.user)
    if not (is_hr_processor(acting_employee) or is_hr_administrator(acting_employee)):
        raise PermissionDenied("Only HR may see the approved attendance corrections.")
    first, last = approved.month_bounds()

    def _d(name, default):
        try:
            return _date.fromisoformat(request.GET.get(name, "")) if request.GET.get(name) else default
        except ValueError:
            return default

    date_from, date_to = _d("from", first), _d("to", last)
    if date_to < date_from:
        date_from, date_to = date_to, date_from
    area = request.GET.get("area", "")
    emp = request.GET.get("employee", "")
    employee_id = int(emp) if emp.isdigit() else None
    data = approved.rows(date_from, date_to, area, employee_id)
    if request.GET.get("format") == "xlsx":
        from dashboard.exports import _xlsx_response

        return _xlsx_response(f"{branding.file_prefix()}_Approved_Attendance_Corrections_{date_from:%Y-%m-%d}_{date_to:%Y-%m-%d}",
                              [("Approved corrections", approved.XLSX_HEADER, approved.xlsx_rows(data))])
    return render(request, "attendance/approved_corrections.html", {
        "rows": data, "date_from": date_from, "date_to": date_to, "area": area, "employee_id": employee_id,
        "areas": approved.area_choices(),
        "employees": Employee.objects.filter(attendance_correction_requests__status=AttendanceCorrectionRequest.APPROVED)
        .distinct().order_by("surname", "first_name"),
        "query": request.GET.urlencode(),
    })
