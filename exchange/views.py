from django.contrib import messages
from leave.permissions import RETURN_NEEDS_REMARK
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render

from accounts.one_at_a_time import one_at_a_time
from printouts.http import pdf_response

from .forms import DutyExchangeRequestForm
from .models import DutyExchangeRequest, DutyExchangeRequestAction
from .notifications import notify_status_change
from .permissions import (
    can_act_ao_step,
    can_act_coh_step,
    can_act_hr_step,
    UNIT_STEP,
    can_endorse,
    can_endorse_second,
    supervisor_step_result,
    can_view_exchange_request,
    get_acting_employee,
    visible_exchange_requests_for,
)


@login_required
def exchange_apply(request):
    acting_employee = get_acting_employee(request.user)
    if acting_employee is None:
        raise PermissionDenied("No employee record is linked to your account.")

    if request.method == "POST":
        form = DutyExchangeRequestForm(request.POST, employee_a=acting_employee)
        if form.is_valid():
            exchange_request = form.save(commit=False)
            exchange_request.employee_a = acting_employee
            exchange_request.full_clean()
            exchange_request.save()
            DutyExchangeRequestAction.objects.create(
                request=exchange_request, action="file", resulting_status=exchange_request.status,
                acted_by=request.user,
            )
            notify_status_change(exchange_request)
            messages.success(
                request, f"Exchange request filed. Awaiting {exchange_request.employee_b}'s consent."
            )
            for note in getattr(form, "schedule_notes", []):
                messages.info(request, note)
            return redirect("exchange:my_exchanges")
    else:
        form = DutyExchangeRequestForm(employee_a=acting_employee)

    # The next two months' last filing days for a regular exchange (2026-11-03).
    from datetime import date, timedelta

    from schedules.models import DutySchedule

    today = date.today()
    deadlines = []
    y, m = today.year, today.month
    for _ in range(2):
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        cutoff = DutySchedule.default_cutoff(y, m)
        deadlines.append((date(y, m, 1), cutoff - timedelta(days=7)))
    context = {"form": form, "deadlines": deadlines}
    from formkit.spec import enabled
    if not enabled("exchange"):
        return render(request, "exchange/exchange_apply.html", context)
    # Kaagapay form framework (one column): same form and POST, new layout only.
    from dataclasses import replace

    from django.urls import reverse
    from django.utils.html import format_html

    from formkit.spec import formkit_context

    from .formspec import EXCHANGE_ROUTE, EXCHANGE_SPEC
    spec = replace(EXCHANGE_SPEC, breadcrumb=(("My Exchanges", reverse("exchange:my_exchanges")),
                                              ("Request duty exchange", None)))
    context.update(formkit_context(spec, form, status_html=format_html('<span class="badge fk-badge-new">New, not yet filed</span>'),
                                   route=EXCHANGE_ROUTE, cancel_url=reverse("exchange:my_exchanges")))
    return render(request, "exchange/exchange_apply_fk.html", context)


@login_required
def my_exchanges(request):
    acting_employee = get_acting_employee(request.user)
    if acting_employee is None:
        raise PermissionDenied("No employee record is linked to your account.")
    requests = (
        DutyExchangeRequest.objects.filter(employee_a=acting_employee)
        | DutyExchangeRequest.objects.filter(employee_b=acting_employee)
    ).distinct()
    pending_my_consent = requests.filter(status=DutyExchangeRequest.PENDING_CONSENT, employee_b=acting_employee)
    return render(
        request, "exchange/my_exchanges.html",
        {"requests": requests, "pending_my_consent": pending_my_consent},
    )


@login_required
@one_at_a_time(DutyExchangeRequest)
def exchange_consent(request, pk):
    """Employee B's mutual-consent step (§8) — must happen before the
    request enters the Supervisor/HR/AO/COH routing chain."""
    acting_employee = get_acting_employee(request.user)
    exchange_request = get_object_or_404(DutyExchangeRequest, pk=pk)

    if acting_employee is None or acting_employee.pk != exchange_request.employee_b_id:
        raise PermissionDenied("Only the named Employee B may consent to this request.")
    if exchange_request.status != DutyExchangeRequest.PENDING_CONSENT:
        raise PermissionDenied("This request is no longer awaiting consent.")

    decision = request.POST.get("decision")
    if decision == "consent":
        from django.utils import timezone

        exchange_request.status = DutyExchangeRequest.SUBMITTED
        exchange_request.consented_at = timezone.now()
        exchange_request.save(update_fields=["status", "consented_at", "updated_at"])
        DutyExchangeRequestAction.objects.create(
            request=exchange_request, action="consent", resulting_status=exchange_request.status,
            acted_by=request.user,
        )
        notify_status_change(exchange_request)
        messages.success(request, "Consent recorded. Request submitted for Supervisor endorsement.")
    elif decision == "decline":
        exchange_request.status = DutyExchangeRequest.CONSENT_DECLINED
        exchange_request.save(update_fields=["status", "updated_at"])
        DutyExchangeRequestAction.objects.create(
            request=exchange_request, action="decline", resulting_status=exchange_request.status,
            acted_by=request.user,
        )
        notify_status_change(exchange_request)
        messages.info(request, "Consent declined. The request will not proceed.")
    else:
        raise PermissionDenied("Invalid decision.")

    return redirect("exchange:my_exchanges")


@login_required
def exchange_queue(request):
    acting_employee = get_acting_employee(request.user)
    requests = visible_exchange_requests_for(acting_employee).select_related("employee_a", "employee_b").order_by(
        "filed_at", "pk"
    )  # oldest first: first filed, first acted on (owner, 2026-10-06)
    return render(request, "exchange/exchange_queue.html", {"requests": requests})


@login_required
@one_at_a_time(DutyExchangeRequest)
def exchange_action(request, pk):
    """Single POST endpoint for every routing step, same dispatch shape as
    leave.views.leave_action / cto.views.cto_action. No balance to check
    at final approval — an exchange is one-for-one by construction (see
    models.py), so COH approval is a plain status transition."""
    acting_employee = get_acting_employee(request.user)
    exchange_request = get_object_or_404(DutyExchangeRequest, pk=pk)
    action = request.POST.get("action")
    notes = request.POST.get("notes", "").strip()

    if acting_employee is None:
        raise PermissionDenied("No employee record is linked to your account.")
    # A return or rejection always carries a remark (owner requests 2026-11-03).
    if action in ("return", "reject") and not notes:
        messages.error(request, RETURN_NEEDS_REMARK)
        return redirect("exchange:exchange_queue")

    status = exchange_request.status
    # Neither party acts on their own exchange (owner decision 2026-10-26).
    filers = [exchange_request.employee_a, exchange_request.employee_b]
    from accounts.models import RoleAssignment as RA
    from leave.permissions import oic_repeat_guard

    oic_error, notes = oic_repeat_guard(acting_employee, exchange_request, {
        DutyExchangeRequest.PROCESSED_BY_HR: RA.ADMINISTRATIVE_OFFICER,
        DutyExchangeRequest.RECOMMENDED_BY_AO: RA.CHIEF_OF_HOSPITAL}.get(status), notes, action=action)
    if oic_error:  # Item 5
        messages.error(request, oic_error)
        return redirect("exchange:exchange_queue")

    def apply_transition(new_status, action_name):
        exchange_request.status = new_status
        exchange_request.save(update_fields=["status", "updated_at"])
        DutyExchangeRequestAction.objects.create(
            request=exchange_request, action=action_name, resulting_status=new_status,
            notes=notes, acted_by=request.user,
        )
        notify_status_change(exchange_request)

    allowed = False

    from .permissions import can_endorse_remaining_side, second_endorsers_for, unit_sides

    sides = unit_sides(exchange_request) if status in (DutyExchangeRequest.SUBMITTED,
                                                       DutyExchangeRequest.ENDORSED_BY_ONE_UNIT_HEAD) else {}

    def after_both_unit_heads():
        """Both unit heads have endorsed: on to the section head, if any."""
        if second_endorsers_for(filers):
            apply_transition(DutyExchangeRequest.ENDORSED_BY_UNIT_HEAD, "endorse_unit")
        else:
            apply_transition(DutyExchangeRequest.ENDORSED_BY_SUPERVISOR, "endorse")

    if status == DutyExchangeRequest.SUBMITTED and sides and can_endorse(acting_employee, filers):
        # Cross-unit (2026-11-26): each party's unit head endorses, in either order.
        mine = [side for side, heads in sides.items() if acting_employee.pk in {h.pk for h in heads}]
        if not mine:
            raise PermissionDenied("You are not the unit head of either employee.")
        if action == "endorse":
            allowed = True
            if len(mine) == 2:  # heads both units (e.g. an OIC of both)
                after_both_unit_heads()
            else:
                exchange_request.first_unit_side = mine[0]
                exchange_request.save(update_fields=["first_unit_side", "updated_at"])
                apply_transition(DutyExchangeRequest.ENDORSED_BY_ONE_UNIT_HEAD, "endorse_unit_first")
        elif action in ("reject", "return"):
            allowed = True
            apply_transition(
                DutyExchangeRequest.REJECTED if action == "reject" else DutyExchangeRequest.RETURNED, action
            )
    elif status == DutyExchangeRequest.ENDORSED_BY_ONE_UNIT_HEAD and can_endorse_remaining_side(
            acting_employee, exchange_request):
        if action == "endorse":
            allowed = True
            after_both_unit_heads()
        elif action in ("reject", "return"):
            allowed = True
            apply_transition(
                DutyExchangeRequest.REJECTED if action == "reject" else DutyExchangeRequest.RETURNED, action
            )
    elif status == DutyExchangeRequest.SUBMITTED and can_endorse(acting_employee, filers):
        if action == "endorse":
            allowed = True
            # Two-level endorsement (2026-10-27): the unit head first, then the section head.
            if supervisor_step_result(acting_employee, filers) == UNIT_STEP:
                apply_transition(DutyExchangeRequest.ENDORSED_BY_UNIT_HEAD, "endorse_unit")
            else:
                apply_transition(DutyExchangeRequest.ENDORSED_BY_SUPERVISOR, "endorse")
        elif action in ("reject", "return"):
            allowed = True
            apply_transition(
                DutyExchangeRequest.REJECTED if action == "reject" else DutyExchangeRequest.RETURNED, action
            )
    elif status == DutyExchangeRequest.ENDORSED_BY_UNIT_HEAD and can_endorse_second(acting_employee, filers):
        if action == "endorse":
            allowed = True
            apply_transition(DutyExchangeRequest.ENDORSED_BY_SUPERVISOR, "endorse")
        elif action in ("reject", "return"):
            allowed = True
            apply_transition(
                DutyExchangeRequest.REJECTED if action == "reject" else DutyExchangeRequest.RETURNED, action
            )
    elif status == DutyExchangeRequest.ENDORSED_BY_SUPERVISOR and can_act_hr_step(acting_employee, filers, exchange_request):
        if action == "process":
            allowed = True
            apply_transition(DutyExchangeRequest.PROCESSED_BY_HR, "process")
        elif action in ("reject", "return"):
            allowed = True
            apply_transition(
                DutyExchangeRequest.REJECTED if action == "reject" else DutyExchangeRequest.RETURNED, action
            )
    elif status == DutyExchangeRequest.PROCESSED_BY_HR and can_act_ao_step(acting_employee, filers):
        if action == "recommend":
            allowed = True
            apply_transition(DutyExchangeRequest.RECOMMENDED_BY_AO, "recommend")
        elif action in ("reject", "return"):
            allowed = True
            apply_transition(
                DutyExchangeRequest.REJECTED if action == "reject" else DutyExchangeRequest.RETURNED, action
            )
    elif status == DutyExchangeRequest.RECOMMENDED_BY_AO and can_act_coh_step(acting_employee, filers):
        if action == "approve":
            # Batch 5: the swap is written into the duty schedule(s) at final
            # approval; if the schedule changed since filing, approval stops.
            from django.core.exceptions import ValidationError
            from django.db import transaction

            from .regular import apply_to_drafts
            from .schedule_checks import apply_to_schedules

            try:
                with transaction.atomic():
                    if exchange_request.kind == DutyExchangeRequest.KIND_REGULAR:
                        # Regular (owner 2026-11-03): filled into the month's draft and
                        # locked there; applied to a draft created later as well.
                        apply_to_drafts(exchange_request, request.user)
                    else:
                        apply_to_schedules(exchange_request, request.user)  # never touches a draft
                    apply_transition(DutyExchangeRequest.APPROVED, "approve")
            except ValidationError as exc:
                messages.error(request, "Not approved - the duty schedule no longer fits this exchange: "
                               + " ".join(exc.messages) + " Return the request instead.")
                return redirect("exchange:exchange_queue")
            allowed = True
        elif action in ("reject", "return"):
            allowed = True
            apply_transition(
                DutyExchangeRequest.REJECTED if action == "reject" else DutyExchangeRequest.RETURNED, action
            )

    if allowed:
        messages.success(request, "Action recorded.")
    else:
        raise PermissionDenied("You are not authorized to take this action on this request.")

    return redirect("exchange:exchange_queue")


@login_required
def print_exchange_form(request, pk):
    """Form No. BDH-ADM-HR-01F04-C (see exchange/exchange_form.py)."""
    from .exchange_form import render_pdf

    acting_employee = get_acting_employee(request.user)
    req = get_object_or_404(DutyExchangeRequest, pk=pk)
    if not can_view_exchange_request(acting_employee, req):
        raise PermissionDenied("You are not authorized to view this exchange request.")
    return pdf_response(
        request, lambda: render_pdf(req, printed_by=request.user),
        f"Exchange-of-Duty_{req.employee_a.surname}_{req.pk}.pdf", "exchange:my_exchanges",
    )


@login_required
def approved_exchanges(request):
    """Approved regular Exchanges of Duty by month, for the people who prepare
    and check schedules (owner decisions 2026-11-03): Supervisors see their
    own units/sections; HR, AO and COH see all."""
    from datetime import date

    from django.db.models import Q

    from leave.permissions import is_administrative_officer, is_chief_of_hospital, is_hr
    from official_requests.batch import supervised_employees

    acting = get_acting_employee(request.user)
    if acting is None:
        raise PermissionDenied("No employee record is linked to your account.")
    see_all = is_hr(acting, True) or is_administrative_officer(acting, True) or is_chief_of_hospital(acting, True)
    if not see_all and not acting.has_role("SUPERVISOR", viewing=True):
        raise PermissionDenied("Only Supervisors, HR, the AO and the COH can see this list.")
    today = date.today()
    nxt = date(today.year + (today.month == 12), today.month % 12 + 1, 1)
    try:
        year, month = int(request.GET.get("y", nxt.year)), int(request.GET.get("m", nxt.month))
        first = date(year, month, 1)
    except ValueError:
        first = nxt
    last = date(first.year + (first.month == 12), first.month % 12 + 1, 1)
    qs = (DutyExchangeRequest.objects.filter(kind=DutyExchangeRequest.KIND_REGULAR,
                                             status=DutyExchangeRequest.APPROVED)
          .filter(Q(date_a__gte=first, date_a__lt=last) | Q(date_b__gte=first, date_b__lt=last))
          .select_related("employee_a", "employee_b", "shift_a", "shift_b").order_by("date_a", "pk"))
    if not see_all:
        ids = supervised_employees(acting, viewing=True).values_list("pk", flat=True)
        qs = qs.filter(Q(employee_a_id__in=ids) | Q(employee_b_id__in=ids))
    prev = date(first.year - (first.month == 1), (first.month - 2) % 12 + 1, 1)
    return render(request, "exchange/approved_exchanges.html", {
        "exchanges": qs, "first": first, "prev": prev, "next": last})


@login_required
def exchange_detail(request, pk):
    """Part A, decision 2 (2026-11-27): a view-only page with the request and
    who processed each step. Open to the same people who may print it today
    (can_view_exchange_request); nothing new is shown to anyone else."""
    acting_employee = get_acting_employee(request.user)
    req = get_object_or_404(DutyExchangeRequest.objects.select_related("employee_a", "employee_b"), pk=pk)
    if not can_view_exchange_request(acting_employee, req):
        raise PermissionDenied("You are not authorized to view this exchange request.")
    return render(request, "exchange/exchange_detail.html", {
        "r": req, "history": req.actions.select_related("acted_by__employee").order_by("acted_at", "pk"),
    })
