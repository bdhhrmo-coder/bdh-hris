from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts import branding
from accounts.one_at_a_time import one_at_a_time
from employees.models import Employee
from employees.permissions import get_acting_employee

from . import access, clocks, pm, services
from .availability import in_use_required
from .forms import JobOrderForm, PMLineForm
from .models import JobOrder as J, PMScheduleLine as L, PriorityTarget, ServiceType, SettingChange


def _acting(request):
    return get_acting_employee(request.user)


def _job_for(request, pk):
    job = get_object_or_404(J.objects.select_related("service_type", "section", "unit", "employee", "technician"),
                            pk=pk)
    if not access.can_view(_acting(request), job):
        raise Http404
    return job


def _open():
    return J.objects.filter(status__in=J.OPEN_STATUSES).select_related(
        "service_type", "section", "unit", "employee", "technician")


# -- what waits for whom (menu counts, queues) ----------------------------------------------------------------

def approvals_for(acting):
    """Job orders waiting for this person to note or approve, PM lines waiting for the AO, and work waiting
    for their confirmation as office head."""
    if acting is None:
        return {"note": [], "approve": [], "confirm": [], "pm": []}
    note, approve, confirm = [], [], []
    for j in _open():
        if j.endorsed_at is None and j.status in (J.FILED, J.APPROVED, J.ASSIGNED, J.IN_PROGRESS, J.ON_HOLD,
                                                  J.DONE) and (j.status == J.FILED or j.emergency_path) \
                and access.may_endorse(acting, j):
            note.append(j)
        elif j.approved_at is None and (j.status == J.ENDORSED or (j.emergency_path and j.status in J.WORK_STATUSES
                                                                    + (J.DONE,))) and access.may_approve(acting, j):
            approve.append(j)
        if j.status == J.DONE and j.employee_id != acting.pk and access.may_confirm(acting, j):
            confirm.append(j)
    lines = list(L.objects.filter(status=L.PENDING).select_related("service_type", "section", "unit")) \
        if access.may_approve_pm(acting) else []
    lines = [ln for ln in lines if ln.created_by_id != acting.user_id]
    return {"note": note, "approve": approve, "confirm": confirm, "pm": lines}


def approvals_count(acting):
    a = approvals_for(acting)
    return len(a["note"]) + len(a["approve"]) + len(a["pm"])


def work_for(acting):
    """Job Order Queue: to assign (GSU head / ICTU), assigned to me (technician), all open for my office."""
    if acting is None:
        return {"assign": [], "mine": [], "open": []}
    assign, mine, open_ = [], [], []
    for j in _open():
        if j.technician_id == acting.pk and j.status in (J.ASSIGNED, J.IN_PROGRESS, J.ON_HOLD):
            mine.append(j)
        if access.may_receive(acting, j):
            if j.status == J.APPROVED:
                assign.append(j)
            elif j.status in J.WORK_STATUSES + (J.DONE,):
                open_.append(j)
    return {"assign": assign, "mine": mine, "open": open_}


def work_count(acting):
    w = work_for(acting)
    return len(w["assign"]) + len([j for j in w["mine"] if j.status != J.ON_HOLD])


def overdue_for(acting):
    if not access.is_ao_or_coh(acting, viewing=False):
        return []
    return [j for j in _open().filter(status__in=J.WORK_STATUSES) if clocks.is_overdue(j)]


# -- pages ------------------------------------------------------------------------------------------------------

@login_required
@in_use_required
def my_list(request):
    acting = _acting(request)
    if acting is None:
        raise PermissionDenied
    jobs = J.objects.filter(employee=acting).select_related("service_type", "section", "unit", "technician")
    to_confirm = [j for j in _open().filter(status=J.DONE) if j.employee_id != acting.pk and access.may_confirm(acting, j)]
    return render(request, "joborders/my_list.html", {"jobs": jobs[:200], "to_confirm": to_confirm})


def _form_context(form, acting, job=None):
    services_by_cat = {}
    for st in form.fields["service_type"].queryset:
        services_by_cat.setdefault(st.category, []).append(st)
    hints = {"INSTALLATION": "New fixtures, equipment", "REPAIR": "Something broken",
             "MAINTENANCE": "Cleaning, servicing", "IT": "Goes to ICTU"}
    return {"form": form, "job": job, "priorities": PriorityTarget.objects.all(),
            "categories": [(k, v, hints[k]) for k, v in ServiceType.CATEGORY_CHOICES],
            "services_by_cat": services_by_cat, "pilot_error": services.pilot_error(acting) if acting else ""}


def _render_form(request, ctx, acting):
    """Job Order form: old page, or the form framework (one column) when "joborder" is on. Same form and POST."""
    from formkit.spec import enabled
    if not enabled("joborder"):
        return render(request, "joborders/form.html", ctx)
    from dataclasses import replace

    from django.urls import reverse
    from django.utils.html import format_html

    from accounts.templatetags.badges import stage_badge
    from formkit.spec import formkit_context

    from .formspec import JOBORDER_ROUTE, JOBORDER_SPEC
    job = ctx.get("job")
    if job is not None:
        back = reverse("joborders:detail", args=[job.pk])
        crumbs, status = ((job.reference, back), ("Correct and resubmit", None)), stage_badge(job)
    else:
        back = reverse("joborders:mine")
        crumbs = (("My Job Orders", back), ("New Job Order", None))
        status = format_html('<span class="badge fk-badge-new">New, not yet filed</span>')
    ctx.update(formkit_context(replace(JOBORDER_SPEC, breadcrumb=crumbs), ctx["form"], status_html=status,
                               route=JOBORDER_ROUTE, cancel_url=back))
    return render(request, "joborders/form_fk.html", ctx)


@login_required
@in_use_required
def new(request):
    acting = _acting(request)
    if acting is None:
        raise PermissionDenied
    form = JobOrderForm(request.POST or None, employee=acting)
    dup = None
    if request.method == "POST" and form.is_valid():
        fields = form.job_fields()
        dup = J.objects.filter(section=fields["section"], unit=fields["unit"], service_type=fields["service_type"],
                               status__in=J.OPEN_STATUSES).exclude(status=J.RETURNED).first()
        if dup and not request.POST.get("continue_anyway"):
            ctx = _form_context(form, acting)
            ctx["duplicate"] = dup
            ctx["duplicate_visible"] = access.can_view(acting, dup)
            return _render_form(request, ctx, acting)
        try:
            job = services.file_job(acting, request.user, fields)
        except ValidationError as e:
            messages.error(request, " ".join(e.messages))
        else:
            if job.emergency_path:
                messages.warning(request, f"{job.reference} filed. Now PHONE the technician on duty.")
            else:
                messages.success(request, f"{job.reference} filed.")
            return redirect("joborders:detail", job.pk)
    return _render_form(request, _form_context(form, acting), acting)


@login_required
@in_use_required
@one_at_a_time(J)
def edit(request, pk):
    acting = _acting(request)
    job = _job_for(request, pk)
    if job.status != J.RETURNED or job.employee_id != getattr(acting, "pk", None):
        raise PermissionDenied
    form = JobOrderForm(request.POST or None, employee=acting, initial=JobOrderForm.initial_from(job))
    if request.method == "POST" and form.is_valid():
        services.resubmit(job, acting, request.user, form.job_fields())
        messages.success(request, f"{job.reference} resubmitted.")
        return redirect("joborders:detail", job.pk)
    return _render_form(request, _form_context(form, acting, job), acting)


@login_required
def due_preview(request):
    """HTMX: the due date and the Requested Due Date hint for the choices on the form (approval assumed now)."""
    st = ServiceType.objects.filter(pk=request.GET.get("service_type") or 0, active=True).first()
    pt = PriorityTarget.objects.filter(priority=request.GET.get("priority") or "").first()
    ctx = {"service": st, "priority": pt}
    if st and pt:
        now = timezone.now()
        due = clocks.completion_due(J(service_type=st, priority=pt.priority), now, pt)
        ctx["due"] = due
        rdd = request.GET.get("requested_due_date") or ""
        try:
            from datetime import date
            ctx["hint"] = clocks.requested_date_hint(date.fromisoformat(rdd), due) if rdd else ""
        except ValueError:
            ctx["hint"] = ""
    return render(request, "joborders/_due_preview.html", ctx)


def action_flags(acting, job):
    """What this person may do on this job order now. Used by the detail page AND the board rows (fix-r5
    item 3), so the two always offer the same actions."""
    flags = {
        "endorse": access.may_endorse(acting, job) and job.endorsed_at is None and not job.is_pm
                   and (job.status == J.FILED or (job.emergency_path and job.status not in (J.REJECTED, J.CANCELLED,
                                                                                         J.RETURNED))),
        "approve": access.may_approve(acting, job) and job.approved_at is None
                   and (job.status == J.ENDORSED or (job.emergency_path and job.status not in (J.REJECTED, J.CANCELLED,
                                                                                            J.RETURNED))),
        "return": services.may_return(acting, job),
        "reject": services.may_reject(acting, job),
        "cancel": services.may_cancel(acting, job),
        "assign": services.may_assign(acting, job),
        "priority": services.may_change_priority(acting, job),
        "extend": access.may_approve(acting, job) and job.status == J.ENDORSED and not job.arta_extension_reason,
        "suspend": access.may_manage_settings(acting) and job.arta_started_at is not None
                   and not job.arta_suspension_reason and job.employee_id != getattr(acting, "pk", None)
                   and job.approved_at is None,
        "start": access.is_technician_of(acting, job) and job.status == J.ASSIGNED,
        "hold": access.is_technician_of(acting, job) and job.status == J.IN_PROGRESS,
        "resume": access.is_technician_of(acting, job) and job.status == J.ON_HOLD,
        "done": access.is_technician_of(acting, job) and job.status == J.IN_PROGRESS,
        "confirm": access.may_confirm(acting, job),
        "reopen": services.may_reopen(acting, job),
        "edit": job.status == J.RETURNED and job.employee_id == getattr(acting, "pk", None),
    }
    # Endorse by someone who also approves (a section head's job order needs no office head step).
    flags["any"] = any(v for k, v in flags.items())
    return flags


def _detail_context(acting, job):
    flags = action_flags(acting, job)
    return {
        "job": job, "f": flags, "history": list(job.actions.select_related("acted_by__employee")),
        "holds": job.holds.all(),
        "arta_state": clocks.arta_state(job), "response_state": clocks.response_state(job),
        "completion_state": clocks.completion_state(job), "completion_due": clocks.effective_completion_due(job),
        "technicians": access.technicians(job.service_type.receiving_office) if flags["assign"] else [],
        "priorities": PriorityTarget.PRIORITY_CHOICES,
        "needs_notes": job.priority in (PriorityTarget.HIGH, PriorityTarget.EMERGENCY),
        "office_heads": access.office_heads(job) if job.employee else [],
    }


@login_required
def detail(request, pk):
    job = _job_for(request, pk)
    return render(request, "joborders/detail.html", _detail_context(_acting(request), job))


ACTIONS = {
    "endorse": lambda j, a, u, p: services.endorse(j, a, u, p.get("notes", "")),
    "approve": lambda j, a, u, p: services.approve(j, a, u, p.get("notes", "")),
    "return": lambda j, a, u, p: services.return_job(j, a, u, p.get("notes", "")),
    "reject": lambda j, a, u, p: services.reject_job(j, a, u, p.get("notes", "")),
    "cancel": lambda j, a, u, p: services.cancel_job(j, a, u, p.get("notes", "")),
    "start": lambda j, a, u, p: services.start(j, a, u),
    "hold": lambda j, a, u, p: services.hold(j, a, u, p.get("notes", ""), p.get("requisition_no", "")),
    "resume": lambda j, a, u, p: services.resume(j, a, u),
    "done": lambda j, a, u, p: services.mark_done(j, a, u, p.get("notes", ""), p.get("materials", "")),
    "confirm": lambda j, a, u, p: services.confirm(j, a, u, p.get("notes", "")),
    "reopen": lambda j, a, u, p: services.reopen(j, a, u, p.get("notes", "")),
    "suspend": lambda j, a, u, p: services.suspend_arta(j, a, u, p.get("notes", "")),
}


BOARD_ACTIONS = ("endorse", "approve", "return", "reject", "start", "resume", "hold", "done", "confirm", "assign")
QUEUE_BOARDS = ("joq1", "joq2", "joq3")  # Job Order Queue lists show the due column


def _board_row(request, job, action, error=""):
    """fix-r5 item 3: after an action from a board row, send back that row only (updated, or a short message
    when it has left this person's list). The action itself ran through act() below, as on the detail page."""
    from accounts.board_actions import done_message
    from accounts.templatetags.boards import board_actions_for

    job = J.objects.select_related("service_type", "section", "unit", "employee", "technician").get(pk=job.pk)
    board = request.POST.get("board", "")
    show_due = board in QUEUE_BOARDS
    row = (job, clocks.completion_state(job), clocks.effective_completion_due(job)) if show_due else job
    ctx = {"row": row, "act_board": board, "show_due": show_due}
    if error:
        ctx["board_error"] = error
    else:
        ctx["board_msg"] = done_message(action, job.reference)
        ctx["gone"] = not board_actions_for(request, job)["acts"]
    return render(request, "joborders/_row.html", ctx)


@login_required
@require_POST
@one_at_a_time(J)
def act(request, pk):
    from datetime import date

    acting = _acting(request)
    job = _job_for(request, pk)
    action = request.POST.get("action", "")
    from_board = bool(request.POST.get("board")) and request.headers.get("HX-Request") == "true" \
        and action in BOARD_ACTIONS
    try:
        if action == "assign":
            tech = Employee.objects.filter(pk=request.POST.get("technician") or 0).first()
            services.assign(job, acting, request.user, tech)
        elif action == "priority":
            services.change_priority(job, acting, request.user, request.POST.get("priority", ""),
                                     request.POST.get("notes", ""))
        elif action == "extend":
            try:
                new_date = date.fromisoformat(request.POST.get("new_date", ""))
            except ValueError:
                new_date = None
            services.extend_arta(job, acting, request.user, new_date, request.POST.get("notes", ""))
        elif action in ACTIONS:
            ACTIONS[action](job, acting, request.user, request.POST)
        else:
            raise PermissionDenied
    except ValidationError as e:
        if from_board:
            return _board_row(request, job, action, " ".join(e.messages) + " Nothing was changed.")
        messages.error(request, " ".join(e.messages))
    except PermissionDenied:
        if from_board:
            return _board_row(request, job, action, "You cannot do that on this job order now. Nothing was changed.")
        messages.error(request, "You cannot do that on this job order now. Nothing was changed.")
    else:
        if from_board:
            return _board_row(request, job, action)
        messages.success(request, "Saved.")
    return redirect("joborders:detail", job.pk)


@login_required
@in_use_required
def approvals(request):
    acting = _acting(request)
    a = approvals_for(acting)
    return render(request, "joborders/approvals.html", {**a, "overdue": overdue_for(acting)})


@login_required
@in_use_required
def queue(request):
    acting = _acting(request)
    if not access.is_receiving_staff(acting):
        raise PermissionDenied
    w = work_for(acting)
    rows = lambda js: [(j, clocks.completion_state(j), clocks.effective_completion_due(j)) for j in js]  # noqa: E731
    return render(request, "joborders/queue.html", {"assign": rows(w["assign"]), "mine": rows(w["mine"]),
                                                    "open": rows(w["open"])})


@login_required
def print_f47(request, pk):
    from .f47 import render_pdf

    job = _job_for(request, pk)
    from printouts.http import pdf_response

    from django.urls import reverse

    return pdf_response(request, lambda: render_pdf(job), f"{branding.file_prefix()}_01F47_{job.reference}.pdf",
                        reverse("joborders:detail", args=[job.pk]))


# -- PM schedule ------------------------------------------------------------------------------------------------

@login_required
def pm_list(request):
    acting = _acting(request)
    if not access.may_view_pm(acting):
        raise PermissionDenied
    lines = L.objects.select_related("service_type", "section", "unit").order_by("status", "next_date")
    offices = [o for o in (ServiceType.GSU, ServiceType.ICTU) if access.may_keep_pm(acting, o)]
    return render(request, "joborders/pm.html", {
        "lines": lines, "can_add": bool(offices), "can_approve": access.may_approve_pm(acting),
        "keeps": offices, "uid": request.user.pk})


@login_required
def pm_edit(request, pk=None):
    acting = _acting(request)
    offices = [o for o in (ServiceType.GSU, ServiceType.ICTU) if access.may_keep_pm(acting, o)]
    if not offices:
        raise PermissionDenied
    line = get_object_or_404(L, pk=pk) if pk else L()
    if pk and line.receiving_office not in offices:
        raise PermissionDenied
    form = PMLineForm(request.POST or None, instance=line if pk else None, offices=offices)
    if request.method == "POST" and form.is_valid():
        try:
            pm.save_line(acting, request.user, line, form.line_data())
        except ValidationError as e:
            form.add_error(None, " ".join(e.messages))
        else:
            messages.success(request, "Saved. It waits for the AO's approval." if line.status == L.PENDING
                             else "Saved.")
            return redirect("joborders:pm")
    from django.urls import reverse

    from formkit.spec import form_spec, render_page
    back = reverse("joborders:pm")
    title = "Edit PM line" if pk else "Add a PM line"
    spec = form_spec("pm_line", title, form, description=(
        "A new line, or a change to what, where, the service or how often, waits for the AO's approval. Job orders "
        "are created only from approved lines."))
    return render_page(request, "pm_line", "joborders/pm_form.html",
                       {"form": form, "line": line if pk else None, "history": line.actions.all() if pk else []},
                       spec, form, template="joborders/pm_form_fk.html", cancel_url=back, submit="Save",
                       breadcrumb=(("Preventive Maintenance Schedule", back), (title, None)),
                       route=("GSU head or ICTU saves", "AO approves"))


@login_required
@require_POST
def pm_act(request, pk):
    acting = _acting(request)
    line = get_object_or_404(L, pk=pk)
    action, notes = request.POST.get("action"), request.POST.get("notes", "")
    try:
        if action == "approve":
            pm.approve_line(acting, request.user, line)
        elif action == "return":
            pm.return_line(acting, request.user, line, notes)
        elif action == "off":
            pm.switch_off(acting, request.user, line, notes)
        else:
            raise PermissionDenied
    except ValidationError as e:
        messages.error(request, " ".join(e.messages))
    except PermissionDenied:
        messages.error(request, "You cannot do that on this line. Nothing was changed.")
    else:
        messages.success(request, "Saved.")
    return redirect("joborders:pm")


# -- settings (HR Administrator) --------------------------------------------------------------------------------

@login_required
def settings_page(request):
    acting = _acting(request)
    if not access.may_manage_settings(acting):
        raise PermissionDenied
    if request.method == "POST":
        changed = 0
        for st in ServiceType.objects.all():
            raw = request.POST.get(f"days_{st.pk}")
            if raw is None:
                continue
            days = None if raw.strip() in ("", "0") else int(raw) if raw.strip().isdigit() else st.target_days
            active = request.POST.get(f"active_{st.pk}") == "on"
            if st.preventive:
                days = None
            if days != st.target_days or active != st.active:
                SettingChange.objects.create(
                    what=f"Service: {st}", changed_by=request.user,
                    detail=f"target {st.target_label} -> "
                           f"{'Same day' if days is None and not st.preventive else (st.target_label if st.preventive else f'{days} working days')}; "
                           f"active {st.active} -> {active}")
                st.target_days, st.active = days, active
                st.save()
                changed += 1
        for pt in PriorityTarget.objects.all():
            vals = {}
            for f in ("response_hours", "completion_hours", "completion_days"):
                raw = (request.POST.get(f"{f}_{pt.pk}") or "").strip()
                vals[f] = int(raw) if raw.isdigit() and int(raw) > 0 else None
            if vals["response_hours"] is None or (vals["completion_hours"] is None and vals["completion_days"] is None):
                messages.error(request, f"{pt}: a response time and a completion time are required. "
                                        "That line was not changed.")
                continue
            if any(getattr(pt, f) != v for f, v in vals.items()):
                SettingChange.objects.create(what=f"Priority: {pt}", changed_by=request.user,
                                             detail=f"{pt.summary} -> {vals}")
                for f, v in vals.items():
                    setattr(pt, f, v)
                pt.save()
                changed += 1
        name, cat = (request.POST.get("new_name") or "").strip(), request.POST.get("new_category")
        if name and cat in dict(ServiceType.CATEGORY_CHOICES):
            raw = (request.POST.get("new_days") or "").strip()
            st = ServiceType.objects.create(
                category=cat, name=name[:80], target_days=int(raw) if raw.isdigit() and int(raw) > 0 else None,
                receiving_office=ServiceType.ICTU if cat == ServiceType.IT else ServiceType.GSU,
                order=ServiceType.objects.count() + 1)
            SettingChange.objects.create(what=f"Service: {st}", changed_by=request.user,
                                         detail=f"added, target {st.target_label}")
            changed += 1
        messages.success(request, f"{changed} change(s) saved." if changed else "No change.")
        return redirect("joborders:settings")
    return render(request, "joborders/settings.html", {
        "services": ServiceType.objects.all(), "priorities": PriorityTarget.objects.all(),
        "categories": ServiceType.CATEGORY_CHOICES, "changes": SettingChange.objects.select_related("changed_by")[:30]})


# -- report -----------------------------------------------------------------------------------------------------

@login_required
def report(request):
    """Job Order report (plan section 10; owner decisions 2026-12-09): a month, a quarter or a year; the
    same figures on screen, in the PDF and in Excel (report.build)."""
    from . import report as rep

    acting = _acting(request)
    scope = access.report_scope(acting)
    if scope is None:
        raise PermissionDenied
    today = timezone.localdate()
    kind = request.GET.get("kind") if request.GET.get("kind") in dict(rep.KINDS) else rep.MONTH
    default_n = {rep.MONTH: today.month, rep.QUARTER: (today.month - 1) // 3 + 1, rep.YEAR: 1}[kind]
    top = {rep.MONTH: 12, rep.QUARTER: 4, rep.YEAR: 1}[kind]
    try:
        year = int(request.GET.get("year") or today.year)
        n = int(request.GET.get("n") or request.GET.get("month") or default_n)
        assert 1 <= n <= top and 2026 <= year <= 2100
    except (ValueError, AssertionError):
        year, n = today.year, default_n
    d = rep.build(kind, year, n, scope, viewer=acting)
    fmt = request.GET.get("format")
    if fmt in ("xlsx", "pdf"):
        try:
            return rep.export(d, fmt)
        except RuntimeError as exc:
            import logging

            logging.getLogger(__name__).error("Job Order report PDF failed: %s", exc)
            messages.error(request, "The PDF could not be made right now. Please contact your System "
                                    "Administrator (the server's PDF converter may not be working). "
                                    "The Excel file still works.")
            return redirect(f"{request.path}?kind={kind}&year={year}&n={n}")
    return render(request, "joborders/report.html", {
        "d": d, "kind": kind, "kinds": rep.KINDS, "year": year, "n": n, "charts": rep.screen_charts(d),
        "notes": rep.NOTES, "months": [(m, date(2000, m, 1).strftime("%B")) for m in range(1, 13)],
        "quarters": [(q, f"Q{q}") for q in range(1, 5)], "years": range(2026, today.year + 2)})
