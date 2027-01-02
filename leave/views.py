from datetime import date

from leave.permissions import RETURN_NEEDS_REMARK
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from accounts.one_at_a_time import one_at_a_time
from employees.permissions import get_acting_employee

from . import cto_cover
from .balance_cards import balance_cards
from .balance_panels import leave_panels
from .balances import compute_available_balance
from .csc_form6 import render_pdf as render_csc_form6_pdf
from .cosp_leave_form import render_pdf as render_cosp_leave_form_pdf
from .forms import LeaveApplicationForm
from .models import LeaveApplication, LeaveApplicationAction, LeaveCreditTransaction, LeaveType
from .notifications import notify_status_change
from .permissions import (
    can_act_ao_step,
    oic_repeat_guard,
    can_act_coh_step,
    can_act_hr_step,
    UNIT_STEP,
    can_endorse,
    can_endorse_second,
    supervisor_step_result,
    can_record_capitol_decision,
    can_view_application,
    print_wait_reason,
    capitol_applications_for,
    coh_filed_regular,
    visible_applications_for,
)


def _render_form(request, form, acting_employee, application=None):
    import json

    from django.conf import settings

    selected = form["leave_type"].value() or ""
    is_cosp = acting_employee.employment_status == "COSP"
    context = {
        "form": form, "panels": leave_panels(acting_employee), "selected_type": str(selected),
        "type_codes": json.dumps(form.type_codes()), "application": application,
        "is_cosp": is_cosp,
    }
    if "leave" not in getattr(settings, "FORMKIT_FORMS", ()):
        return render(request, "leave/leave_apply.html", context)
    # Kaagapay form framework (formkit, Phase 2): same form and POST, three-pane layout.
    from django.urls import reverse
    from django.utils.html import format_html

    from accounts.templatetags.badges import stage_badge
    from accounts.templatetags.ui import filed
    from formkit.spec import formkit_context

    from .formspec import LEAVE_SPEC, ROUTE_COSP, ROUTE_REGULAR

    spec = LEAVE_SPEC
    crumbs = (("My Requests", reverse("leave:my_applications")),
              ("Edit leave application" if application else "Apply for leave", None))
    from dataclasses import replace
    spec = replace(spec, breadcrumb=crumbs)
    if application is not None:
        status_html, reference, filed_html = stage_badge(application), f"Leave application no. {application.pk}", filed(application)
    else:
        status_html, reference, filed_html = format_html('<span class="badge fk-badge-new">New, not yet filed</span>'), "", ""
    # Holidays for the "working days" suggestion (Mon-Fri minus the Holidays list, employees/holidays.py).
    # Display help only: the employee may change the number, and HR still checks it at its step.
    from datetime import timedelta

    from employees.holidays import holiday_dates
    today = timezone.localdate()
    context["fk_holidays"] = sorted(d.isoformat() for d in holiday_dates(today - timedelta(days=366),
                                                                           today + timedelta(days=731)))
    context.update(formkit_context(spec, form, status_html=status_html, reference=reference,
                                   requestor=acting_employee.full_name, filed_html=filed_html,
                                   route=ROUTE_COSP if is_cosp else ROUTE_REGULAR))
    return render(request, "leave/leave_apply_fk.html", context)


@login_required
def leave_apply(request):
    acting_employee = get_acting_employee(request.user)
    if acting_employee is None:
        raise PermissionDenied("No employee record is linked to your account.")

    if request.method == "POST":
        form = LeaveApplicationForm(request.POST, employee=acting_employee)
        if form.is_valid():
            application = form.save(commit=False)
            application.employee = acting_employee
            if _save_with_cto(request, form, application, "submit"):
                notify_status_change(application)
                messages.success(request, "Leave application submitted.")
                return redirect("leave:my_applications")
    else:
        form = LeaveApplicationForm(employee=acting_employee)

    return _render_form(request, form, acting_employee)


def _save_with_cto(request, form, application, action):
    """Saves the application and, for a COSP employee, the days charged to
    CTO (Part 3, leave/cto_cover.py) in one transaction. Returns False (and
    saves nothing) when the CTO days or a balance fail; the error is on the form."""
    employee = application.employee
    from employees.models import Employee

    with transaction.atomic():
        Employee.objects.select_for_update().get(pk=employee.pk)  # one filing at a time per employee
        application.save()
        if form.cleaned_data.get("use_cto"):
            d = form.cleaned_data
            error, plan = cto_cover.check_and_plan(
                employee, application, application.leave_type, application.number_of_days,
                application.start_date, d["cto_days"], d["cto_start_date"], d["cto_end_date"])
            if error:
                form.add_error("cto_days", error)
                transaction.set_rollback(True)
                return False
            cto_cover.attach(application, d["cto_days"], d["cto_start_date"], d["cto_end_date"], plan)
        else:
            cto_cover.detach(application)
        LeaveApplicationAction.objects.create(
            application=application, action=action, resulting_status=application.status, acted_by=request.user,
            notes=cto_cover.split_note(application) if form.offers_cto else "",
        )
    return True


@login_required
@one_at_a_time(LeaveApplication)
def leave_edit(request, pk):
    """Batch 8: the filer corrects their own application before anyone acts
    on it (Submitted), or after it is returned. A returned application is
    resubmitted and starts again from the first step, as with attendance
    corrections. No approval rule changes."""
    acting_employee = get_acting_employee(request.user)
    application = get_object_or_404(LeaveApplication, pk=pk)
    if acting_employee is None or application.employee_id != acting_employee.pk:
        raise PermissionDenied("Only the employee who filed this application can edit it.")
    if not application.is_editable_by_filer():
        messages.error(request, "This application can no longer be edited: it is already being processed.")
        return redirect("leave:leave_detail", pk=pk)

    if request.method == "POST":
        form = LeaveApplicationForm(request.POST, instance=application, employee=acting_employee)
        if form.is_valid():
            was_returned = application.status == LeaveApplication.RETURNED
            application = form.save(commit=False)
            application.status = LeaveApplication.SUBMITTED
            if _save_with_cto(request, form, application, "resubmit" if was_returned else "edit"):
                if was_returned:
                    notify_status_change(application)
                messages.success(request, "Leave application resubmitted." if was_returned else "Leave application updated.")
                return redirect("leave:leave_detail", pk=application.pk)
            application.refresh_from_db()
    else:
        form = LeaveApplicationForm(instance=application, employee=acting_employee)
    return _render_form(request, form, acting_employee, application)


@login_required
@one_at_a_time(LeaveApplication)
def leave_cancel(request, pk):
    """The filer cancels their own application while it is still pending
    (Part 2, owner 2026-11-19). Days already taken (regular leave after HR
    recorded it) are given back; logged as "cancel"."""
    acting_employee = get_acting_employee(request.user)
    application = get_object_or_404(LeaveApplication, pk=pk)
    if request.method != "POST":
        return redirect("leave:leave_detail", pk=pk)
    if acting_employee is None or application.employee_id != acting_employee.pk:
        raise PermissionDenied("Only the employee who filed this application can cancel it.")
    if not application.is_cancellable_by_filer():
        messages.error(request, "Only a pending application can be cancelled. To move an approved leave, "
                                "use Request date change.")
        return redirect("leave:leave_detail", pk=pk)
    notes = request.POST.get("notes", "").strip()[:255]
    application.status = LeaveApplication.CANCELLED
    application.save(update_fields=["status", "updated_at"])
    _restore_credits(application, request.user, "cancelled by the employee")
    cto_cover.follow_leave(application)  # CTO days back to the balance (Part 3)
    LeaveApplicationAction.objects.create(application=application, action="cancel",
                                          resulting_status=application.status, notes=notes, acted_by=request.user)
    messages.success(request, "Leave application cancelled.")
    return redirect("leave:leave_detail", pk=pk)


@login_required
def leave_detail(request, pk):
    acting_employee = get_acting_employee(request.user)
    application = get_object_or_404(LeaveApplication.objects.select_related("employee", "leave_type"), pk=pk)
    if not can_view_application(acting_employee, application):
        raise PermissionDenied("You are not authorized to view this application.")
    from datechange.rules import change_requests_for, date_change_block
    from django.utils import timezone

    own = acting_employee is not None and application.employee_id == acting_employee.pk
    changes = change_requests_for(application)
    applied = next((c for c in changes if c.status == "APPLIED"), None)
    return render(request, "leave/leave_detail.html", {
        "a": application,
        "can_cancel": own and application.is_cancellable_by_filer(),
        "change_block": date_change_block(acting_employee, application, timezone.localdate()) if own else "-",
        "changes": changes,
        "cto_split": cto_cover.split_note(application) if cto_cover.cover_of(application) else "",
        "show_capitol_note": own and applied is not None and not application.is_cosp_route,
        "history": application.actions.select_related("acted_by__employee"),
        "can_edit": acting_employee is not None and application.employee_id == acting_employee.pk
        and application.is_editable_by_filer(),
        "can_record_capitol": can_record_capitol_decision(acting_employee, application),
    })


@login_required
def my_applications(request):
    acting_employee = get_acting_employee(request.user)
    if acting_employee is None:
        raise PermissionDenied("No employee record is linked to your account.")
    applications = acting_employee.leave_applications.select_related("leave_type")
    return render(request, "leave/my_applications.html", {"applications": applications})


@login_required
def leave_queue(request):
    acting_employee = get_acting_employee(request.user)
    applications = visible_applications_for(acting_employee).select_related("employee", "leave_type").order_by(
        "submitted_at", "pk"
    )  # oldest first: first filed, first acted on (owner, 2026-10-06)
    at_capitol = capitol_applications_for(acting_employee).select_related("employee", "leave_type").order_by(
        "submitted_at", "pk")
    from datechange.rules import waiting_for

    return render(request, "leave/leave_queue.html", {"applications": applications, "at_capitol": at_capitol,
                                                      "date_changes": waiting_for(acting_employee, "LEAVE")})


def _finalize_success(application, actor_user):
    """
    Called exactly once per cycle, at the step that takes the days: COH
    approval for the COSP route, HR "record and verify" for the regular
    route (owner 2026-11-03). This is where the balance is actually checked
    and the ledger usage entry is posted.

    Returns an error string if the balance check fails, else None.
    """
    from .forced import charged_type

    # Forced Leave is vacation leave: its days are taken from VL (CSC Sec. 25; owner Decision 2A, 2026-12-02).
    leave_type = charged_type(application.leave_type)
    days = cto_cover.leave_credit_days(application)  # days charged to CTO are not leave credits (Part 3)
    if leave_type.balance_tracking != LeaveType.TRACKING_UNTRACKED and days > 0:
        # Monetization / terminal leave has no inclusive dates: use the filing date.
        as_of = application.start_date or application.submitted_at.date()
        # Two leaves of one employee recorded at the same second: the second reads the balance after the first.
        type(application.employee).objects.select_for_update().get(pk=application.employee_id)
        available = compute_available_balance(application.employee, leave_type, as_of_date=as_of)
        if available is not None and days > available:
            return (
                f"Insufficient {leave_type.name} balance: {available} day(s) available, "
                f"{days} requested."
            )
        LeaveCreditTransaction.objects.create(
            employee=application.employee,
            leave_type=leave_type,
            transaction_type=LeaveCreditTransaction.USED,
            days=-days,
            transaction_date=as_of,
            leave_application=application,
            created_by=actor_user,
        )
    return None


def _restore_credits(application, actor_user, reason):
    """Gives back the days taken for this application, if any are still
    taken (owner 2026-11-03: restored automatically when a regular leave is
    returned or rejected inside BDH or by the Capitol). Adds a ledger line;
    nothing is deleted. Safe to call when nothing was taken."""
    from django.db.models import Sum

    entries = LeaveCreditTransaction.objects.filter(leave_application=application)
    net = entries.aggregate(t=Sum("days"))["t"] or 0
    if net >= 0:
        return
    used = entries.filter(transaction_type=LeaveCreditTransaction.USED).order_by("-pk").first()
    LeaveCreditTransaction.objects.create(
        # Give the days back to the type they were taken from (VL for Forced Leave, Round 1 issue 4).
        employee=application.employee, leave_type=used.leave_type if used else application.leave_type,
        transaction_type=LeaveCreditTransaction.ADJUSTMENT, days=-net,
        transaction_date=used.transaction_date if used else date.today(),
        leave_application=application, notes=f"Restored: {reason}"[:255], created_by=actor_user,
    )


@login_required
@one_at_a_time(LeaveApplication)
def leave_action(request, pk):
    """
    Single POST endpoint for every routing step. `action` in POST decides
    what happens; which actions are allowed depends on the acting
    employee's role, the application's current status and its route
    (owner decisions 2026-11-03).
    """
    acting_employee = get_acting_employee(request.user)
    application = get_object_or_404(LeaveApplication, pk=pk)
    action = request.POST.get("action")
    notes = request.POST.get("notes", "").strip()
    back = request.POST.get("next") == "detail"

    def done():
        return redirect("leave:leave_detail", pk=application.pk) if back else redirect("leave:leave_queue")

    if acting_employee is None:
        raise PermissionDenied("No employee record is linked to your account.")
    # A return or rejection always carries a remark (owner requests 2026-11-03).
    if action in ("return", "reject", "capitol_return", "capitol_reject") and not notes:
        messages.error(request, RETURN_NEEDS_REMARK)
        return done()

    A = LeaveApplication
    regular = application.route == A.ROUTE_REGULAR
    status = application.status
    filers = [application.employee]  # never acts on their own (owner decision 2026-10-26)
    # Item 5: an OIC for the AO / COH who acted earlier on this request types a remark to act again.
    from accounts.models import RoleAssignment as RA

    step_role = {A.PROCESSED_BY_HR: RA.ADMINISTRATIVE_OFFICER, A.RECOMMENDED_BY_AO: RA.CHIEF_OF_HOSPITAL}.get(status)
    oic_error, notes = oic_repeat_guard(acting_employee, application, step_role, notes, action=action)
    if oic_error:
        messages.error(request, oic_error)
        return done()

    def apply_transition(new_status, action_name):
        application.status = new_status
        fields = ["status", "updated_at"]
        if action_name == "record":  # Item 3: keep the salary as of HR's recording
            application.salary_at_recording = application.employee.monthly_salary
            fields.append("salary_at_recording")
        application.save(update_fields=fields)
        LeaveApplicationAction.objects.create(
            application=application, action=action_name, resulting_status=new_status,
            notes=notes, acted_by=request.user,
        )
        if new_status in (A.RETURNED, A.REJECTED):
            _restore_credits(application, request.user, f"{action_name.replace('_', ' ')} - {notes}")
        cto_cover.follow_leave(application)  # CTO days approved with the leave, or released (Part 3)
        notify_status_change(application)

    def stop(action_name):
        """Return or reject at an internal step."""
        apply_transition(A.REJECTED if action_name == "reject" else A.RETURNED, action_name)

    allowed = False
    error = None

    if status == A.SUBMITTED and regular and coh_filed_regular(application) \
            and can_act_hr_step(acting_employee, filers, application):
        # The COH's own regular leave: HR records and verifies, then it goes to the Capitol.
        if action == "record":
            error = _finalize_success(application, request.user)
            if error is None:
                allowed = True
                apply_transition(A.FOR_CAPITOL_APPROVAL, "record")
        elif action == "return":
            allowed = True
            stop(action)
    elif status == A.SUBMITTED and can_endorse(acting_employee, filers):
        if action == "endorse":
            allowed = True
            # Two-level endorsement (2026-10-27): the unit head first, then the section head.
            if supervisor_step_result(acting_employee, filers) == UNIT_STEP:
                apply_transition(A.ENDORSED_BY_UNIT_HEAD, "endorse_unit")
            else:
                apply_transition(A.ENDORSED_BY_SUPERVISOR, "endorse")
        elif action in ("reject", "return"):
            allowed = True
            stop(action)
    elif status == A.ENDORSED_BY_UNIT_HEAD and can_endorse_second(acting_employee, filers):
        if action == "endorse":
            allowed = True
            apply_transition(A.ENDORSED_BY_SUPERVISOR, "endorse")
        elif action in ("reject", "return"):
            allowed = True
            stop(action)
    elif status == A.ENDORSED_BY_SUPERVISOR and can_act_hr_step(acting_employee, filers, application):
        if regular and action == "record":
            # Regular leave: HR records and verifies; the days are taken here.
            error = _finalize_success(application, request.user)
            if error is None:
                allowed = True
                apply_transition(A.PROCESSED_BY_HR, "record")
        elif not regular and action == "process":
            allowed = True
            apply_transition(A.PROCESSED_BY_HR, "process")
        elif action == "return" or (action == "reject" and not regular):  # HR never rejects regular leave
            allowed = True
            stop(action)
    elif status == A.PROCESSED_BY_HR and can_act_ao_step(acting_employee, filers):
        if action == ("review" if regular else "recommend"):
            allowed = True
            apply_transition(A.RECOMMENDED_BY_AO, action)
        elif action in ("reject", "return"):
            allowed = True
            stop(action)
    elif status == A.RECOMMENDED_BY_AO and can_act_coh_step(acting_employee, filers):
        if regular and action == "recommend_capitol":
            allowed = True
            apply_transition(A.FOR_CAPITOL_APPROVAL, "recommend_capitol")
        elif not regular and action == "approve":
            cto_problem = cto_cover.error_at_approval(application)
            if cto_problem:
                # Part 3: the CTO credit is no longer good - returned with the reason.
                allowed = True
                notes = (f"Returned automatically at approval: {cto_problem}. Correct the CTO days "
                         f"(or charge them to leave credits) and resubmit.")[:255]
                apply_transition(A.RETURNED, "return")
                messages.warning(request, f"Not approved: {cto_problem}. The application was returned to the employee.")
                return done()
            error = _finalize_success(application, request.user)
            if error is None:
                allowed = True
                apply_transition(A.APPROVED, "approve")
        elif action in ("reject", "return"):
            allowed = True
            stop(action)
    elif can_record_capitol_decision(acting_employee, application):
        # HR records what the Capitol decided (fix-r3 item 3, owner decision 6 = A, 2026-12-07: approval too).
        # Approval keeps the days taken at the HR step; a return or disapproval gives them back.
        if action == "capitol_approve":
            came_back = request.POST.get("capitol_date", "").strip()
            try:
                came_back = date.fromisoformat(came_back) if came_back else None
            except ValueError:
                came_back = None
            first_step = application.actions.filter(action="recommend_capitol").order_by("-pk").first() \
                or application.actions.filter(action="record").order_by("-pk").first()
            if came_back is None:
                error = "Give the date the approved form came back from the Capitol. Nothing was changed."
            elif came_back > timezone.localdate():
                error = "The date the form came back cannot be in the future. Nothing was changed."
            elif first_step and came_back < timezone.localtime(first_step.acted_at).date():
                error = "The date the form came back cannot be before it was sent to the Capitol. Nothing was changed."
            else:
                allowed = True
                notes = (f"Form came back {came_back:%b %d, %Y}." + (f" {notes}" if notes else ""))[:255]
                apply_transition(A.APPROVED, "capitol_approve")
        elif action == "capitol_return":
            allowed = True
            apply_transition(A.RETURNED, "capitol_return")
        elif action == "capitol_reject":
            allowed = True
            apply_transition(A.REJECTED, "capitol_reject")

    if error:
        messages.error(request, error)
    elif allowed:
        messages.success(request, "Action recorded.")
    else:
        raise PermissionDenied("You are not authorized to take this action on this application.")

    return done()


def _pdf_unavailable(request, exc):
    """PDF conversion needs LibreOffice on the server (see
    leave/pdf_convert.py). If it's missing or fails, tell the user plainly
    instead of showing a bare "Server Error (500)"; the detail goes to the
    service log for the System Administrator."""
    import logging

    logging.getLogger(__name__).error("Leave form PDF conversion failed: %s", exc)
    messages.error(
        request,
        "The printable form could not be generated right now. Please contact your System "
        "Administrator (the server's PDF converter may not be installed).",
    )
    return redirect("leave:my_applications")


@login_required
def print_csc_form6(request, pk):
    """
    Renders the official CSC Form No. 6 for this application as a PDF.
    COSP Leave doesn't use this form (it gets its own custom BDH form per
    CLAUDE.md §6.3), so it's refused here rather than silently printing the
    wrong form.
    """
    acting_employee = get_acting_employee(request.user)
    application = get_object_or_404(LeaveApplication, pk=pk)

    if not can_view_application(acting_employee, application):
        raise PermissionDenied("You are not authorized to view this application.")

    if application.is_cosp_route:
        raise PermissionDenied("COSP employees' leave prints on the COSP leave form (01F04-A), not CSC Form 6.")

    wait = print_wait_reason(acting_employee, application)
    if wait:
        messages.error(request, wait)
        return redirect("leave:leave_detail", pk=application.pk)
    from .permissions import CSC6_HR_ONLY_MESSAGE, may_print_csc6

    if not may_print_csc6(acting_employee, application):  # Part B: a pasted link is refused too
        return render(request, "leave/print_refused.html",
                      {"message": CSC6_HR_ONLY_MESSAGE, "application": application}, status=403)

    try:
        from .csc_form6 import may_see_salary

        pdf_bytes = render_csc_form6_pdf(application, show_salary=may_see_salary(acting_employee, application))
    except RuntimeError as exc:
        return _pdf_unavailable(request, exc)
    filename = f"CSC-Form-6_{application.employee.surname}_{application.pk}.pdf"
    response = HttpResponse(pdf_bytes, content_type="application/pdf")
    response["Content-Disposition"] = f'inline; filename="{filename}"'
    return response


@login_required
def print_cosp_leave_form(request, pk):
    """
    Renders the custom BDH COSP leave form (01F04-A) as a PDF: every leave
    of a COSP employee, incl. Wellness and Emergency Leave (owner
    2026-11-03). Regular employees' leave prints on CSC Form 6.
    """
    acting_employee = get_acting_employee(request.user)
    application = get_object_or_404(LeaveApplication, pk=pk)

    if not can_view_application(acting_employee, application):
        raise PermissionDenied("You are not authorized to view this application.")

    if not application.is_cosp_route:
        raise PermissionDenied("Regular employees' leave prints on CSC Form 6, not the COSP leave form.")

    wait = print_wait_reason(acting_employee, application)
    if wait:
        messages.error(request, wait)
        return redirect("leave:leave_detail", pk=application.pk)

    try:
        pdf_bytes = render_cosp_leave_form_pdf(application, printed_by=request.user)
    except RuntimeError as exc:
        return _pdf_unavailable(request, exc)
    filename = f"COSP-Leave-Form_{application.employee.surname}_{application.pk}.pdf"
    response = HttpResponse(pdf_bytes, content_type="application/pdf")
    response["Content-Disposition"] = f'inline; filename="{filename}"'
    return response
