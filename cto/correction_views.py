"""Pages for CTO corrections (cto/corrections.py, CLAUDE.md §26)."""

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from accounts.models import RoleAssignment as RA
from employees.models import Employee
from orgstructure.models import Section, Unit

from . import corrections as C
from .carryover import remaining_days
from .models import CTOClaimLine, CTOOpeningReview, CTOReduction
from .opening import entry_is_open
from .views import _employee_or_403, _show_errors


def _may_open_reductions(actor):
    return (C.can_file_reductions(actor) or actor.has_role(RA.ADMINISTRATIVE_OFFICER, viewing=True)
            or actor.has_role(RA.CHIEF_OF_HOSPITAL, viewing=True))


@login_required
def reductions(request):
    actor = _employee_or_403(request)
    if not _may_open_reductions(actor):
        raise PermissionDenied("Only HR Administrators, the AO and the COH open CTO reductions.")
    today = timezone.localdate()
    if request.method == "POST":
        try:
            if request.POST.get("action") == "file":
                line = get_object_or_404(CTOClaimLine, pk=request.POST.get("line"), claim__is_opening=True)
                C.file_reduction(actor, line, request.POST.get("days") or "0", request.POST.get("reason", ""),
                                 request.POST.get("evidence", ""), today)
                messages.success(request, "Reduction filed. It now waits for the AO.")
            else:
                red = get_object_or_404(CTOReduction, pk=request.POST.get("reduction"))
                C.act(actor, red, request.POST.get("action"), request.POST.get("notes", ""))
                messages.success(request, "Done.")
        except (ValidationError, ArithmeticError, ValueError) as exc:
            if isinstance(exc, ValidationError):
                _show_errors(request, exc)
            else:
                messages.error(request, "Enter the days as a number, e.g. 0.5 or 2.")
        return redirect(request.get_full_path())

    target = line = None
    if request.GET.get("employee") and C.can_file_reductions(actor):
        target = get_object_or_404(Employee, pk=request.GET["employee"])
    lines = []
    if target is not None:
        for ln in C.reducible_lines(target):
            ln.left = remaining_days(ln)
            lines.append(ln)
        if request.GET.get("line"):
            line = next((ln for ln in lines if str(ln.pk) == request.GET["line"]), None)
    rows = list(C.visible_reductions(actor)[:200])
    for r in rows:
        r.can_act = C.can_act(actor, r)
        r.one_step = r.can_act and C.is_one_step(r)
    return render(request, "cto/reductions.html", {
        "rows": rows,
        "waiting": [r for r in rows if r.can_act],
        "may_file": C.can_file_reductions(actor),
        "entry_open": entry_is_open(today),
        "lock_date": settings.CTO_OPENING_BALANCE_DATE,
        "employees": Employee.objects.filter(is_active=True).exclude(pk=actor.pk).order_by("surname", "first_name"),
        "target": target,
        "may_file_for_target": target is not None and actor in C.reduction_filers(target),
        "lines": lines,
        "line": line,
    })


@login_required
def opening_review(request):
    actor = _employee_or_403(request)
    is_hr = actor.has_role(RA.HR_ADMINISTRATOR, viewing=True) or actor.has_role(RA.HR_PROCESSOR, viewing=True)
    areas = C.review_areas(actor)
    if not areas and not is_hr:
        raise PermissionDenied("Only Supervisors (for their own staff) and HR open this page.")
    today = timezone.localdate()
    if request.method == "POST":
        section = Section.objects.filter(pk=request.POST.get("section") or None).first()
        unit = Unit.objects.filter(pk=request.POST.get("unit") or None).first()
        try:
            C.mark_reviewed(actor, section, unit, request.POST.get("note", ""), today)
            messages.success(request, "Marked as reviewed. HR can see it.")
        except ValidationError as exc:
            _show_errors(request, exc)
        return redirect(request.path)

    blocks = []
    for section, unit in areas:
        staff = list(C.area_staff(section, unit))
        by_emp = {}
        for ln in (CTOClaimLine.objects.filter(claim__is_opening=True, claim__employee__in=staff)
                   .exclude(state=CTOClaimLine.VOIDED).order_by("work_date", "id")):
            by_emp.setdefault(ln.claim.employee_id, []).append(ln)
        blocks.append({
            "label": C.area_label(section, unit), "section": section, "unit": unit,
            "rows": [(e, by_emp.get(e.pk, [])) for e in staff],
            "reviews": CTOOpeningReview.objects.filter(section=section, unit=unit).select_related("reviewer")[:5],
        })
    return render(request, "cto/opening_review.html", {
        "blocks": blocks,
        "all_reviews": CTOOpeningReview.objects.select_related("reviewer", "section", "unit")[:100] if is_hr else [],
        "is_hr": is_hr,
        "entry_open": entry_is_open(today),
        "lock_date": settings.CTO_OPENING_BALANCE_DATE,
    })
