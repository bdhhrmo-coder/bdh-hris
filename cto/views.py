from leave.permissions import RETURN_NEEDS_REMARK
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache

from accounts.one_at_a_time import one_at_a_time
from documents.requirements import requirement_status_for
from employees.models import Employee

from printouts.http import pdf_response

from . import routing
from .balances import (
    compute_available_cto_balance,
    filing_deadline_for,
    plan_allocation,
    usage_rule_error,
)
from .claims import (
    add_line,
    approve_claim,
    can_file_exception,
    claimable_ot_lines,
    correct_day_type,
    create_exception_claim,
    preview_with_caps,
    submission_errors,
    submit_claim,
)
from .forms import (
    ClaimStartForm,
    CTOUsageApplicationForm,
    ExceptionClaimForm,
    ManualClaimLineForm,
    OpeningLineForm,
    SeparationDateForm,
    SeparationForm,
    OTClaimLineForm,
)
from .models import (
    DAY_TYPE_CHOICES,
    CTOCarryOverReason,
    CTOClaim,
    CTOClaimAction,
    CTOClaimLine,
    CTOCreditAllocation,
    CTOUsageApplication,
    CTOUsageApplicationAction,
    RoutedRecord,
)
from .notifications import notify_status_change
from .opening import add_opening_line, can_enter_opening, entry_is_open, opening_entry_actors, void_opening_line
from . import caps, carryover
from .separation import can_set_separation, is_separating, set_separation
from .permissions import (
    UNIT_STEP,
    can_act_ao_step,
    can_act_coh_step,
    can_act_hr_step,
    can_endorse,
    can_endorse_second,
    can_view_cto_application,
    supervisor_step_result,
    get_acting_employee,
    is_administrative_officer,
    is_chief_of_hospital,
    is_cto_eligible,
    is_hr,
    is_supervisor_of,
    visible_cto_applications_for,
)


def _employee_or_403(request):
    employee = get_acting_employee(request.user)
    if employee is None:
        raise PermissionDenied("No employee record is linked to your account.")
    return employee


def _show_errors(request, exc):
    for message in exc.messages:
        messages.error(request, message)


def _can_view_record(employee, record, owners):
    return (
        employee.pk in owners
        # viewing=True: an approver who handed the area to an OIC keeps view-only access (2026-10-13)
        or is_hr(employee, True) or is_administrative_officer(employee, True) or is_chief_of_hospital(employee, True)
        or routing.can_act(employee, record)
        or any(is_supervisor_of(employee, o, viewing=True) for o in record_people(record))
    )


def record_people(record):
    return [record.employee]


# --- CTO claims ----------------------------------------------------------

@login_required
def claim_new(request):
    employee = _employee_or_403(request)
    if not is_cto_eligible(employee):
        raise PermissionDenied("CTO is not applicable to the Chief of Hospital.")
    form = ClaimStartForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        claim = CTOClaim.objects.create(employee=employee, duty_type=form.cleaned_data["duty_type"], filed_by=request.user)
        return redirect(claim.get_absolute_url())
    return _claim_new_page(request, form, "New CTO claim", exception=False)


@login_required
def exception_claim_new(request):
    employee = _employee_or_403(request)
    if not can_file_exception(employee):
        raise PermissionDenied("Only an HR Administrator (or the AO) may file an exception CTO claim.")
    form = ExceptionClaimForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            claim = create_exception_claim(
                employee, form.cleaned_data["employee"], form.cleaned_data["duty_type"],
                form.cleaned_data["exception_reason"], request.user,
                corrects_reason=form.cleaned_data.get("corrects_reason"),
                error_kind=form.cleaned_data.get("error_kind", ""),
                error_reference=form.cleaned_data.get("error_reference", ""),
            )
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            return redirect(claim.get_absolute_url())
    return _claim_new_page(request, form, "Exception CTO claim (no OT request)", exception=True)


def _claim_new_page(request, form, title, *, exception):
    """The claim start page: old layout, or the form framework (one column) when "cto_claim" is on."""
    from formkit.spec import enabled
    if not enabled("cto_claim"):
        return render(request, "cto/claim_new.html", {"form": form, "title": title})
    from dataclasses import replace

    from django.urls import reverse
    from django.utils.html import format_html

    from formkit.spec import formkit_context

    from .formspec import CLAIM_ROUTE, CLAIM_SPEC, EXCEPTION_ROUTE, EXCEPTION_SPEC
    spec, route = (EXCEPTION_SPEC, EXCEPTION_ROUTE) if exception else (CLAIM_SPEC, CLAIM_ROUTE)
    back = reverse("menu_group", args=["admin"]) if exception else reverse("cto:my_cto")
    spec = replace(spec, breadcrumb=(("HR Admin" if exception else "My CTO", back), (title, None)))
    context = {"form": form, "title": title}
    context.update(formkit_context(spec, form, status_html=format_html('<span class="badge fk-badge-new">New, not yet created</span>'),
                                   route=route, cancel_url=back))
    return render(request, "cto/claim_new_fk.html", context)


def _can_edit_claim(employee, claim):
    if claim.status not in RoutedRecord.EDITABLE_STATUSES:
        return False
    if claim.is_exception():
        return claim.filed_by_id == employee.user_id
    return claim.employee_id == employee.pk


@never_cache  # shows "Missing / Submitted" documents: never a saved copy on Back / Forward (fix-r4 item 2)
@login_required
def claim_detail(request, pk):
    employee = _employee_or_403(request)
    claim = get_object_or_404(CTOClaim.objects.select_related("employee"), pk=pk)
    if not _can_view_record(employee, claim, {claim.employee_id}) and claim.filed_by_id != request.user.pk:
        raise PermissionDenied("You are not authorized to view this CTO claim.")
    today = timezone.localdate()
    editable = _can_edit_claim(employee, claim)
    can_act = routing.can_act(employee, claim)
    line_form = None
    if editable:
        if claim.uses_ot_lines():
            line_form = OTClaimLineForm(ot_lines=claimable_ot_lines(claim.employee))
        else:
            line_form = ManualClaimLineForm()
    # Until it is approved, the page shows what would be credited today, caps applied (cto/caps.py).
    if claim.status in (RoutedRecord.DRAFT, RoutedRecord.PENDING, RoutedRecord.RETURNED):
        lines = preview_with_caps(claim, today)
    else:
        lines = list(claim.lines.select_related("ot_line"))
    for line in lines:
        line.filing_deadline = filing_deadline_for(line.work_date)
    return render(request, "cto/claim_detail.html", {
        "claim": claim,
        "lines": lines,
        "line_form": line_form,
        "caps": caps.summary(claim, lines, claim.approved_on or today) if lines else None,
        "other_pending": (CTOClaim.objects.filter(employee=claim.employee, status=RoutedRecord.PENDING)
                          .exclude(pk=claim.pk) if claim.status == RoutedRecord.PENDING else []),
        "editable": editable,
        "submission_errors": submission_errors(claim, today) if editable else [],
        "requirement_status": requirement_status_for(claim),
        "can_act": can_act,
        "can_correct_day_type": can_act and claim.current_step == routing.STEP_HR,
        "day_type_choices": DAY_TYPE_CHOICES,
        "step_label": routing.STEP_LABELS.get(claim.current_step, ""),
        "actions": claim.actions.select_related("acted_by"),
    })


@login_required
@one_at_a_time(CTOClaim)
def claim_action(request, pk):
    if request.method != "POST":
        return redirect("cto:claim_detail", pk=pk)
    employee = _employee_or_403(request)
    claim = get_object_or_404(CTOClaim, pk=pk)
    action = request.POST.get("action")
    notes = request.POST.get("notes", "")
    today = timezone.localdate()
    try:
        with transaction.atomic():
            if action in ("add_line", "remove_line", "submit", "cancel"):
                if not _can_edit_claim(employee, claim):
                    raise PermissionDenied("You cannot change this claim.")
                if action == "add_line":
                    if claim.uses_ot_lines():
                        form = OTClaimLineForm(request.POST, ot_lines=claimable_ot_lines(claim.employee))
                    else:
                        form = ManualClaimLineForm(request.POST)
                    if not form.is_valid():
                        raise ValidationError([f"{k}: {', '.join(v)}" for k, v in form.errors.items()])
                    add_line(claim, form.cleaned_data["hours_worked"], today, **{
                        k: form.cleaned_data[k] for k in ("ot_line", "work_date", "day_type") if k in form.cleaned_data
                    })
                elif action == "remove_line":
                    claim.lines.filter(pk=request.POST.get("line")).delete()
                elif action == "submit":
                    submit_claim(claim, request.user, today)
                else:
                    claim.status = RoutedRecord.CANCELLED
                    claim.save(update_fields=["status", "updated_at"])
                    claim.actions.create(action="cancel", acted_by=request.user)
            elif action in ("approve", "return"):
                from accounts.models import RoleAssignment as RA
                from leave.permissions import oic_repeat_guard

                oic_error, notes = oic_repeat_guard(employee, claim, {
                    routing.STEP_AO: RA.ADMINISTRATIVE_OFFICER, routing.STEP_COH: RA.CHIEF_OF_HOSPITAL}.get(
                    claim.current_step), notes, action=action)
                if oic_error:  # Item 5
                    raise ValidationError(oic_error)
                if action == "approve":
                    approve_claim(claim, employee, request.user, notes)
                else:
                    routing.return_record(claim, employee, request.user, notes)
            elif action == "correct_day_type":
                line = get_object_or_404(CTOClaimLine, pk=request.POST.get("line"), claim=claim)
                correct_day_type(line, request.POST.get("day_type"), notes, employee, request.user)
            else:
                raise PermissionDenied("Unknown action.")
    except ValidationError as exc:
        _show_errors(request, exc)
    else:
        messages.success(request, "Done.")
    return redirect("cto:claim_detail", pk=pk)


def _fk_embedded(which, form):
    """Kaagapay form framework (key "cto_hr"): the short HR form in the shared look; same fields and POST."""
    from formkit.spec import embedded

    from .formspec_hr import OPENING_SPEC, SEPARATION_DATE_SPEC, SEPARATION_SPEC
    spec = {"opening": OPENING_SPEC, "separation": SEPARATION_SPEC, "separation_date": SEPARATION_DATE_SPEC}[which]
    ctx = embedded("cto_hr", spec, form)
    return {"fk_form": ctx} if ctx else {}


# --- Opening balances (CLAUDE.md §7.1 Option A) -------------------------

@login_required
def opening_balances(request):
    actor = _employee_or_403(request)
    if not can_enter_opening(actor):
        raise PermissionDenied("Only an HR Administrator (or the AO when there is no other) enters opening balances.")
    today = timezone.localdate()
    target = None
    pk = request.POST.get("employee") or request.GET.get("employee")
    if pk:
        target = get_object_or_404(Employee, pk=pk)
    form = OpeningLineForm(request.POST or None)
    if request.method == "POST" and target is not None:
        try:
            if request.POST.get("action") == "void":
                line = get_object_or_404(CTOClaimLine, pk=request.POST.get("line"), claim__employee=target,
                                         claim__is_opening=True)
                void_opening_line(actor, line, request.POST.get("void_reason", ""), request.user, today)
                messages.success(request, "Line voided.")
            elif form.is_valid():
                add_opening_line(actor, target, form.cleaned_data["days"], form.cleaned_data["date_earned"],
                                 form.cleaned_data["reason"], request.user, today)
                messages.success(request, "Opening line added.")
            else:
                raise ValidationError([f"{k}: {', '.join(v)}" for k, v in form.errors.items()])
        except ValidationError as exc:
            _show_errors(request, exc)
        else:
            return redirect(f"{request.path}?employee={target.pk}")
    lines = (CTOClaimLine.objects.filter(claim__employee=target, claim__is_opening=True).order_by("work_date", "id")
             if target else [])
    return render(request, "cto/opening_balances.html", {
        "employees": Employee.objects.filter(is_active=True),
        "target": target,
        "lines": lines,
        # Part A, "Recorded by" (2026-11-27): who added or voided each line.
        "opening_history": (CTOClaimAction.objects.filter(claim__employee=target, claim__is_opening=True)
                            .select_related("acted_by__employee").order_by("acted_at", "pk") if target else []),
        "form": form,
        "entry_open": entry_is_open(today),
        "lock_date": settings.CTO_OPENING_BALANCE_DATE,
        "may_enter_for_target": target is not None and actor in opening_entry_actors(target),
        **_fk_embedded("opening", form),
    })


# --- Year-end carry-over and separation (Stage 2) -------------------------

@login_required
def carry_over(request):
    actor = _employee_or_403(request)
    today = timezone.localdate()
    year = today.year
    is_coh = is_chief_of_hospital(actor)
    if request.method == "POST":
        try:
            if request.POST.get("action") == "submit":
                employee = get_object_or_404(Employee, pk=request.POST.get("employee"))
                carryover.submit_reason(actor, employee, year, request.POST.get("reason", ""), today)
                messages.success(request, f"Reason submitted for {employee}.")
            elif request.POST.get("action") in ("approve", "reject"):
                record = get_object_or_404(CTOCarryOverReason, pk=request.POST.get("reason_id"))
                carryover.decide_reason(actor, record, request.POST["action"] == "approve",
                                        request.POST.get("note", ""), today)
                messages.success(request, "Decision recorded.")
            else:
                raise PermissionDenied("Unknown action.")
        except ValidationError as exc:
            _show_errors(request, exc)
        return redirect("cto:carry_over")

    reasons = {r.employee_id: r for r in CTOCarryOverReason.objects.filter(year=year).select_related("submitted_by")}
    rows = []
    for employee in carryover.at_risk_employees(year):
        lines = carryover.at_risk_lines(employee, year)
        rows.append({
            "employee": employee,
            "days": sum((l.remaining for l in lines), 0),
            "reason": reasons.get(employee.pk),
            "can_submit": actor in carryover.reason_submitters(employee) and employee.pk not in reasons,
        })
    sees_all = is_hr(actor, True) or is_administrative_officer(actor, True) or is_chief_of_hospital(actor, True)
    if not sees_all:
        rows = [r for r in rows if r["can_submit"] or (r["reason"] and r["reason"].submitted_by_id == actor.pk)]
    return render(request, "cto/carry_over.html", {
        "year": year,
        "rows": rows,
        "pending": CTOCarryOverReason.objects.filter(status=CTOCarryOverReason.PENDING).exclude(
            employee=actor).select_related("employee", "submitted_by") if is_coh else [],  # never one's own (Item 5)
        "reason_deadline": carryover.reason_deadline(year),
        "submission_open": today <= carryover.reason_deadline(year),
    })


@login_required
def separation(request):
    actor = _employee_or_403(request)
    if not can_set_separation(actor):
        raise PermissionDenied("Only HR can set a separation status.")
    # Second form on the page: the actual date of separation, HR only (owner 2026-12-23, employees/separation.py).
    from employees.separation import can_record_separation_date, set_separation_date
    may_date = can_record_separation_date(actor)
    is_date = request.method == "POST" and request.POST.get("what") == "date"
    if is_date and not may_date:
        raise PermissionDenied("Only HR can record a separation date.")
    form = SeparationForm(None if is_date else request.POST or None)
    date_form = SeparationDateForm(request.POST if is_date else None, prefix="date") if may_date else None
    if is_date and date_form.is_valid():
        d = date_form.cleaned_data
        try:
            changed = set_separation_date(actor, d["employee"], d["separation_date"], d["reason"], request.user)
        except ValidationError as exc:
            date_form.add_error(None, exc)
        else:
            if changed:
                messages.success(request, f"Separation date saved for {d['employee'].full_name}.")
            else:
                messages.info(request, "No change: that date is already on record.")
            return redirect("cto:separation")
    if request.method == "POST" and not is_date and form.is_valid():
        try:
            set_separation(actor, form.cleaned_data["employee"], form.cleaned_data["separation_status"],
                           form.cleaned_data["last_day_of_service"], form.cleaned_data["reason"], request.user)
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, "Separation status saved.")
            return redirect("cto:separation")
    return render(request, "cto/separation.html", {
        "form": form,
        "separating": _with_recorder(Employee.objects.exclude(separation_status="").order_by("last_day_of_service")),
        **_fk_embedded("separation", form),
        "date_form": date_form,
        "fk_date_form": _fk_embedded("separation_date", date_form).get("fk_form") if date_form else None,
        "separated": (Employee.objects.filter(separation_date__isnull=False).select_related("user")
                      .order_by("-separation_date")[:50]
                      if may_date else []),
    })


def _with_recorder(employees):
    """Part A, "Recorded by" (2026-11-27): the HR person who last set each
    separation status, from the employee's edit history (nothing guessed)."""
    from employees.models import EmployeeEditHistory

    rows = list(employees)
    for e in rows:
        h = (EmployeeEditHistory.objects.filter(employee=e, field_name="separation_status")
             .select_related("changed_by").order_by("-edited_at").first())
        e.separation_recorded_by = h.changed_by if h else None
    return rows


# --- CTO usage -----------------------------------------------------------

@login_required
def my_cto(request):
    from leave.balance_panels import cto_panel

    employee = _employee_or_403(request)
    today = timezone.localdate()
    hours = caps.unused_hours(employee)
    return render(request, "cto/my_cto.html", {
        "caps_on": caps.in_force(today),
        "cap_hours": caps.hours_text(hours),
        "cap_level": caps.level(hours),
        "month_hours": caps.hours_text(caps.month_hours(employee, today.year, today.month)),
        "monthly_cap": settings.CTO_MONTHLY_CAP_HOURS,
        "balance_cap": settings.CTO_BALANCE_CAP_HOURS,
        "balance": compute_available_cto_balance(employee),
        "cto_panel": cto_panel(employee),
        "applications": employee.cto_usage_applications.all(),
        "claims": employee.cto_claims.filter(is_opening=False),
        "credit_lines": CTOClaimLine.objects.filter(claim__employee=employee, state=CTOClaimLine.CREDITED),
        "claimable_ot_lines": claimable_ot_lines(employee),
        "today": timezone.localdate(),
        "cto_eligible": is_cto_eligible(employee),
    })


@login_required
def cto_apply(request):
    employee = _employee_or_403(request)
    if not is_cto_eligible(employee):
        raise PermissionDenied("CTO is not applicable to the Chief of Hospital.")
    today = timezone.localdate()

    if request.method == "POST":
        form = CTOUsageApplicationForm(request.POST, employee=employee)
        if form.is_valid():
            start = form.cleaned_data["start_date"]
            end = form.cleaned_data["end_date"]
            days = form.cleaned_data["number_of_days"]
            application = None
            with transaction.atomic():
                # Lock the employee row so two applications filed at once can't
                # both pass the balance/cap checks and hold the same credit.
                Employee.objects.select_for_update().get(pk=employee.pk)
                employee.refresh_from_db()  # separation status as of now
                plan = plan_allocation(employee, days, today, end)
                rule_error = usage_rule_error(employee, start, end, days)
                if rule_error:
                    form.add_error(*rule_error)
                elif plan is None:
                    form.add_error(None, "Not enough CTO credit can be used on these dates. Credit counts from its "
                                         "effective date and must be used by its use deadline (normally Dec 15).")
                else:
                    application = form.save(commit=False)
                    application.employee = employee
                    application.full_clean()
                    application.save()
                    CTOCreditAllocation.objects.bulk_create(
                        CTOCreditAllocation(line=line, usage_application=application, days=d) for line, d in plan
                    )
                    CTOUsageApplicationAction.objects.create(
                        application=application, action="submit",
                        resulting_status=application.status, acted_by=request.user,
                    )
            if application is not None:
                notify_status_change(application)
                messages.success(request, "CTO application submitted.")
                return redirect("cto:my_cto")
    else:
        form = CTOUsageApplicationForm(employee=employee)

    from .balances import upcoming_text

    context = {"form": form, "balance": compute_available_cto_balance(employee), "upcoming": upcoming_text(employee)}
    from formkit.spec import enabled
    if not enabled("cto"):
        return render(request, "cto/cto_apply.html", context)
    # Kaagapay form framework (one column): same form and POST, new layout only.
    from django.urls import reverse
    from django.utils.html import format_html

    from formkit.spec import formkit_context

    from .formspec import CTO_APPLY_SPEC, CTO_ROUTE
    from dataclasses import replace
    spec = replace(CTO_APPLY_SPEC, breadcrumb=(("My CTO", reverse("cto:my_cto")), ("Apply for CTO", None)))
    context.update(formkit_context(spec, form, status_html=format_html('<span class="badge fk-badge-new">New, not yet filed</span>'),
                                   route=CTO_ROUTE, cancel_url=reverse("cto:my_cto")))
    return render(request, "cto/cto_apply_fk.html", context)


@login_required
def cto_queue(request):
    from datechange.rules import waiting_for as date_changes_waiting

    employee = get_acting_employee(request.user)
    pending_claims = [
        c for c in CTOClaim.objects.filter(status=RoutedRecord.PENDING).select_related("employee")
        if routing.can_act(employee, c)
    ]
    return render(request, "cto/cto_queue.html", {
        # oldest first: first filed, first acted on (owner, 2026-10-06)
        "applications": visible_cto_applications_for(employee).select_related("employee").order_by("submitted_at", "pk"),
        "pending_claims": pending_claims,
        "can_file_exception": can_file_exception(employee),
        "can_enter_opening": can_enter_opening(employee),
        "can_set_separation": can_set_separation(employee),
        "date_changes": date_changes_waiting(employee, "CTO"),
    })


@login_required
@one_at_a_time(CTOUsageApplication)
def cto_action(request, pk):
    """Single POST endpoint for every CTO usage routing step. Approval needs
    no balance check: the days were held against credit lines at filing.
    Returning, rejecting or cancelling releases the hold."""
    acting_employee = _employee_or_403(request)
    application = get_object_or_404(CTOUsageApplication, pk=pk)
    if application.cosp_leave_id:  # Part 3: follows its COSP leave, never routed on its own
        raise PermissionDenied("These CTO days are part of a COSP leave; act on the leave application.")
    action = request.POST.get("action")
    notes = request.POST.get("notes", "").strip()

    # A return or rejection always carries a remark (owner requests 2026-11-03).
    if action in ("return", "reject") and not notes:
        messages.error(request, RETURN_NEEDS_REMARK)
        return redirect("cto:cto_queue")

    status = application.status
    filers = [application.employee]  # never acts on their own (owner decision 2026-10-26)
    from accounts.models import RoleAssignment as RA
    from leave.permissions import oic_repeat_guard

    oic_error, notes = oic_repeat_guard(acting_employee, application, {
        CTOUsageApplication.PROCESSED_BY_HR: RA.ADMINISTRATIVE_OFFICER,
        CTOUsageApplication.RECOMMENDED_BY_AO: RA.CHIEF_OF_HOSPITAL}.get(status), notes, action=action)
    if oic_error:  # Item 5
        messages.error(request, oic_error)
        return redirect("cto:cto_queue")
    # (may act, step action, status it leads to) - next level up and two-level
    # endorsement from leave.permissions (owner decisions 2026-10-26/27).
    if status == CTOUsageApplication.SUBMITTED:
        unit = supervisor_step_result(acting_employee, filers) == UNIT_STEP
        expected = (can_endorse(acting_employee, filers), "endorse",
                    CTOUsageApplication.ENDORSED_BY_UNIT_HEAD if unit else CTOUsageApplication.ENDORSED_BY_SUPERVISOR)
    else:
        expected = {
            CTOUsageApplication.ENDORSED_BY_UNIT_HEAD: (
                can_endorse_second(acting_employee, filers), "endorse", CTOUsageApplication.ENDORSED_BY_SUPERVISOR),
            CTOUsageApplication.ENDORSED_BY_SUPERVISOR: (
                can_act_hr_step(acting_employee, filers, application), "process",
                CTOUsageApplication.PROCESSED_BY_HR),
            CTOUsageApplication.PROCESSED_BY_HR: (
                can_act_ao_step(acting_employee, filers), "recommend", CTOUsageApplication.RECOMMENDED_BY_AO),
            CTOUsageApplication.RECOMMENDED_BY_AO: (
                can_act_coh_step(acting_employee, filers), "approve", CTOUsageApplication.APPROVED),
        }.get(status)

    if expected is None or not expected[0]:
        raise PermissionDenied("You are not authorized to take this action on this application.")
    if action == expected[1]:
        new_status = expected[2]
        if new_status == CTOUsageApplication.ENDORSED_BY_UNIT_HEAD:
            action = "endorse_unit"
    elif action == "reject":
        new_status = CTOUsageApplication.REJECTED
    elif action == "return":
        new_status = CTOUsageApplication.RETURNED
    else:
        raise PermissionDenied("You are not authorized to take this action on this application.")

    with transaction.atomic():
        if new_status in (CTOUsageApplication.REJECTED, CTOUsageApplication.RETURNED):
            application.allocations.all().delete()
        application.status = new_status
        application.save(update_fields=["status", "updated_at"])
        CTOUsageApplicationAction.objects.create(
            application=application, action=action, resulting_status=new_status, notes=notes, acted_by=request.user,
        )
    notify_status_change(application)
    messages.success(request, "Action recorded.")
    return redirect("cto:cto_queue")


@login_required
def cto_detail(request, pk):
    """One CTO application: details, history, print, cancel (pending) or
    request a date change (approved) - Part 2, owner 2026-11-19."""
    from datechange.rules import change_requests_for, date_change_block

    acting_employee = get_acting_employee(request.user)
    application = get_object_or_404(CTOUsageApplication.objects.select_related("employee"), pk=pk)
    if not can_view_cto_application(acting_employee, application):
        raise PermissionDenied("You are not authorized to view this CTO application.")
    if application.cosp_leave_id:  # Part 3: these CTO days belong to a COSP leave
        return redirect("leave:leave_detail", pk=application.cosp_leave_id)
    own = acting_employee is not None and acting_employee.pk == application.employee_id
    return render(request, "cto/cto_detail.html", {
        "a": application,
        "history": application.actions.select_related("acted_by__employee"),
        "allocations": application.allocations.select_related("line"),
        "own": own,
        "can_cancel": own and application.is_cancellable_by_filer(),
        "change_block": date_change_block(acting_employee, application, timezone.localdate()) if own else "-",
        "changes": change_requests_for(application),
    })


@login_required
@one_at_a_time(CTOUsageApplication)
def cto_cancel(request, pk):
    """The filer cancels their own pending CTO application; the credit held
    for it is released (Part 2, owner 2026-11-19)."""
    employee = _employee_or_403(request)
    application = get_object_or_404(CTOUsageApplication, pk=pk)
    if request.method != "POST":
        return redirect("cto:cto_detail", pk=pk)
    if application.employee_id != employee.pk:
        raise PermissionDenied("Only the employee who filed this application can cancel it.")
    if not application.is_cancellable_by_filer():
        messages.error(request, "Only a pending CTO application can be cancelled. To move approved CTO, "
                                "use Request date change.")
        return redirect("cto:cto_detail", pk=pk)
    with transaction.atomic():
        application.allocations.all().delete()  # release the held credit
        application.status = CTOUsageApplication.CANCELLED
        application.save(update_fields=["status", "updated_at"])
        CTOUsageApplicationAction.objects.create(
            application=application, action="cancel", resulting_status=application.status,
            notes=request.POST.get("notes", "").strip()[:255], acted_by=request.user)
    messages.success(request, "CTO application cancelled. The CTO days are back in your balance.")
    return redirect("cto:cto_detail", pk=pk)


@login_required
def print_cto_form(request, pk):
    """Form No. BDH-ADM-HR-01F04-B (see cto/cto_form.py)."""
    from .cto_form import render_pdf

    acting_employee = get_acting_employee(request.user)
    application = get_object_or_404(CTOUsageApplication, pk=pk)
    if not can_view_cto_application(acting_employee, application):
        raise PermissionDenied("You are not authorized to view this CTO application.")
    if application.cosp_leave_id:  # printed as part of the COSP leave form
        return redirect("leave:leave_detail", pk=application.cosp_leave_id)
    return pdf_response(
        request, lambda: render_pdf(application, printed_by=request.user),
        f"CTO-Application_{application.employee.surname}_{application.pk}.pdf", "cto:my_cto",
    )
