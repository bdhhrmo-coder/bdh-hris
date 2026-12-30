from django.contrib import messages
from leave.permissions import RETURN_NEEDS_REMARK
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render

from .forms import OfficialRequestForm
from .models import OfficialRequest, OfficialRequestAction
from .notifications import notify_status_change
from .permissions import actor_may_advance, get_acting_employee, visible_requests_for
from accounts.one_at_a_time import one_at_a_time
from accounts.models import RoleAssignment

from .routing import action_name_for, next_status_for


@login_required
def request_apply(request):
    acting_employee = get_acting_employee(request.user)
    if acting_employee is None:
        raise PermissionDenied("No employee record is linked to your account.")

    if request.method == "POST":
        form = OfficialRequestForm(request.POST, acting_employee=acting_employee)
        if form.is_valid():
            official_request = form.save(commit=False)
            official_request.employee = acting_employee
            official_request.recorded_only = acting_employee.has_role(RoleAssignment.CHIEF_OF_HOSPITAL)
            official_request.full_clean()
            official_request.save()
            OfficialRequestAction.objects.create(
                request=official_request, action="submit", resulting_status=official_request.status,
                acted_by=request.user,
            )
            notify_status_change(official_request)
            if official_request.recorded_only:
                messages.success(request, f"{official_request.get_request_type_display()} request submitted. "
                                          "HR will record it; the approval itself is outside BDH (PHO/Capitol).")
            else:
                messages.success(request, f"{official_request.get_request_type_display()} request submitted.")
            return redirect("official_requests:my_requests")
    else:
        form = OfficialRequestForm(acting_employee=acting_employee)

    from formkit.spec import enabled
    if not enabled("official_request"):
        return render(request, "official_requests/request_apply.html", {"form": form})
    # Kaagapay form framework (one column): same form and POST, new layout only.
    from dataclasses import replace

    from django.urls import reverse
    from django.utils.html import format_html

    from formkit.spec import formkit_context

    from .formspec import REQUEST_SPEC, ROUTE_RECORDED, ROUTES
    spec = replace(REQUEST_SPEC, breadcrumb=(("My Requests", reverse("official_requests:my_requests")),
                                             ("File a request", None)))
    context = {"form": form, "routes": ROUTES, "route_recorded": ROUTE_RECORDED,
               "recorded_only": acting_employee.has_role(RoleAssignment.CHIEF_OF_HOSPITAL)}
    context.update(formkit_context(spec, form, status_html=format_html('<span class="badge fk-badge-new">New, not yet filed</span>'),
                                   cancel_url=reverse("official_requests:my_requests")))
    return render(request, "official_requests/request_apply_fk.html", context)


@login_required
def my_requests(request):
    acting_employee = get_acting_employee(request.user)
    if acting_employee is None:
        raise PermissionDenied("No employee record is linked to your account.")
    requests = acting_employee.official_requests.exclude(status=OfficialRequest.CANCELLED, batch__isnull=False)
    from .travel_order import _is_hr

    return render(request, "official_requests/my_requests.html", {
        "requests": requests, "hr_prints_to": acting_employee is not None and _is_hr(acting_employee)})


@login_required
def request_queue(request):
    acting_employee = get_acting_employee(request.user)
    requests = list(visible_requests_for(acting_employee).select_related("employee").order_by("submitted_at", "pk"))  # oldest first: first filed, first acted on (owner, 2026-10-06)
    from .routing import action_label

    for r in requests:
        r.next_action = action_name_for(next_status_for(r), r.request_type)
        r.next_label = action_label(r.next_action)
        r.at_capitol = r.status == OfficialRequest.FORWARDED_TO_CAPITOL
    from . import batch as batch_rules

    batches = batch_rules.batches_awaiting(acting_employee, request.user)
    from .travel_order import _is_hr

    return render(request, "official_requests/request_queue.html", {
        "hr_prints_to": acting_employee is not None and _is_hr(acting_employee),
        "requests": requests, "batches": batches, "can_file_batch": bool(batch_rules.filer_roles(acting_employee)),
    })


@login_required
@one_at_a_time(OfficialRequest)
def request_action(request, pk):
    """Single POST endpoint for every routing step, generalized across all
    four request types via routing.next_status() rather than a hand-written
    branch tree per type (see routing.py)."""
    acting_employee = get_acting_employee(request.user)
    official_request = get_object_or_404(OfficialRequest, pk=pk)
    action = request.POST.get("action")
    notes = request.POST.get("notes", "").strip()

    if acting_employee is None:
        raise PermissionDenied("No employee record is linked to your account.")
    # A return or rejection always carries a remark (owner requests 2026-11-03).
    if action in ("return", "reject") and not notes:
        messages.error(request, RETURN_NEEDS_REMARK)
        return redirect("official_requests:request_queue")

    target_status = next_status_for(official_request)
    expected_action = action_name_for(target_status, official_request.request_type) if target_status else None
    # Official Business (Travel Order) at the Capitol: HR records the Governor's
    # decision. "reject" here means "disapproved by the Governor"; there is no
    # return at this step (owner decision 2026-11-03).
    at_capitol = official_request.status == OfficialRequest.FORWARDED_TO_CAPITOL
    if at_capitol and action == "return":
        messages.error(request, "A Travel Order already at the Capitol can't be returned. Record the Governor's "
                                "approval or disapproval.")
        return redirect("official_requests:request_queue")

    from accounts.models import RoleAssignment as RA
    from leave.permissions import oic_repeat_guard

    from .routing import approver_role

    step_role = {"AO": RA.ADMINISTRATIVE_OFFICER, "COH": RA.CHIEF_OF_HOSPITAL}.get(
        approver_role(official_request.request_type, target_status) if target_status else None)
    oic_error, notes = oic_repeat_guard(acting_employee, official_request, step_role, notes, action=action)
    if oic_error:  # Item 5
        messages.error(request, oic_error)
        return redirect("official_requests:request_queue")

    allowed = False
    if expected_action is not None and actor_may_advance(acting_employee, official_request):
        if action == expected_action:
            allowed = True
            official_request.status = target_status
            official_request.save(update_fields=["status", "updated_at"])
            OfficialRequestAction.objects.create(
                request=official_request, action=action, resulting_status=target_status,
                notes=notes, acted_by=request.user,
            )
            notify_status_change(official_request)
        elif action in ("reject", "return"):
            new_status = OfficialRequest.REJECTED if action == "reject" else OfficialRequest.RETURNED
            allowed = True
            official_request.status = new_status
            official_request.save(update_fields=["status", "updated_at"])
            OfficialRequestAction.objects.create(
                request=official_request, action="record_disapproval" if at_capitol else action,
                resulting_status=new_status, notes=notes, acted_by=request.user,
            )
            notify_status_change(official_request)

    if allowed:
        messages.success(request, "Action recorded.")
    else:
        raise PermissionDenied("You are not authorized to take this action on this request.")

    return redirect("official_requests:request_queue")


def _travel_order_response(request, data, filename, back):
    from .travel_order import render_pdf

    from django.http import HttpResponse

    try:
        pdf = render_pdf(data)
    except RuntimeError as exc:
        import logging

        logging.getLogger(__name__).error("Travel Order PDF conversion failed: %s", exc)
        messages.error(request, "The Travel Order could not be generated right now. Please contact your System "
                                "Administrator (the server's PDF converter may not be working).")
        return redirect(back)
    response = HttpResponse(pdf, content_type="application/pdf")
    response["Content-Disposition"] = f'inline; filename="{filename}"'
    return response


@login_required
def print_travel_order(request, pk):
    """Official Business (Travel Order): the filled-in Travel Order for wet
    signatures (owner decision 2026-11-03)."""
    from .permissions import can_view_request
    from .travel_order import PRINT_REFUSED, data_for_request, may_print, printable

    acting_employee = get_acting_employee(request.user)
    official_request = get_object_or_404(OfficialRequest, pk=pk)
    if not can_view_request(acting_employee, official_request):
        raise PermissionDenied("You are not authorized to view this request.")
    if official_request.request_type != OfficialRequest.OFFICIAL_BUSINESS:
        raise PermissionDenied("Only Official Business (Travel Order) requests print a Travel Order.")
    if official_request.batch_id:
        return redirect("official_requests:print_batch_travel_order", pk=official_request.batch_id)
    if not may_print(acting_employee, req=official_request):  # owner decision 2026-12-09
        raise PermissionDenied(PRINT_REFUSED)
    if not printable(official_request.status, official_request.recorded_only):
        messages.error(request, "The Travel Order prints once the Chief of Hospital has recommended approval.")
        return redirect("official_requests:my_requests")
    return _travel_order_response(request, data_for_request(official_request),
                                  f"Travel-Order_{official_request.employee.surname}_{official_request.pk}.pdf",
                                  "official_requests:my_requests")


def _f59_response(request, data, filename, back):
    from django.http import HttpResponse

    from .f59 import render_pdf

    try:
        pdf = render_pdf(data)
    except RuntimeError as exc:
        import logging

        logging.getLogger(__name__).error("F59 PDF conversion failed: %s", exc)
        messages.error(request, "The F59 could not be generated right now. Please contact your System "
                                "Administrator (the server's PDF converter may not be working).")
        return redirect(back)
    response = HttpResponse(pdf, content_type="application/pdf")
    response["Content-Disposition"] = f'inline; filename="{filename}"'
    return response


@login_required
def print_f59(request, pk):
    """Local Official Errand: Travel Authorization and Transportation Request
    (BDH-ADM-AO-01F59) filled in from the approved request (2026-11-03)."""
    from .f59 import data_for_request, printable
    from .permissions import can_view_request

    acting_employee = get_acting_employee(request.user)
    official_request = get_object_or_404(OfficialRequest, pk=pk)
    if not can_view_request(acting_employee, official_request):
        raise PermissionDenied("You are not authorized to view this request.")
    if official_request.request_type != OfficialRequest.TRAVEL:
        raise PermissionDenied("Only a Local Official Errand prints on F59.")
    if official_request.batch_id:
        return redirect("official_requests:print_batch_f59", pk=official_request.batch_id)
    if not printable(official_request.status):
        messages.error(request, "The F59 prints once the AO has approved the errand.")
        return redirect("official_requests:my_requests")
    return _f59_response(request, data_for_request(official_request),
                         f"F59_{official_request.employee.surname}_{official_request.pk}.pdf",
                         "official_requests:my_requests")


@login_required
def request_detail(request, pk):
    """Part A, decision 2 (2026-11-27): a view-only page for a single Official
    Business / Local Official Errand / OT request and who processed each step.
    Same access as its printout (can_view_request). A line of a group request
    opens the group request instead."""
    from .permissions import can_view_request

    acting_employee = get_acting_employee(request.user)
    official_request = get_object_or_404(OfficialRequest.objects.select_related("employee"), pk=pk)
    if not can_view_request(acting_employee, official_request):
        raise PermissionDenied("You are not authorized to view this request.")
    if official_request.batch_id:
        return redirect("official_requests:batch_detail", pk=official_request.batch_id)
    return render(request, "official_requests/request_detail.html", {
        "r": official_request,
        "history": official_request.actions.select_related("acted_by__employee").order_by("acted_at", "pk"),
    })
