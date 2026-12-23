"""Notice of Vacancy screens: list, prepare / edit, the posting page, COH approval, the printable F02."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from employees.permissions import get_acting_employee

from . import applications as AP
from . import postings as PQ
from . import screening as SC
from .models import DOCUMENTS, Application, RecruitmentRequest as RR, VacancyPosting as VP


def _acting(request):
    acting = get_acting_employee(request.user)
    if acting is None:
        raise PermissionDenied("No employee record.")
    return acting


def _require_view(acting):
    if not PQ.sees_postings(acting):
        raise PermissionDenied("Notices of Vacancy are for HR, the AO, the COH and the HRMPSB secretariat.")


def _get(acting, pk):
    _require_view(acting)
    return get_object_or_404(VP.objects.select_related("request", "section", "prepared_by"), pk=pk)


@login_required
def posting_list(request):
    acting = _acting(request)
    _require_view(acting)
    waiting = PQ.waiting_for(acting, request.user)
    tab = request.GET.get("tab") or ("waiting" if waiting else "open")
    today = timezone.localdate()
    qs = VP.objects.select_related("request", "section")
    if tab == "waiting":
        rows = waiting
    elif tab == "open":
        rows = [p for p in qs.filter(status__in=[VP.DRAFT, VP.FOR_APPROVAL, VP.RETURNED, VP.APPROVED])
                if p.status != VP.APPROVED or p.closing_date >= today]
    else:
        rows = list(qs[:300])
    counts = {}
    for row in Application.objects.filter(posting__in=[p.pk for p in rows]).values_list("posting_id", flat=True):
        counts[row] = counts.get(row, 0) + 1
    return render(request, "recruitment/posting_list.html", {
        "rows": [{"p": p, "phase": PQ.phase(p, today), "badge": PQ.badge(p, today), "n": counts.get(p.pk, 0)}
                 for p in rows],
        "tab": tab, "n_waiting": len(waiting),
        "ready": PQ.ready_requests() if PQ.may_prepare(acting) else []})


def _form_data(request):
    data = dict(request.POST.items())
    data["documents"] = request.POST.getlist("documents")
    return data


def _render_form(request, r, p=None, values=None):
    v = values or {}
    docs = v.get("documents") if isinstance(v.get("documents"), list) else []
    return render(request, "recruitment/posting_form.html", {
        "r": r, "p": p, "v": v, "doc_choices": [(k, l, k in docs) for k, l in DOCUMENTS],
        "warning": PQ.short_warning((PQ._date(v.get("posted_on")), PQ._date(v.get("closing_date")))),
        "least": PQ.rules()["MIN_POSTING_DAYS"]})


@login_required
def posting_new(request):
    acting = _acting(request)
    if not PQ.may_prepare(acting):
        raise PermissionDenied("HR prepares the Notice of Vacancy.")
    pk = request.POST.get("request") or request.GET.get("request") or ""
    r = get_object_or_404(RR.objects.select_related("item", "section"), pk=pk) if pk.isdigit() else None
    if r is None:
        raise Http404
    if not PQ.request_ready(r):
        messages.error(request, f"{r.reference} cannot be posted: its route is not finished or it already has a "
                                "Notice of Vacancy.")
        return redirect("recruitment:request", pk=r.pk)
    if request.method == "POST":
        try:
            p = PQ.create(acting, request.user, r, _form_data(request), submit=request.POST.get("send") == "1")
            messages.success(request, f"{p.vacancy_id} saved." + (" Sent to the COH." if p.status == VP.FOR_APPROVAL
                                                                 else " It is a draft until you send it."))
            return redirect("recruitment:posting", pk=p.pk)
        except ValidationError as exc:
            for m in exc.messages:
                messages.error(request, m)
        return _render_form(request, r, values=_form_data(request))
    return _render_form(request, r, values=PQ.prefill(r))


@login_required
def posting_edit(request, pk):
    acting = _acting(request)
    p = _get(acting, pk)
    if not PQ.may_edit(acting, p):
        raise PermissionDenied("Only HR edits a draft or a returned notice.")
    if request.method == "POST":
        try:
            PQ.update(acting, request.user, p, _form_data(request), submit=request.POST.get("send") == "1")
            messages.success(request, "Sent to the COH." if request.POST.get("send") == "1" else "Saved.")
            return redirect("recruitment:posting", pk=p.pk)
        except ValidationError as exc:
            for m in exc.messages:
                messages.error(request, m)
        return _render_form(request, p.request, p, _form_data(request))
    values = {f: getattr(p, f) for f in PQ.TEXT_FIELDS}
    values.update(vacancies=p.vacancies, documents=list(p.documents or []), posted_on=p.posted_on.isoformat(),
                  closing_date=p.closing_date.isoformat())
    return _render_form(request, p.request, p, values)


@login_required
def posting_detail(request, pk):
    acting = _acting(request)
    p = _get(acting, pk)
    today = timezone.localdate()
    apps = list(p.applications.select_related("applicant", "screening").order_by("control_no")) \
        if AP.sees_applicants(acting) else []
    return render(request, "recruitment/posting_detail.html", {
        "p": p, "phase": PQ.phase(p, today), "badge": PQ.badge(p, today), "warning": PQ.short_warning(p),
        "days": PQ.period_days(p), "docs": p.checklist_items(),
        "may_edit": PQ.may_edit(acting, p), "may_approve": PQ.may_approve(acting, request.user, p),
        "may_cancel": PQ.may_cancel(acting, p), "may_receive": AP.may_encode(acting) and AP.may_receive_for(p),
        "apps": apps, "sees_apps": AP.sees_applicants(acting), "screen_counts": SC.counts(apps),
        "plantilla": p.request.track == RR.PLANTILLA,
        "actions": p.actions.select_related("acted_by__employee"), "printable": p.status == VP.APPROVED})


@login_required
@require_POST
def posting_act(request, pk):
    acting = _acting(request)
    p = _get(acting, pk)
    what = request.POST.get("what", "")
    try:
        if what in ("approve", "return"):
            PQ.decide(acting, request.user, p, what, request.POST.get("remark"))
        elif what == "cancel":
            PQ.cancel(acting, request.user, p, request.POST.get("remark"))
        elif what == "send":
            PQ.update(acting, request.user, p, _saved_values(p), submit=True)
        else:
            raise ValidationError("Unknown action.")
        messages.success(request, "Done.")
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    return redirect("recruitment:posting", pk=p.pk)


def _saved_values(p):
    values = {f: getattr(p, f) for f in PQ.TEXT_FIELDS}
    values.update(vacancies=p.vacancies, documents=list(p.documents or []), posted_on=p.posted_on,
                  closing_date=p.closing_date)
    return values


@login_required
def posting_print(request, pk):
    """BDH-ADM-HR-01F02, filled in from the approved notice, with the COH's digital approval."""
    acting = _acting(request)
    p = _get(acting, pk)
    if p.status != VP.APPROVED:
        raise Http404
    coh, ao = PQ.addressees()
    return render(request, "recruitment/posting_print.html", {
        "p": p, "docs": p.checklist_items(), "stamp": PQ.approval_stamp(p), "coh": coh, "ao": ao,
        "form_code": PQ.FORM_CODE, "printed_at": timezone.localtime()})
