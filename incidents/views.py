"""Incident report pages (CLAUDE.md §36). Who may open what: access.py. A page or report that a person may not
read answers 404, so nobody learns that a report exists."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from accounts.branding import file_prefix
from employees.permissions import get_acting_employee
from formkit.spec import formkit_context
from printouts.http import pdf_response

from . import access, f01, rules, services
from .availability import in_use, in_use_required, start_date
from .forms import ClassifyForm, CorrectForm, FocalForm, PaperForm, ReportForm
from .formspec import CLASSIFY_SPEC, CORRECT_SPEC, PAPER_SPEC, REPORT_SPEC
from .models import HARMS, CATEGORIES, IncidentFocal, IncidentReport as IR

SELECT = ("section", "unit__section", "reporter")


def _actor(request):
    actor = get_acting_employee(request.user)
    if actor is None:
        raise PermissionDenied("No employee record is linked to your account.")
    return actor


def _pso(request):
    actor = _actor(request)
    if not access.is_pso(actor):
        raise Http404
    return actor


def _page(view):
    """Every page: signed in, module in use, and never kept by the browser (a shared ward computer)."""
    return login_required(in_use_required(never_cache(view)))


def _rows(qs, today=None):
    today = today or timezone.localdate()
    return [{"r": r, "level": rules.review_level(r), "due": rules.review_due(r), "days": rules.days_open(r, today),
             "flags": rules.flags(r, today)} for r in qs.select_related(*SELECT)]


def _filed(r):
    """The summary pane of a form that works on an existing report."""
    return {"reference": r.reference, "status_html": r.get_status_display(),
            "filed_html": f"{timezone.localtime(r.submitted_at):%b %d, %Y %I:%M %p}",
            "cancel_url": reverse("incidents:detail", args=[r.pk])}


REPORT_ROUTE = ("You send the report", "Patient Safety Officer receives it and gives the IR number",
                "Head of the area comments within 1 working day",
                "Patient Safety Officer reviews and closes it", "You read the feedback")
PAPER_ROUTE = ("Saved with an IR number", "Head of the area comments, if not yet written on the form", "You classify, review and close it")


# -- reporting ------------------------------------------------------------------------------------------------

@_page
def report_new(request):
    actor = _actor(request)
    form = ReportForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        r = services.submit(form.save(commit=False), actor, request.user)
        messages.success(request, "Report sent to the Patient Safety Officer" + (
            "." if r.pso_only else " and the head of the area."))
        if r.is_serious:
            messages.warning(request, "This is a serious incident. Call the Patient Safety Officer and the Unit Head now.")
        return redirect("incidents:detail", r.pk)
    return render(request, "incidents/report_form.html", {
        "form": form, "psos": access.psos(),
        **formkit_context(REPORT_SPEC, form, cancel_url=reverse("incidents:mine"), status_html="Not yet sent",
                          reference="Given by the Patient Safety Officer", requestor=actor.full_name,
                          route=REPORT_ROUTE)})


@_page
def mine(request):
    actor = _actor(request)
    return render(request, "incidents/mine.html", {
        "reports": IR.objects.filter(reporter=actor).select_related("section", "unit__section")})


@_page
def area(request):
    actor = _actor(request)
    head, kinds = access.is_area_head(actor), access.focal_kinds(actor)
    if not head and not kinds:
        raise Http404
    labels = dict(IncidentFocal.KIND_CHOICES)
    return render(request, "incidents/area.html", {
        "is_head": head, "rows": _rows(access.area_reports(actor)) if head else [],
        "concerns": [(labels[k], _rows(access.concern_reports(k))) for k in kinds]})


# -- one report -----------------------------------------------------------------------------------------------

@_page
def detail(request, pk):
    actor = _actor(request)
    r = get_object_or_404(IR.objects.select_related(*SELECT, "head_by__employee"), pk=pk)
    full = access.readable(actor).filter(pk=pk).exists()
    own = r.reporter_id == actor.pk
    if not full and not own:
        raise Http404
    if not full:
        return render(request, "incidents/own.html", {"r": r})
    pso, reads_log = access.is_pso(actor), access.reads_log(actor)
    comment = access.may_comment(actor, r)
    return render(request, "incidents/detail.html", {
        "r": r, "own": own, "is_pso": pso, "reads_log": reads_log, "may_comment": comment,
        "show_reporter": reads_log or comment or own,
        "level": rules.review_level(r), "due": rules.review_due(r), "flags": rules.flags(r),
        "days": rules.days_open(r), "head_due": rules.head_due(r),
        "actions": r.actions.select_related("acted_by__employee") if reads_log else []})


@_page
@require_POST
def act(request, pk):
    actor = _actor(request)
    r = get_object_or_404(access.readable(actor), pk=pk)
    action = request.POST.get("action")
    try:
        if action == "head":
            services.head_comment(r, actor, request.user, request.POST.get("head_comments", ""))
            messages.success(request, "Your comments were saved and sent to the Patient Safety Officer.")
        elif not access.is_pso(actor):
            raise Http404
        elif action == "log":
            r = services.log(r, request.user)
            messages.success(request, f"Logged as {r.ir_no}. Classify it next.")
            return redirect("incidents:classify", r.pk)
        elif action == "not_logged":
            services.not_logged(r, request.user, request.POST.get("reason", ""))
            messages.success(request, "Marked as not logged. The reporter can see the reason.")
        else:
            raise Http404
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    return redirect("incidents:detail", pk)


@_page
def classify(request, pk):
    actor = _pso(request)
    r = get_object_or_404(IR, pk=pk)
    if not r.is_logged:
        messages.error(request, "Give the report its IR number first.")
        return redirect("incidents:detail", pk)
    if request.method != "POST" and not r.harm and r.initial_harm:
        r.harm = r.initial_harm  # start from the reporter's assessment; the PSO confirms or changes it
    if request.method != "POST" and not r.category and len(r.types_list) == 1:
        r.category = r.types_list[0]
    form = ClassifyForm(request.POST or None, instance=r)
    if request.method == "POST" and form.is_valid():
        changed = services.pso_update(form.save(commit=False), actor, request.user, ClassifyForm.Meta.fields)
        messages.success(request, "Saved." if changed else "Nothing was changed.")
        return redirect("incidents:detail", pk)
    saved = get_object_or_404(IR.objects.select_related(*SELECT), pk=pk)
    return render(request, "incidents/classify_form.html", {
        "form": form, "r": saved,
        "suggested": rules.SUGGESTED_SEVERITY,
        **formkit_context(CLASSIFY_SPEC, form, **_filed(saved))})


@_page
def correct(request, pk):
    _pso(request)
    r = get_object_or_404(IR, pk=pk)
    form = CorrectForm(request.POST or None, instance=r)
    if request.method == "POST" and form.is_valid():
        changed = services.correct(form.save(commit=False), request.user, CorrectForm.SAVED)
        messages.success(request, "Corrected: " + ", ".join(changed) + "." if changed else "Nothing was changed.")
        return redirect("incidents:detail", pk)
    saved = IR.objects.get(pk=pk)
    return render(request, "incidents/report_form.html", {
        "form": form, "correcting": saved, **formkit_context(CORRECT_SPEC, form, **_filed(saved))})


@_page
def paper_new(request):
    actor = _pso(request)
    form = PaperForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        r = form.save(commit=False)
        r.reporter = form.cleaned_data["reporter"]
        r = services.encode_paper(r, actor, request.user)
        messages.success(request, f"Saved as {r.ir_no}. Classify it next.")
        return redirect("incidents:classify", r.pk)
    return render(request, "incidents/report_form.html", {
        "form": form, "paper": True,
        **formkit_context(PAPER_SPEC, form, cancel_url=reverse("incidents:log"), status_html="Not yet saved",
                          reference="Given when you save", route=PAPER_ROUTE)})


# -- log, summary, settings, prints -----------------------------------------------------------------------------

def _reader(request):
    actor = _actor(request)
    if not access.reads_log(actor):
        raise Http404
    return actor


def _year(request):
    try:
        year = int(request.GET.get("year", ""))
    except ValueError:
        year = timezone.localdate().year
    return min(max(year, 2020), 2100)


def _years():
    years = {d.year for d in IR.objects.dates("received_on", "year")} | {d.year for d in IR.objects.dates("occurred_on", "year")}
    return sorted(years | {timezone.localdate().year}, reverse=True)


def _log_rows(request):
    qs = IR.objects.filter(status__in=IR.LOG_STATUSES, received_on__year=_year(request)).order_by("ir_no")
    chosen = {k: request.GET.get(k, "") for k in ("status", "category", "harm", "flagged")}
    for key in ("status", "category", "harm"):
        if chosen[key]:
            qs = qs.filter(**{key: chosen[key]})
    rows = _rows(qs)
    if chosen["flagged"]:
        rows = [x for x in rows if x["flags"]]
    return rows, chosen


@_page
def log(request):
    actor = _reader(request)
    rows, chosen = _log_rows(request)
    return render(request, "incidents/log.html", {
        "is_pso": access.is_pso(actor), "rows": rows[::-1], "chosen": chosen, "year": _year(request), "years": _years(),
        "new": IR.objects.filter(status=IR.SUBMITTED).select_related(*SELECT).order_by("submitted_at"),
        "left_out": IR.objects.filter(status=IR.NOT_LOGGED, received_on__year=_year(request)).select_related(*SELECT),
        "statuses": [c for c in IR.STATUS_CHOICES if c[0] in IR.LOG_STATUSES], "categories": CATEGORIES, "harms": HARMS,
        "query": request.GET.urlencode()})


@_page
def log_print(request):
    _reader(request)
    rows, _ = _log_rows(request)
    services.record(None, "print_f02", request.user, f"Year {_year(request)}")
    return render(request, "incidents/log_print.html", {"rows": rows, "year": _year(request), "printed_at": timezone.now()})


@_page
def summary(request):
    _reader(request)
    return render(request, "incidents/summary.html", {
        "s": rules.summary(_year(request)), "years": _years(), "printed_at": timezone.now(),
        "months": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]})


@login_required
@never_cache
def focal_settings(request):
    _pso(request)
    form = FocalForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        changed = [services.set_focal(k, form.cleaned_data[k], request.user) for k, _ in IncidentFocal.KIND_CHOICES]
        messages.success(request, "Saved." if any(changed) else "Nothing was changed.")
        return redirect("incidents:settings")
    from accounts.models import RoleAssignment
    from leave.permissions import employees_with_role

    return render(request, "incidents/settings.html", {
        "form": form, "psos": access.psos(), "psc": employees_with_role(RoleAssignment.PATIENT_SAFETY_COMMITTEE),
        "not_yet": not in_use(), "start": start_date()})


@_page
def f01_pdf(request, pk):
    _reader(request)
    r = get_object_or_404(IR.objects.select_related(*SELECT, "head_by__employee"), pk=pk)
    services.record(r, "print_f01", request.user)
    return pdf_response(request, lambda: f01.render_pdf(r),
                        f"{file_prefix()}_10F01_{r.reference.replace(' ', '_')}.pdf", "incidents:log")
