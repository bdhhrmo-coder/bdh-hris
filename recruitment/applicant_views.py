"""Applicant and application screens: receive an application, the applicant list and page, the
application page (document checklist, notice texts, withdraw)."""

from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from employees.models import Employee
from employees.permissions import get_acting_employee

from . import applications as AP
from . import screening as SC
from .models import Applicant, Application as A, Screening as S, VacancyPosting as VP


def _acting(request):
    acting = get_acting_employee(request.user)
    if acting is None:
        raise PermissionDenied("No employee record.")
    return acting


def _require_view(acting):
    if not AP.sees_applicants(acting):
        raise PermissionDenied("Applicant records are for HR, the HRMPSB secretariat, the AO and the COH.")


def _require_encode(acting):
    if not AP.may_encode(acting):
        raise PermissionDenied("HR or the HRMPSB secretariat encodes applications.")


def _date(raw):
    try:
        return date.fromisoformat(raw) if raw else None
    except ValueError:
        return None


def _applicant_data(request):
    data = {k: request.POST.get(k, "") for k in ("surname", "first_name", "middle_name", "name_ext", "birth_date",
                                                 "mobile", "email", "address")}
    pk = request.POST.get("employee") or ""
    data["employee"] = Employee.objects.filter(pk=pk).first() if pk.isdigit() else None
    return data


def _employees():
    return Employee.objects.filter(is_active=True).order_by("surname", "first_name")


@login_required
def receive(request, pk):
    acting = _acting(request)
    _require_encode(acting)
    p = get_object_or_404(VP, pk=pk)
    if not AP.may_receive_for(p):
        raise PermissionDenied("Applications are recorded only for an approved Notice of Vacancy.")
    dups = []
    if request.method == "POST":
        existing = request.POST.get("existing") or ""
        applicant = Applicant.objects.filter(pk=existing).first() if existing.isdigit() else None
        try:
            app = AP.receive(acting, request.user, p, _date(request.POST.get("received_on")),
                             request.POST.get("received_how", ""), applicant=applicant,
                             applicant_data=None if applicant else _applicant_data(request),
                             confirm_new=request.POST.get("confirm_new") == "1")
            messages.success(request, f"Application {app.control_no} recorded."
                             + (" It was received outside the posting period (flagged)." if app.late else ""))
            return redirect("recruitment:application", pk=app.pk)
        except ValidationError as exc:
            dups = getattr(exc, "duplicates", [])
            for m in exc.messages:
                messages.error(request, m)
    return render(request, "recruitment/receive.html", {
        "p": p, "v": request.POST if request.method == "POST" else {}, "dups": dups,
        "hows": A.HOW_CHOICES, "employees": _employees()})


@login_required
def applicant_list(request):
    acting = _acting(request)
    _require_view(acting)
    q = " ".join((request.GET.get("q") or "").split())
    qs = Applicant.objects.prefetch_related("applications__posting")
    if q:
        f = Q(applications__control_no__iexact=q)
        for word in q.split():
            f |= Q(surname__icontains=word) | Q(first_name__icontains=word)
        qs = qs.filter(f).distinct()
    return render(request, "recruitment/applicant_list.html", {"rows": list(qs[:300]), "q": q})


@login_required
def applicant_detail(request, pk):
    acting = _acting(request)
    _require_view(acting)
    a = get_object_or_404(Applicant.objects.select_related("employee"), pk=pk)
    dups = []
    may_edit = AP.may_encode(acting) and not AP.own(acting, a)
    if request.method == "POST":
        if not may_edit:
            raise PermissionDenied("You cannot change this applicant's details.")
        try:
            AP.edit_applicant(acting, request.user, a, _applicant_data(request), confirm=request.POST.get("confirm") == "1")
            messages.success(request, "Saved.")
            return redirect("recruitment:applicant", pk=a.pk)
        except ValidationError as exc:
            dups = getattr(exc, "duplicates", [])
            for m in exc.messages:
                messages.error(request, m)
    return render(request, "recruitment/applicant_detail.html", {
        "a": a, "apps": a.applications.select_related("posting").order_by("-received_on"),
        "keep_until": AP.keep_until(a), "may_edit": may_edit, "dups": dups,
        "v": request.POST if request.method == "POST" else None, "employees": _employees() if may_edit else []})


@login_required
def application_detail(request, pk):
    acting = _acting(request)
    _require_view(acting)
    app = get_object_or_404(A.objects.select_related("posting", "applicant", "screening__screened_by"), pk=pk)
    sv = request.session.pop(f"rec_screen_{app.pk}", None) or SC.initial(app)
    screening = getattr(app, "screening", None)
    return render(request, "recruitment/application_detail.html", {
        "app": app, "rows": AP.checklist_rows(app), "doc_choices": A.DOC_CHOICES, "missing": AP.missing(app),
        "notices": AP.notices(app), "may_check": AP.may_check(acting, app),
        "actions": app.actions.select_related("acted_by__employee"),
        "screening": screening, "may_screen": SC.may_screen(acting, app), "screen_locked": SC.locked(app), "sv": sv,
        "factors": [(k, label, qs, sv.get(k, ""), sv.get(f"{k}_note", "")) for k, label, qs in SC.rows(app)],
        "checks": [(k, label, sv.get(k, "")) for k, label in S.CHECKS], "results": S.RESULT_CHOICES,
        "on_time_dates": SC.on_time_from_dates(app)})


@login_required
def screening_print(request, pk):
    """BDH-ADM-HR-01F03 filled in from the application's checklist and screening."""
    acting = _acting(request)
    _require_view(acting)
    app = get_object_or_404(A.objects.select_related("posting", "applicant", "screening__screened_by"), pk=pk)
    s = getattr(app, "screening", None)
    if s is None:
        raise Http404
    return render(request, "recruitment/screening_print.html", {
        "app": app, "s": s, "rows": AP.checklist_rows(app),
        "factors": [(label, qs, getattr(s, k), getattr(s, f"{k}_note")) for k, label, qs in SC.rows(app)],
        "checks": [(label, getattr(s, k)) for k, label in S.CHECKS], "printed_at": timezone.localtime()})


@login_required
@require_POST
def application_act(request, pk):
    acting = _acting(request)
    _require_view(acting)
    app = get_object_or_404(A.objects.select_related("posting", "applicant"), pk=pk)
    what = request.POST.get("what", "")
    try:
        if what == "checklist":
            values = {k: request.POST.get(f"doc_{k}", "") for k, _ in app.posting.checklist_items()}
            app = AP.set_checklist(acting, request.user, app, values, _date(request.POST.get("complete_by")))
            messages.success(request, f"Checklist saved: {app.get_status_display()}.")
        elif what == "screen":
            keys = [k for k, _ in S.FACTORS + S.CHECKS] + [f"{k}_note" for k, _ in S.FACTORS] + [
                "result", "reason", "override"]
            data = {k: request.POST.get(k, "") for k in keys}
            try:
                s = SC.save(acting, request.user, app, data)
            except ValidationError:
                request.session[f"rec_screen_{app.pk}"] = data
                raise
            messages.success(request, f"Screening saved: {s.get_result_display().split(':')[0]}.")
        elif what == "withdraw":
            AP.withdraw(acting, request.user, app, request.POST.get("remark"))
            messages.success(request, "Marked as withdrawn.")
        elif what == "reopen":
            AP.undo_withdraw(acting, request.user, app, request.POST.get("remark"))
            messages.success(request, "Withdrawal undone.")
        else:
            raise Http404
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    return redirect("recruitment:application", pk=app.pk)
