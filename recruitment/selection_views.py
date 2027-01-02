"""Screens for Recruitment Phase 4 part 2: reference checks (F17), deliberation and ranking (F13, F15, F06),
selection (F07) and the list of selections waiting for the AO or the COH."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import applications as AP
from . import assessment as AS
from . import selection as SL
from .models import (Application as A, Deliberation as D, RankLine, ReferenceCheck as RC, Screening as S,
                     Selection as SEL, VacancyPosting as VP)
from .posting_views import _acting


def _posting(acting, pk):
    if not AP.sees_applicants(acting):
        raise PermissionDenied("This is for HR, the HRMPSB secretariat, the AO and the COH.")
    p = get_object_or_404(VP.objects.select_related("request", "section"), pk=pk)
    if p.status != VP.APPROVED:
        raise Http404
    return p


def _errors(request, exc):
    for msg in exc.messages:
        messages.error(request, msg)


# --- reference checks ---------------------------------------------------------------------------------------

def _application(acting, pk):
    if not AP.sees_applicants(acting):
        raise PermissionDenied("This is for HR, the HRMPSB secretariat, the AO and the COH.")
    return get_object_or_404(A.objects.select_related("posting", "applicant"), pk=pk)


@login_required
def references(request, pk):
    acting = _acting(request)
    app = _application(acting, pk)
    return render(request, "recruitment/references.html", {
        "app": app, "checks": app.reference_checks.select_related("checked_by__employee", "voided_by__employee"),
        "may": AP.may_check(acting, app) and app.status != A.WITHDRAWN, "consent": SL.consent_on_file(app),
        "questions": list(enumerate(RC.QUESTIONS, start=1)), "results": RC.RESULT_CHOICES,
        "status": SL.REFERENCE_WORDS[SL.reference_status(app)], "today": timezone.localdate()})


@login_required
@require_POST
def reference_act(request, pk):
    acting = _acting(request)
    app = _application(acting, pk)
    what = request.POST.get("what", "")
    try:
        if what == "consent":
            SL.record_consent(acting, request.user, app, request.POST)
        elif what == "consent_withdraw":
            SL.withdraw_consent(acting, request.user, app, request.POST)
        elif what == "add":
            SL.add_reference_check(acting, request.user, app, request.POST)
        elif what in ("void", "resolve"):
            rc = get_object_or_404(RC, pk=request.POST.get("check") or 0, application=app)
            if what == "void":
                SL.void_reference_check(acting, request.user, rc, request.POST.get("remark", ""))
            else:
                SL.resolve_concerns(acting, request.user, rc, request.POST.get("remark", ""))
        else:
            raise ValidationError("Unknown action.")
        messages.success(request, "Saved.")
    except ValidationError as exc:
        _errors(request, exc)
    return redirect("recruitment:references", pk=app.pk)


@login_required
def reference_print(request, pk):
    """BDH-ADM-HR-01F17, one reference check."""
    acting = _acting(request)
    rc = get_object_or_404(RC.objects.select_related("application__posting", "application__applicant",
                                                     "checked_by__employee"), pk=pk)
    _application(acting, rc.application_id)
    return render(request, "recruitment/reference_print.html", {
        "rc": rc, "app": rc.application, "consent": SL.consent_on_file(rc.application),
        "printed_at": timezone.localtime()})


# --- deliberation, ranking, selection -------------------------------------------------------------------------

@login_required
def selection(request, pk):
    acting = _acting(request)
    p = _posting(acting, pk)
    d = SL.deliberation(p)
    lines = list(d.lines.select_related("application__applicant")) if d else []
    sels = list(p.selections.select_related("application__applicant", "prepared_by"))
    for s in sels:
        s.may_recommend = SL.may_recommend(acting, request.user, s)
        s.may_approve = SL.may_approve(acting, request.user, s)
        s.may_edit = SL.may_edit(acting, s)
        s.may_capitol = SL.may_record_capitol(acting, s)
        s.may_cancel = SL.may_cancel(acting, s)
        s.checks = SL.checklist(s)
    editable = AS.may_manage(acting) and (d is None or d.status == D.DRAFT)
    shortlist = AS.shortlist(p)
    for a in shortlist:
        a.ref_status = SL.REFERENCE_WORDS[SL.reference_status(a)]
        a.consent = SL.consent_on_file(a)
    present, total = SL.quorum_count(p, d) if d else (0, len(SL.voting(p)))
    attendees = SL.attendees(p)
    for m in attendees:
        m.absent_reason = d.absence_reason(m) if d else ""
    present_ids = {m.pk for m in attendees if d and d.present(m)}
    return render(request, "recruitment/selection.html", {
        "p": p, "d": d, "lines": lines, "sels": sels, "editable": editable, "shortlist": shortlist,
        "attendees": attendees, "present_ids": present_ids, "present": present, "total": total,
        "delib_warnings": SL.deliberation_warnings(p, d), "rank_warnings": SL.ranking_warnings(d),
        "submit_errors": SL.submit_errors(p, d) if editable and d else [],
        "may_return_ranking": SL.may_return_ranking(acting, p, d), "may_prepare": SL.may_prepare(acting, p),
        "slots_left": p.vacancies - len(SL.live_selections(p)), "natures": SEL.NATURE_CHOICES,
        "bases": [b for b in SEL.BASIS_CHOICES if b[0] != SEL.BASIS_TOP],
        "top": SL.top_available_rank(p, d) if d and d.status == D.SUBMITTED else None,
        "plantilla": SL._is_plantilla(p), "today": timezone.localdate(), "max_ranked": SL.MAX_RANKED})


@login_required
@require_POST
def selection_act(request, pk):
    acting = _acting(request)
    p = _posting(acting, pk)
    what = request.POST.get("what", "")
    u = request.user
    try:
        if what == "deliberate":
            SL.save_deliberation(acting, u, p, request.POST)
        elif what == "rank":
            SL.save_rank_line(acting, u, p, request.POST)
        elif what == "rank_remove":
            d = SL.deliberation(p)
            line = get_object_or_404(RankLine, pk=request.POST.get("line") or 0, deliberation=d)
            SL.remove_rank_line(acting, u, p, line)
        elif what == "submit":
            SL.submit_ranking(acting, u, p)
        elif what == "return_ranking":
            SL.return_ranking(acting, u, p, request.POST.get("remark", ""))
        elif what == "prepare":
            SL.prepare(acting, u, p, request.POST)
        else:
            s = get_object_or_404(SEL, pk=request.POST.get("selection") or 0, posting=p)
            if what == "edit":
                SL.edit(acting, u, s, request.POST)
            elif what in ("recommend", "approve", "return"):
                SL.decide(acting, u, s, what, request.POST.get("remark", ""))
            elif what in ("forward", "appoint", "not_appoint"):
                SL.record_capitol(acting, u, s, what, request.POST)
            elif what == "cancel":
                SL.cancel(acting, u, s, request.POST.get("remark", ""))
            else:
                raise ValidationError("Unknown action.")
        messages.success(request, "Saved.")
    except ValidationError as exc:
        _errors(request, exc)
    return redirect("recruitment:selection", pk=p.pk)


@login_required
def deliberation_print(request, pk, form):
    """F13 minutes, F15 Comparative Assessment Result or F06 HRMPSB Resolution, from the recorded deliberation."""
    acting = _acting(request)
    p = _posting(acting, pk)
    d = SL.deliberation(p)
    if d is None or form not in ("f13", "f15", "f06"):
        raise Http404
    rows = [{"m": m, "present": d.present(m), "reason": d.absence_reason(m)} for m in SL.attendees(p)]
    screened = p.applications.exclude(screening=None).count()
    return render(request, "recruitment/deliberation_print.html", {
        "p": p, "d": d, "form": form, "rows": rows, "lines": d.lines.select_related("application__applicant"),
        "screened": screened, "qualified": len(AS.shortlist(p)), "present": SL.quorum_count(p, d),
        "signers": [r for r in rows if r["m"].role in ("CHAIR", "MEMBER")], "printed_at": timezone.localtime()})


@login_required
def selection_print(request, pk):
    """BDH-ADM-HR-01F07, Appointment Recommendation, with digital stamps (AO recommends, COH approves)."""
    acting = _acting(request)
    s = get_object_or_404(SEL.objects.select_related("posting__request", "application__applicant"), pk=pk)
    _posting(acting, s.posting_id)
    line = RankLine.objects.filter(deliberation__posting=s.posting, application=s.application).first()
    return render(request, "recruitment/selection_print.html", {
        "s": s, "p": s.posting, "line": line, "checks": SL.checklist(s), "stamps": SL.stamps(s),
        "plantilla": SL._is_plantilla(s.posting), "printed_at": timezone.localtime()})


@login_required
def selection_list(request):
    acting = _acting(request)
    if not AP.sees_applicants(acting):
        raise PermissionDenied("This is for HR, the HRMPSB secretariat, the AO and the COH.")
    waiting = SL.waiting_for(acting, request.user)
    rankings = []
    from accounts.models import RoleAssignment as R
    if acting is not None and acting.has_role(R.CHIEF_OF_HOSPITAL):
        rankings = list(D.objects.filter(status=D.SUBMITTED).select_related("posting")
                        .exclude(posting__selections__status__in=SL.LIVE).distinct())
    allsel = SEL.objects.select_related("posting", "application__applicant").order_by("-prepared_at")[:100]
    return render(request, "recruitment/selection_list.html", {
        "waiting": waiting, "rankings": rankings, "all": allsel})
