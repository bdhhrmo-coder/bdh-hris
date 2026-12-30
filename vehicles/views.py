from datetime import datetime, timedelta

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

from . import access, f06, services
from .availability import in_use_required
from .forms import AmbulanceForm, DowntimeForm, DriverForm, ReturnForm, VehicleForm, VehicleRequestForm
from .models import Driver, SettingChange, Vehicle, VehicleDowntime, VehicleRequest as V

DT_FMT = "%Y-%m-%dT%H:%M"


def _acting(request):
    return get_acting_employee(request.user)


def _rel(qs):
    return qs.select_related("employee", "section", "unit", "vehicle", "driver", "official_request",
                             "official_batch")


def _vr_for(request, pk):
    vr = get_object_or_404(_rel(V.objects.all()), pk=pk)
    if not access.can_view(_acting(request), vr):
        raise Http404
    return vr


# -- what waits for whom (menu counts) ----------------------------------------------------------------------------

def approvals_for(acting):
    if acting is None:
        return {"note": [], "approve": []}
    note, approve = [], []
    for vr in _rel(V.objects.filter(status__in=V.APPROVAL_STATUSES)).order_by("depart_at"):
        if access.may_endorse(acting, vr):
            note.append(vr)
        elif access.may_approve(acting, vr):
            approve.append(vr)
    return {"note": note, "approve": approve}


def approvals_count(acting):
    a = approvals_for(acting)
    return len(a["note"]) + len(a["approve"])


def to_assign(acting):
    if not access.may_dispatch(acting):
        return []
    return [vr for vr in _rel(V.objects.filter(status=V.APPROVED)).order_by("depart_at")
            if vr.employee_id != acting.pk]


def dispatch_count(acting):
    """For the Dispatcher only (the AO sees the board but is not counted, to keep the AO's counts to approvals)."""
    if not access.is_dispatcher(acting):
        return 0
    return len(to_assign(acting))


# -- requester -------------------------------------------------------------------------------------------------

@login_required
@in_use_required
def my_list(request):
    acting = _acting(request)
    if acting is None:
        raise PermissionDenied
    services.sync_with_parents()
    mine = _rel(V.objects.filter(employee=acting, kind=Vehicle.SERVICE))[:200]
    driving = _rel(V.objects.filter(driver=acting, status__in=V.BOOKED_STATUSES)).order_by("depart_at")
    return render(request, "vehicles/my_list.html", {"rows": mine, "driving": driving})


def _form_page(request, form, vr=None):
    ctx = {"form": form, "vr": vr, "has_parents": bool(form.parents)}
    from formkit.spec import enabled
    if not enabled("vehicle"):
        return render(request, "vehicles/form.html", ctx)
    # Kaagapay form framework (one column): same form and POST, new layout only.
    from dataclasses import replace

    from django.urls import reverse
    from django.utils.html import format_html

    from accounts.templatetags.badges import stage_badge
    from formkit.spec import formkit_context

    from .formspec import VEHICLE_SPEC
    back = reverse("vehicles:mine")
    crumbs = (("My Vehicle Requests", back), ((f"Correct {vr.reference}" if vr else "New Vehicle Request"), None))
    status = stage_badge(vr) if vr else format_html('<span class="badge fk-badge-new">New, not yet filed</span>')
    ctx.update(formkit_context(replace(VEHICLE_SPEC, breadcrumb=crumbs), form, status_html=status, cancel_url=back))
    return render(request, "vehicles/form_fk.html", ctx)


@login_required
@in_use_required
def new(request):
    acting = _acting(request)
    if acting is None:
        raise PermissionDenied
    initial = {"parent": request.GET.get("for", "")}
    form = VehicleRequestForm(request.POST or None, employee=acting, initial=initial)
    if request.method == "POST" and form.is_valid():
        vr = services.file_request(acting, request.user, form.request_fields())
        messages.success(request, f"{vr.reference} filed.")
        return redirect("vehicles:detail", vr.pk)
    return _form_page(request, form)


@login_required
@in_use_required
@one_at_a_time(V)
def edit(request, pk):
    acting = _acting(request)
    vr = _vr_for(request, pk)
    if vr.status != V.RETURNED or vr.employee_id != getattr(acting, "pk", None):
        raise PermissionDenied
    form = VehicleRequestForm(request.POST or None, employee=acting, initial=VehicleRequestForm.initial_from(vr))
    if request.method == "POST" and form.is_valid():
        services.resubmit(vr, acting, request.user, form.request_fields())
        messages.success(request, f"{vr.reference} resubmitted.")
        return redirect("vehicles:detail", vr.pk)
    return _form_page(request, form, vr)


# -- one request -------------------------------------------------------------------------------------------------

@login_required
def detail(request, pk):
    acting = _acting(request)
    vr = _vr_for(request, pk)
    f = {
        "endorse": access.may_endorse(acting, vr),
        "approve": access.may_approve(acting, vr),
        "return": services.may_return(acting, vr),
        "cancel": services.may_cancel(acting, vr),
        "assign": access.may_dispatch(acting, vr) and vr.status in (V.APPROVED, V.ASSIGNED),
        "depart": access.may_record_trip(acting, vr) and vr.status == V.ASSIGNED,
        "complete": access.may_record_trip(acting, vr) and vr.status == V.OUT,
        "edit": vr.status == V.RETURNED and vr.employee_id == getattr(acting, "pk", None),
        "ao_note": access.may_note_ambulance(acting, vr),
    }
    f["any"] = any(f.values())
    ctx = {"vr": vr, "f": f, "history": list(vr.actions.select_related("acted_by__employee")),
           "passengers": list(vr.passengers.order_by("surname", "first_name")),
           "before_governor": services.before_governor(vr), "now": timezone.localtime().strftime(DT_FMT),
           "slip": f06.printable(vr)}
    if vr.parent is not None:
        ctx["parent_label"] = services.parent_label(vr.parent)
        ctx["parent_status"] = vr.parent.get_status_display()
    if f["assign"]:
        ctx["vehicle_opts"], ctx["driver_opts"] = services.assignment_options(vr)
    if f["complete"]:
        ctx["return_form"] = ReturnForm(initial={"actual_back": timezone.localtime().strftime(DT_FMT)})
    return render(request, "vehicles/detail.html", ctx)


@login_required
def slip(request, pk):
    """Vehicle Request and Dispatch Slip, BDH-ADM-GS-01F06 Rev 0 (fix-r5 item 7; replaces the HTML trip slip).
    Anyone who may open the trip may print it, from approval onward (owner decision 7-3 = B)."""
    from django.http import HttpResponse

    vr = _vr_for(request, pk)
    if not f06.printable(vr):
        raise Http404
    try:
        pdf = f06.render_pdf(vr)
    except RuntimeError as exc:
        import logging

        logging.getLogger(__name__).error("F06 PDF conversion failed: %s", exc)
        messages.error(request, "The slip could not be generated right now. Please contact your System "
                                "Administrator (the server's PDF converter may not be working).")
        return redirect("vehicles:detail", pk=vr.pk)
    response = HttpResponse(pdf, content_type="application/pdf")
    response["Content-Disposition"] = f'inline; filename="{branding.file_prefix()}_01F06_{vr.reference}.pdf"'
    return response


def _dt(raw):
    try:
        return timezone.make_aware(datetime.strptime(raw, DT_FMT), timezone.get_current_timezone())
    except (TypeError, ValueError):
        return None


def _int(raw):
    raw = (raw or "").strip()
    return int(raw) if raw.isdigit() else None


def _board_row(request, vr, action, error=""):
    """fix-r5 item 3: after an action from a board row, send back that row only (updated, or a short message
    when it has left this person's list). The action itself ran through the code below, as on the detail page."""
    from accounts.board_actions import done_message
    from accounts.templatetags.boards import board_actions_for

    vr = _rel(V.objects.filter(pk=vr.pk)).get()
    board = request.POST.get("board", "")
    ctx = {"v": vr, "act_board": board}
    if error:
        ctx["board_error"] = error
    else:
        ctx["board_msg"] = done_message(action, vr.reference)
        ctx["gone"] = not board_actions_for(request, vr)["acts"]
    return render(request, "vehicles/_row.html", ctx)


@login_required
@require_POST
@one_at_a_time(V)
def act(request, pk):
    acting = _acting(request)
    vr = _vr_for(request, pk)
    p = request.POST
    action = p.get("action", "")
    u = request.user
    from_board = bool(p.get("board")) and request.headers.get("HX-Request") == "true" \
        and action in ("endorse", "approve", "return", "reject")
    try:
        if action == "endorse":
            services.endorse(vr, acting, u, p.get("notes", ""))
        elif action == "approve":
            services.approve(vr, acting, u, p.get("notes", ""))
        elif action == "return":
            services.return_request(vr, acting, u, p.get("notes", ""))
        elif action == "reject":
            services.reject(vr, acting, u, p.get("notes", ""))
        elif action == "cancel":
            services.cancel(vr, acting, u, p.get("notes", ""))
        elif action == "assign":
            vehicle = Vehicle.objects.filter(pk=_int(p.get("vehicle")) or 0).first()
            driver = Employee.objects.filter(pk=_int(p.get("driver")) or 0).first()
            if vehicle is None or driver is None:
                raise ValidationError("Choose a vehicle and a driver.")
            warning = services.assign(vr, acting, u, vehicle, driver, p.get("override_reason", ""),
                                      p.get("change_reason", ""))
            if warning:
                messages.warning(request, "Assigned. Please check: " + warning)
                return redirect("vehicles:detail", vr.pk)
        elif action == "not_served":
            services.not_served(vr, acting, u, p.get("notes", ""))
        elif action == "depart":
            services.depart(vr, acting, u, _dt(p.get("actual_out")), _int(p.get("odometer_out")))
        elif action == "complete":
            form = ReturnForm(p)
            if not form.is_valid():
                raise ValidationError("; ".join(f"{form.fields[k].label or k}: {' '.join(v)}"
                                                for k, v in form.errors.items()))
            services.complete(vr, acting, u, form.cleaned_data)
            if vr.after_hours:
                messages.warning(request, f"Trip recorded. Marked \"After hours\" ({vr.after_hours_note}) for "
                                          "HR's review. No OT or CTO is created.")
                return redirect("vehicles:detail", vr.pk)
        else:
            raise PermissionDenied
    except ValidationError as e:
        if from_board:
            return _board_row(request, vr, action, " ".join(e.messages) + " Nothing was changed.")
        messages.error(request, " ".join(e.messages))
    except PermissionDenied:
        if from_board:
            return _board_row(request, vr, action, "You cannot do that on this vehicle request now. Nothing was changed.")
        messages.error(request, "You cannot do that on this vehicle request now. Nothing was changed.")
    else:
        if from_board:
            return _board_row(request, vr, action)
        messages.success(request, "Saved.")
        nxt = p.get("next", "")
        if nxt.startswith("/vehicles/") and "//" not in nxt:  # e.g. back to the Ambulance Log after a return
            return redirect(nxt)
    return redirect("vehicles:detail", vr.pk)


# -- approvals, board, trip list -----------------------------------------------------------------------------------

@login_required
@in_use_required
def approvals(request):
    return render(request, "vehicles/approvals.html", approvals_for(_acting(request)))


@login_required
@in_use_required
def board(request):
    acting = _acting(request)
    if not (access.may_dispatch(acting) or access.is_dispatcher(acting, viewing=True)
            or access.is_ao_or_coh(acting)):
        raise PermissionDenied
    services.sync_with_parents()
    today = timezone.localdate()
    booked = _rel(V.objects.filter(status__in=V.BOOKED_STATUSES)).order_by("depart_at")
    down = [d for d in VehicleDowntime.objects.select_related("vehicle") if d.covers(today, today)]
    recent = _rel(V.objects.filter(status=V.COMPLETED, actual_back__gte=timezone.now() - timedelta(days=7))
                  ).order_by("-actual_back")
    return render(request, "vehicles/board.html", {
        "assign": to_assign(acting) if access.may_dispatch(acting) else
        list(_rel(V.objects.filter(status=V.APPROVED)).order_by("depart_at")),
        "assigned": [v for v in booked if v.status == V.ASSIGNED], "out": [v for v in booked if v.status == V.OUT],
        "down": down, "recent": recent, "can_dispatch": access.may_dispatch(acting)})


@login_required
@in_use_required
def trips(request):
    """All trips of a month; HR filters "After hours" for OT/CTO review (decision 3)."""
    acting = _acting(request)
    if not access.may_see_trip_list(acting):
        raise PermissionDenied
    try:
        month = datetime.strptime(request.GET.get("month", ""), "%Y-%m").date()
    except ValueError:
        month = timezone.localdate().replace(day=1)
    nxt = (month + timedelta(days=32)).replace(day=1)
    tz = timezone.get_current_timezone()
    qs = _rel(V.objects.filter(depart_at__gte=timezone.make_aware(datetime.combine(month, datetime.min.time()), tz),
                               depart_at__lt=timezone.make_aware(datetime.combine(nxt, datetime.min.time()), tz)))
    after = request.GET.get("after_hours") == "1"
    if after:
        qs = qs.filter(after_hours=True)
    vehicle = _int(request.GET.get("vehicle"))
    if vehicle:
        qs = qs.filter(vehicle_id=vehicle)
    rows = list(qs.order_by("depart_at"))
    done = [r for r in rows if r.status == V.COMPLETED]
    return render(request, "vehicles/trips.html", {
        "rows": rows, "month": month, "prev": (month - timedelta(days=1)).replace(day=1), "next": nxt,
        "after": after, "vehicle": vehicle, "vehicles": Vehicle.objects.all(),
        "summary": {"trips": len(done), "km": sum(r.km or 0 for r in done),
                    "after_hours": sum(1 for r in done if r.after_hours),
                    "incidents": sum(1 for r in done if r.incident and r.incident != V.NONE)}})


@login_required
@in_use_required
def report(request):
    """Vehicle report (step veh-3): a month, a quarter or a year; the same figures on screen, in the PDF and
    in Excel (report.build). The Trip List people only (they already see every trip)."""
    from datetime import date

    from . import report as rep

    if not access.may_see_trip_list(_acting(request)):
        raise PermissionDenied
    services.sync_with_parents()
    today = timezone.localdate()
    kind = request.GET.get("kind") if request.GET.get("kind") in dict(rep.KINDS) else rep.MONTH
    default_n = {rep.MONTH: today.month, rep.QUARTER: (today.month - 1) // 3 + 1, rep.YEAR: 1}[kind]
    top = {rep.MONTH: 12, rep.QUARTER: 4, rep.YEAR: 1}[kind]
    try:
        year = int(request.GET.get("year") or today.year)
        n = int(request.GET.get("n") or default_n)
        assert 1 <= n <= top and 2026 <= year <= 2100
    except (ValueError, AssertionError):
        year, n = today.year, default_n
    d = rep.build(kind, year, n)
    fmt = request.GET.get("format")
    if fmt in ("xlsx", "pdf"):
        try:
            return rep.export(d, fmt)
        except RuntimeError as exc:
            import logging

            logging.getLogger(__name__).error("Vehicle report PDF failed: %s", exc)
            messages.error(request, "The PDF could not be made right now. Please contact your System "
                                    "Administrator (the server's PDF converter may not be working). "
                                    "The Excel file still works.")
            return redirect(f"{request.path}?kind={kind}&year={year}&n={n}")
    return render(request, "vehicles/report.html", {
        "d": d, "kind": kind, "kinds": rep.KINDS, "year": year, "n": n, "charts": rep.screen_charts(d),
        "notes": rep.NOTES, "months": [(m, date(2000, m, 1).strftime("%B")) for m in range(1, 13)],
        "quarters": [(q, f"Q{q}") for q in range(1, 5)], "years": range(2026, today.year + 2)})


# -- Vehicles and Drivers (open before the start date, so set-up can start) --------------------------------------

def _change(user, what, detail):
    SettingChange.objects.create(what=what[:120], detail=detail[:255], changed_by=user)


def _setup_fk(vform, dform):
    """Kaagapay form framework (key "vehicle_setup"): the two add forms in the shared look; same fields and POST."""
    from formkit.spec import embedded

    from .formspec import DOWNTIME_SPEC, VEHICLE_ADD_SPEC
    v, d = embedded("vehicle_setup", VEHICLE_ADD_SPEC, vform), embedded("vehicle_setup", DOWNTIME_SPEC, dform)
    return {"fk_vehicle": v, "fk_downtime": d} if v else {}


@login_required
def settings_page(request):
    acting = _acting(request)
    if not access.may_keep_vehicles(acting):
        raise PermissionDenied
    vform, dform, drform = VehicleForm(prefix="v"), DowntimeForm(prefix="d"), DriverForm(prefix="r")
    if request.method == "POST":
        what = request.POST.get("what")
        u = request.user
        if what == "vehicle":
            inst = None
            vform = VehicleForm(request.POST, prefix="v")
            if vform.is_valid():
                v = vform.save()
                _change(u, f"Vehicle: {v}", ("changed" if inst else "added") +
                        f"; {v.get_kind_display()}, active {v.active}")
                messages.success(request, f"{v} saved.")
                return redirect("vehicles:settings")
        elif what == "downtime":
            dform = DowntimeForm(request.POST, prefix="d")
            if dform.is_valid():
                d = dform.save(commit=False)
                d.created_by = u
                d.save()
                _change(u, f"Out of service: {d.vehicle}", f"{d}: {d.reason}" +
                        (f" (JO {d.job_order_ref})" if d.job_order_ref else ""))
                clashes = V.objects.filter(vehicle=d.vehicle, status__in=V.BOOKED_STATUSES)
                clashes = [vr for vr in clashes if d.covers(timezone.localtime(vr.depart_at).date(),
                                                            timezone.localtime(vr.return_by).date())]
                if clashes:
                    messages.warning(request, "Already assigned to this vehicle in that period: " +
                                     ", ".join(vr.reference for vr in clashes) + ". Change their vehicle.")
                else:
                    messages.success(request, "Out-of-service period saved.")
                return redirect("vehicles:settings")
        elif what == "toggle_vehicle":
            v = get_object_or_404(Vehicle, pk=_int(request.POST.get("pk")) or 0)
            v.active = not v.active
            v.save()
            _change(u, f"Vehicle: {v}", "switched on" if v.active else "switched off")
            messages.success(request, f"{v} switched {'on' if v.active else 'off'}.")
            return redirect("vehicles:settings")
        elif what == "end_downtime":
            d = get_object_or_404(VehicleDowntime, pk=_int(request.POST.get("pk")) or 0)
            yesterday = timezone.localdate() - timedelta(days=1)
            if d.start_date <= yesterday:
                d.end_date = yesterday
                d.save()
                _change(u, f"Out of service: {d.vehicle}", f"back in service today; now {d}")
            else:  # not yet started (or started today): called off
                _change(u, f"Out of service: {d.vehicle}", f"called off: {d} ({d.reason})")
                d.delete()
            messages.success(request, f"{d.vehicle.name} is in service.")
            return redirect("vehicles:settings")
        elif what == "driver":
            drform = DriverForm(request.POST, prefix="r")
            if drform.is_valid():
                emp = drform.cleaned_data["employee"]
                line, _ = Driver.objects.get_or_create(employee=emp)
                line.active = True
                line.save()
                _change(u, f"Driver list: {emp.full_name}", "added")
                messages.success(request, f"{emp.full_name} added to the Driver list.")
                return redirect("vehicles:settings")
        elif what == "remove_driver":
            line = get_object_or_404(Driver, pk=_int(request.POST.get("pk")) or 0)
            line.active = False
            line.save()
            _change(u, f"Driver list: {line.employee.full_name}", "removed")
            messages.success(request, f"{line.employee.full_name} removed from the Driver list.")
            return redirect("vehicles:settings")
    today = timezone.localdate()
    downtimes = VehicleDowntime.objects.select_related("vehicle").filter(
        end_date__isnull=True) | VehicleDowntime.objects.select_related("vehicle").filter(end_date__gte=today)
    return render(request, "vehicles/settings.html", {
        "vehicles": Vehicle.objects.all(), "downtimes": downtimes.order_by("start_date"),
        "drivers": Driver.objects.filter(active=True).select_related("employee"),
        "vform": vform, "dform": dform, "drform": drform, "today": today, **_setup_fk(vform, dform),
        "changes": SettingChange.objects.select_related("changed_by")[:15]})


# -- ambulance trip log (step veh-2) --------------------------------------------------------------------------------

def ambulance_note_count(acting):
    """"Ambulance trips to note" (the AO)."""
    return len(services.ambulance_to_note(acting))


def _month(request):
    try:
        return datetime.strptime(request.GET.get("month", ""), "%Y-%m").date()
    except ValueError:
        return timezone.localdate().replace(day=1)


@login_required
@in_use_required
def ambulance(request):
    acting = _acting(request)
    all_trips = access.may_see_trip_list(acting)
    may_record = access.may_record_ambulance(acting)
    may_note = access.may_note_ambulance(acting)
    if not (all_trips or may_record or may_note):
        raise PermissionDenied
    month = _month(request)
    nxt = (month + timedelta(days=32)).replace(day=1)
    tz = timezone.get_current_timezone()
    start = timezone.make_aware(datetime.combine(month, datetime.min.time()), tz)
    end = timezone.make_aware(datetime.combine(nxt, datetime.min.time()), tz)
    visible = _rel(V.objects.filter(kind=Vehicle.AMBULANCE))
    if not all_trips:
        from django.db.models import Q

        visible = visible.filter(Q(unit__in=access.ambulance_units(acting)) | Q(employee=acting) | Q(driver=acting))
    rows = list(visible.filter(depart_at__gte=start, depart_at__lt=end).order_by("-depart_at"))
    active = list(visible.filter(status=V.OUT).order_by("actual_out"))  # on the trip now, any month
    for v in active:
        v.can_return = access.may_record_trip(acting, v)
    done = [r for r in rows if r.status == V.COMPLETED]
    resp = [r.response_minutes for r in done if r.response_minutes is not None]
    return render(request, "vehicles/ambulance.html", {
        "rows": rows, "active": active, "month": month, "prev": (month - timedelta(days=1)).replace(day=1),
        "next": nxt, "may_record": may_record, "may_note": may_note, "incident_choices": V.INCIDENT_CHOICES,
        "now": timezone.localtime().strftime(DT_FMT),
        "to_note": services.ambulance_to_note(acting) if may_note else [],
        "summary": {"trips": len(done), "not_available": sum(1 for r in rows if r.status == V.NOT_SERVED),
                    "km": sum(r.km or 0 for r in done), "out": sum(1 for r in rows if r.status == V.OUT),
                    "median_response": sorted(resp)[len(resp) // 2] if resp else None}})


@login_required
@in_use_required
def ambulance_new(request):
    acting = _acting(request)
    if not access.may_record_ambulance(acting):
        raise PermissionDenied
    now = timezone.localtime().strftime(DT_FMT)
    form = AmbulanceForm(request.POST or None, employee=acting, initial={"received_at": now, "actual_out": now})
    if request.method == "POST" and form.is_valid():
        try:
            vr, warnings = services.record_ambulance(acting, request.user, form.cleaned_data)
        except ValidationError as e:
            form.add_error(None, " ".join(e.messages))
        else:
            for w in warnings:
                messages.warning(request, w)
            if vr.after_hours:
                messages.warning(request, f"Marked \"After hours\" ({vr.after_hours_note}) for HR's review. No OT "
                                          "or CTO is created.")
            messages.success(request, f"{vr.reference} recorded." + (" Record the return when the ambulance is "
                                                                     "back." if vr.status == V.OUT else ""))
            return redirect("vehicles:detail", vr.pk)
    from formkit.spec import enabled
    if not enabled("ambulance"):
        return render(request, "vehicles/ambulance_form.html", {"form": form})
    # Kaagapay form framework (one column, owner exception 2026-12-13): same form and POST, new layout only.
    from dataclasses import replace

    from django.urls import reverse
    from django.utils.html import format_html

    from formkit.spec import formkit_context

    from .formspec import AMBULANCE_ROUTE, AMBULANCE_SPEC
    back = reverse("vehicles:ambulance")
    spec = replace(AMBULANCE_SPEC, breadcrumb=(("Ambulance Log", back), ("Record Ambulance Trip", None)))
    ctx = {"form": form}
    ctx.update(formkit_context(spec, form, status_html=format_html('<span class="badge fk-badge-new">New, not yet recorded</span>'),
                               cancel_url=back, route=AMBULANCE_ROUTE))
    return render(request, "vehicles/ambulance_form_fk.html", ctx)


@login_required
@require_POST
@in_use_required
def ambulance_note(request):
    """The AO notes one trip (pk) or every trip shown (all=1)."""
    acting = _acting(request)
    if not access.may_note_ambulance(acting):
        raise PermissionDenied
    if request.POST.get("all") == "1":
        ids = {int(x) for x in request.POST.getlist("ids") if x.isdigit()}
        vrs = [vr for vr in services.ambulance_to_note(acting) if vr.pk in ids]
    else:
        vrs = list(V.objects.filter(pk=_int(request.POST.get("pk")) or 0))
    n = services.note_ambulance(vrs, acting, request.user, request.POST.get("notes", "").strip())
    if n:
        messages.success(request, f"{n} ambulance trip{'s' if n != 1 else ''} noted.")
    else:
        messages.error(request, "Nothing was noted.")
    nxt = request.POST.get("next", "")
    if nxt.startswith("/vehicles/"):
        return redirect(nxt)
    return redirect("vehicles:ambulance")
