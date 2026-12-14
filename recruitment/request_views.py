"""Recruitment request screens: list (waiting for me / all), new and edit form, the request page."""

from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from employees.permissions import get_acting_employee
from orgstructure.models import Section

from . import plantilla as P
from . import requests as Q
from .models import PlantillaItem, RecruitmentRequest as RR


def _acting(request):
    acting = get_acting_employee(request.user)
    if acting is None:
        raise PermissionDenied("No employee record.")
    return acting


def _get_visible(acting, pk):
    r = get_object_or_404(RR.objects.select_related("item", "section", "filed_by"), pk=pk)
    if not Q.may_view(acting, r):
        raise Http404
    return r


@login_required
def request_list(request):
    acting = _acting(request)
    if not (Q.sees_all(acting) or Q.may_prepare_any(acting)):
        raise PermissionDenied("Recruitment requests are for HR, section heads, the AO, the COH and the HRMPSB "
                               "secretariat.")
    waiting = Q.waiting_for(acting, request.user)
    tab = request.GET.get("tab") or ("waiting" if waiting else "all")
    qs = RR.objects.filter(Q.visible_q(acting)).select_related("item", "section", "filed_by")
    f = {"status": request.GET.get("status", ""), "track": request.GET.get("track", "")}
    if f["status"] == "open":
        qs = qs.filter(status__in=Q.LIVE)
    elif f["status"] in dict(RR.STATUS_CHOICES):
        qs = qs.filter(status=f["status"])
    if f["track"] in dict(RR.TRACK_CHOICES):
        qs = qs.filter(track=f["track"])
    rows = waiting if tab == "waiting" else list(qs[:300])
    return render(request, "recruitment/request_list.html", {
        "rows": [{"r": r, "stage": Q.stage_text(r)} for r in rows], "tab": tab, "f": f,
        "n_waiting": len(waiting), "statuses": RR.STATUS_CHOICES, "tracks": RR.TRACK_CHOICES,
        "may_plantilla": Q.may_prepare(acting, RR.PLANTILLA), "may_cosp": Q.may_prepare(acting, RR.COSP)})


def _form_data(request, track):
    data = dict(request.POST.items())
    if track == RR.PLANTILLA:
        pk = request.POST.get("item")
        data["item"] = PlantillaItem.objects.filter(pk=pk).first() if (pk or "").isdigit() else None
    else:
        pk = request.POST.get("section")
        data["section"] = Section.objects.filter(pk=pk).first() if (pk or "").isdigit() else None
    return data


def _render_form(request, acting, track, r=None, values=None):
    items = []
    if track == RR.PLANTILLA:
        open_req = Q.open_request_by_item()
        items = [i for i in P.vacant_items() if i.pk not in open_req or (r and r.item_id == i.pk)]
        if r and r.item and r.item not in items:
            items.insert(0, r.item)
    return render(request, "recruitment/request_form.html", {
        "track": track, "r": r, "v": values or {}, "items": items, "sections": Q.cosp_sections(acting),
        "funding_choices": RR.FUNDING_CHOICES, "track_label": dict(RR.TRACK_CHOICES)[track],
        "route_text": Q.route_text(track)})


@login_required
def request_new(request):
    acting = _acting(request)
    track = request.POST.get("track") or request.GET.get("track") or RR.PLANTILLA
    if track not in dict(RR.TRACK_CHOICES):
        raise Http404
    if not Q.may_prepare(acting, track):
        raise PermissionDenied("Plantilla requests are prepared by HR; COSP requests by the section head.")
    if request.method == "POST":
        try:
            r = Q.file_request(acting, request.user, track, _form_data(request, track))
            messages.success(request, f"Request {r.reference} filed. {Q.stage_text(r)}.")
            return redirect("recruitment:request", pk=r.pk)
        except ValidationError as exc:
            for m in exc.messages:
                messages.error(request, m)
        return _render_form(request, acting, track, values=request.POST)
    values = {}
    if request.GET.get("item", "").isdigit():
        values["item"] = request.GET["item"]
    return _render_form(request, acting, track, values=values)


@login_required
def request_edit(request, pk):
    acting = _acting(request)
    r = _get_visible(acting, pk)
    if not Q.may_edit(acting, r):
        raise PermissionDenied("Only the filer edits a request, before anyone acts or after it is returned.")
    if request.method == "POST":
        try:
            Q.edit_request(acting, request.user, r, _form_data(request, r.track))
            messages.success(request, "Saved." if r.status == RR.SUBMITTED else "Resubmitted.")
            return redirect("recruitment:request", pk=r.pk)
        except ValidationError as exc:
            for m in exc.messages:
                messages.error(request, m)
        return _render_form(request, acting, r.track, r=r, values=request.POST)
    values = {"item": str(r.item_id or ""), "section": str(r.section_id or ""), "position_title": r.position_title,
              "workers_needed": r.workers_needed, "funding": r.funding, "duration_months": r.duration_months or "",
              "duties": r.duties, "justification": r.justification}
    return _render_form(request, acting, r.track, r=r, values=values)


@login_required
def request_detail(request, pk):
    acting = _acting(request)
    r = _get_visible(acting, pk)
    step = Q.next_step(r)
    return render(request, "recruitment/request_detail.html", {
        "r": r, "stage": Q.stage_text(r), "step": step, "step_word": Q.ROLE_WORD[step[1]] if step else "",
        "may_act": Q.may_act(acting, request.user, r), "may_capitol": Q.may_record_capitol(acting, r),
        "may_edit": Q.may_edit(acting, r), "may_cancel": Q.may_cancel(acting, r),
        "actions": r.actions.select_related("acted_by__employee"), "route_text": Q.route_text(r.track),
        "is_final": r.status == Q.FINAL[r.track]})


def _date(raw):
    try:
        return date.fromisoformat(raw) if raw else None
    except ValueError:
        return None


@login_required
@require_POST
def request_act(request, pk):
    acting = _acting(request)
    r = _get_visible(acting, pk)
    what = request.POST.get("what", "")
    try:
        if what in ("endorse", "recommend", "approve", "return", "reject"):
            Q.act(acting, request.user, r, what, request.POST.get("remark"))
        elif what in ("forward", "capitol_approve", "capitol_return", "capitol_reject"):
            Q.record_capitol(acting, request.user, r, what, _date(request.POST.get("on_date")),
                             request.POST.get("reference"), request.POST.get("remark"))
        elif what == "cancel":
            Q.cancel(acting, request.user, r, request.POST.get("remark"))
        else:
            raise ValidationError("Unknown action.")
        messages.success(request, "Done.")
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    return redirect("recruitment:request", pk=r.pk)
