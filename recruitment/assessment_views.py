"""Assessment screens (Phase 4 part 1): the posting's assessment page, encoding one paper F05, printable F04."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from employees.headcount import current_staff

from . import applications as AP
from . import assessment as AS
from .models import Application as A, PanelMember as PM, PanelRating as PR, VacancyPosting as VP
from .posting_views import _acting


def _posting(acting, pk):
    if not AP.sees_applicants(acting):
        raise PermissionDenied("The assessment is for HR, the HRMPSB secretariat, the AO and the COH.")
    p = get_object_or_404(VP, pk=pk)
    if p.status != VP.APPROVED:
        raise Http404
    return p


@login_required
def assessment(request, pk):
    acting = _acting(request)
    p = _posting(acting, pk)
    raters, rows = AS.board(p)
    panel = list(p.panel.select_related("declared_by__employee").prefetch_related("recusals__application"))
    may = AS.may_manage(acting)
    return render(request, "recruitment/assessment.html", {
        "p": p, "panel": panel, "raters": raters, "rows": rows, "may": may,
        "criteria": AS.criteria_for(p), "types": VP.TYPE_CHOICES, "roles": PM.ROLE_CHOICES,
        "type_locked": AS.has_ratings(p), "apps": list(p.applications.order_by("control_no")),
        "employees": current_staff().order_by("surname", "first_name") if may else [],
        "today": timezone.localdate()})


@login_required
@require_POST
def assessment_act(request, pk):
    acting = _acting(request)
    p = _posting(acting, pk)
    what = request.POST.get("what", "")
    try:
        if what == "type":
            AS.set_type(acting, request.user, p, request.POST.get("assessment_type", ""))
        elif what == "add":
            AS.add_member(acting, request.user, p, request.POST)
        elif what in ("remove", "declare"):
            m = get_object_or_404(PM, pk=request.POST.get("member") or 0, posting=p)
            if what == "remove":
                AS.remove_member(acting, request.user, m)
            else:
                data = dict(request.POST.items())
                for k in ("rec_app", "rec_nature", "rec_degree"):
                    data[k] = request.POST.getlist(k)
                AS.declare(acting, request.user, m, data)
        elif what == "schedule":
            app = get_object_or_404(A, pk=request.POST.get("application") or 0, posting=p)
            AS.schedule(acting, request.user, app, request.POST)
        else:
            raise ValidationError("Unknown action.")
        messages.success(request, "Saved.")
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    return redirect("recruitment:assessment", pk=p.pk)


@login_required
def rate(request, pk, member):
    """Encode (or correct) one panel member's paper F05 for one application."""
    acting = _acting(request)
    app = get_object_or_404(A.objects.select_related("posting", "applicant"), pk=pk)
    p = _posting(acting, app.posting_id)
    m = get_object_or_404(PM, pk=member, posting=p)
    if not AS.may_manage(acting):
        raise PermissionDenied("HR or the HRMPSB secretariat encodes the rating sheets.")
    r = PR.objects.filter(application=app, member=m).first()
    values = {}
    if request.method == "POST":
        try:
            if r is None:
                AS.encode(acting, request.user, app, m, request.POST)
                messages.success(request, f"{m.name}'s sheet for {app.control_no} is saved and locked.")
            else:
                AS.correct(acting, request.user, r, request.POST)
                messages.success(request, "Correction saved.")
            return redirect("recruitment:assessment", pk=p.pk)
        except ValidationError as exc:
            for msg in exc.messages:
                messages.error(request, msg)
            values = request.POST
    elif r is not None:
        values = {f"c{i}": str(s) for i, s in enumerate(r.scores, start=1)}
        values.update(remarks=r.remarks, rated_on=r.rated_on.isoformat() if r.rated_on else "")
    crit = [(i, label, str(values.get(f"c{i}", ""))) for i, label in enumerate(AS.criteria_for(p), start=1)]
    return render(request, "recruitment/rate.html", {
        "app": app, "p": p, "m": m, "r": r, "crit": crit, "v": values, "raw": AS.fmt(r.raw) if r else None,
        "today": timezone.localdate(), "own_encode": r is not None and r.encoded_by_id == request.user.pk})


@login_required
def shortlist_print(request, pk):
    """BDH-ADM-HR-01F04, Applicant Shortlist and panel interview schedule, from the screening on file."""
    acting = _acting(request)
    p = _posting(acting, pk)
    yes = lambda v: "C" if v == "Y" else "NC"  # noqa: E731
    rows = []
    for a in AS.shortlist(p):
        s = a.screening
        rows.append({"app": a, "edu": yes(s.education), "trn": yes(s.training), "exp": yes(s.experience),
                     "elig": yes(s.eligibility), "docs": "C" if a.status == A.COMPLETE else "NC",
                     "interview": getattr(a, "interview", None)})
    panel = [m for m in p.panel.all() if m.rates]
    panel.sort(key=lambda m: (m.role != PM.CHAIR, m.name))
    return render(request, "recruitment/shortlist_print.html", {
        "p": p, "rows": rows, "panel": panel, "printed_at": timezone.localtime()})
