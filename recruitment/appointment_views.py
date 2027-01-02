"""Screens for Recruitment Phase 5: the appointment and handover of a new hire (CLAUDE.md §29E)."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import applications as AP
from . import appointment as AM
from . import formspec as FS
from .models import Appointment, ORIENTATION_PARTS, Selection as SEL
from .posting_views import _acting


def _selection(acting, pk):
    if not AP.sees_applicants(acting):
        raise PermissionDenied("This is for HR, the HRMPSB secretariat, the AO and the COH.")
    s = get_object_or_404(SEL.objects.select_related("posting__request", "posting__section",
                                                     "application__applicant"), pk=pk)
    if not AM.is_final(s):
        raise Http404
    return s


@login_required
def appointment(request, pk):
    acting = _acting(request)
    s = _selection(acting, pk)
    a = getattr(s, "appointment", None)
    ctx = {"s": s, "sel": s, "p": s.posting, "a": a, "plantilla": AM.plantilla(s), "today": timezone.localdate(),
           "may_record": AM.may_record(acting, s) and not (a and a.handed_off_on),
           "may_emp": AM.may_manage_employee(acting, s), "choices": AM.REQ_CHOICES}
    if a:
        ctx.update({
            "reqs": AM.requirement_rows(a), "pending": AM.pending(a), "notice": AM.requirements_text(a),
            "parts": AM.orientation_rows(a), "completed_on": AM.completed_on(a), "checks": AM.handoff_checks(a),
            "status": AM.status_text(a),
            "actions": a.actions.select_related("acted_by"),
            "dups": AM.duplicates(a) if ctx["may_emp"] and not a.employee_id else []})
    done = {"appointment": a is not None,
            "requirements": bool(a) and not AM.pending(a),
            "employee": bool(a and a.employee_id),
            "orientation": bool(a and a.acknowledged_on and a.confirmed_on),
            "handover": bool(a and a.handed_off_on)}
    fk = FS.context(s, a, done, request.GET.get("step", ""))
    if fk is not None:       # the form layout used across Kaagapay (owner 2027-01-02); off = the old page
        ctx.update(fk)
        return render(request, "recruitment/appointment_fk.html", ctx)
    return render(request, "recruitment/appointment.html", ctx)


# Which step the page opens on after an action: the next step when it worked, the same step when it was refused.
_STEP = {"record": "appointment", "requirements": "requirements", "create_employee": "employee",
         "link_employee": "employee", "orientation": "orientation", "handoff": "handover", "reopen": "handover"}
_NEXT = {"record": "requirements", "requirements": "employee", "create_employee": "orientation",
         "link_employee": "orientation", "orientation": "handover", "handoff": "handover", "reopen": "handover"}


@login_required
@require_POST
def appointment_act(request, pk):
    acting = _acting(request)
    s = _selection(acting, pk)
    a = getattr(s, "appointment", None)
    what = request.POST.get("what", "")
    step = _NEXT.get(what, "")
    try:
        if what == "record":
            AM.record(acting, request.user, s, request.POST)
            messages.success(request, "Appointment saved.")
        elif a is None:
            raise ValidationError("Record the appointment first.")
        elif what == "requirements":
            AM.set_requirements(acting, request.user, a, request.POST)
            messages.success(request, "Requirements saved.")
        elif what == "create_employee":
            e = AM.create_employee(acting, request.user, a, request.POST)
            messages.success(request, f"Employee record {e.employee_id} created. The System Administrator makes "
                                      "the login account.")
        elif what == "link_employee":
            e = AM.link_employee(acting, request.user, a, request.POST.get("employee"))
            messages.success(request, f"Linked to employee record {e.employee_id}.")
        elif what == "orientation":
            AM.set_orientation(acting, request.user, a, request.POST)
            messages.success(request, "Orientation saved.")
        elif what == "handoff":
            AM.handoff(acting, request.user, a)
            messages.success(request, "Marked as handed over.")
        elif what == "reopen":
            AM.reopen(acting, request.user, a, request.POST.get("reason", ""))
            messages.success(request, "Handover undone.")
        else:
            raise ValidationError("Unknown action.")
    except ValidationError as exc:
        for msg in exc.messages:
            messages.error(request, msg)
        step = _STEP.get(what, "")
    url = reverse("recruitment:appointment", kwargs={"pk": s.pk})
    return redirect(f"{url}?step={step}" if step else url)


@login_required
def f18_print(request, pk):
    """BDH-ADM-HR-01F18, Employee Orientation and Acknowledgement, filled in; signatures stay on paper."""
    acting = _acting(request)
    s = _selection(acting, pk)
    a = getattr(s, "appointment", None)
    if a is None:
        raise Http404
    returning = bool(a.employee_linked)
    return render(request, "recruitment/f18_print.html", {
        "s": s, "p": s.posting, "a": a, "parts": AM.orientation_rows(a), "completed_on": AM.completed_on(a),
        "returning": returning, "plantilla": AM.plantilla(s), "printed_at": timezone.localtime()})


@login_required
def appointment_list(request):
    acting = _acting(request)
    if not AP.sees_applicants(acting):
        raise PermissionDenied("This is for HR, the HRMPSB secretariat, the AO and the COH.")
    finals = [s for s in SEL.objects.filter(status__in=(SEL.APPROVED, SEL.APPOINTED))
              .select_related("posting__request", "application__applicant").order_by("-prepared_at")
              if AM.is_final(s)]
    rows = []
    for s in finals[:200]:
        a = getattr(s, "appointment", None)
        rows.append((s, a, AM.status_text(a) if a else "Waiting: appointment details"))
    return render(request, "recruitment/appointment_list.html", {"rows": rows})
