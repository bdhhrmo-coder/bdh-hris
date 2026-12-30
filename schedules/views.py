from datetime import date, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import RoleAssignment
from accounts.one_at_a_time import one_at_a_time
from employees.models import Employee
from employees.permissions import get_acting_employee
from leave.permissions import is_administrative_officer, is_chief_of_hospital, is_hr
from orgstructure.models import Section, Unit
from printouts.http import pdf_response

from . import rules, services
from .forms import NewScheduleForm, ShiftCodeForm
from .leave_marks import duty_on_leave
from .models import DutySchedule, ScheduleCell, ScheduleRow, ShiftCode


def _acting(request):
    acting = get_acting_employee(request.user)
    if acting is None:
        raise PermissionDenied("No employee record is linked to your account.")
    return acting


def _get(request, pk):
    acting = _acting(request)
    schedule = get_object_or_404(DutySchedule.objects.select_related("section", "unit", "prepared_by"), pk=pk)
    if not rules.can_view(acting, request.user, schedule):
        raise PermissionDenied("You are not allowed to see this schedule.")
    return acting, schedule


def _grid(schedule):
    """Rows with their cells (one per day) and totals, ready for templates."""
    rows = list(schedule.rows.select_related("employee"))
    cells = {}
    for c in ScheduleCell.objects.filter(row__schedule=schedule).select_related("shift"):
        cells.setdefault(c.row_id, {})[c.date] = c
    out = []
    from .leave_marks import marks, shown

    mark_map = shown(marks(schedule, [r.employee_id for r in rows]))  # Item 6: leave / CTO on the grid
    for r in rows:
        row_cells = [cells.get(r.pk, {}).get(d) for d in schedule.days]
        hours, days = rules.row_totals([c for c in row_cells if c])
        out.append({"row": r, "cells": row_cells, "hours": hours, "days": days,
                    "marks": [mark_map.get((r.employee_id, d), "") for d in schedule.days],
                    "pairs": list(zip(row_cells, [mark_map.get((r.employee_id, d), "") for d in schedule.days]))})
    return out


def _areas_for(acting):
    """Sections/units this person may prepare a schedule for."""
    sections = Section.objects.filter(is_active=True).order_by("name")
    units = Unit.objects.filter(is_active=True).select_related("section").order_by("section__name", "name")
    if is_hr(acting):
        return list(sections), list(units)
    return ([s for s in sections if rules.supervises_area(acting, section=s)],
            [u for u in units if rules.supervises_area(acting, unit=u)])


# -- lists -------------------------------------------------------------------------

@login_required
def schedule_list(request):
    acting = _acting(request)
    see_all = is_hr(acting, True) or is_administrative_officer(acting, True) or is_chief_of_hospital(acting, True)
    qs = DutySchedule.objects.select_related("section", "unit")
    schedules = [s for s in qs if (see_all and s.status != DutySchedule.DRAFT) or rules.can_view(acting, request.user, s)]
    sections, units = _areas_for(acting)
    return render(request, "schedules/list.html", {
        "schedules": schedules, "can_create": bool(sections or units),
        "waiting": rules.schedules_waiting_for(acting, request.user),
        "can_manage_codes": acting.has_role(RoleAssignment.HR_ADMINISTRATOR),
    })


@login_required
def my_schedule(request):
    acting = _acting(request)
    today = timezone.localdate()
    try:
        year, month = int(request.GET.get("y", today.year)), int(request.GET.get("m", today.month))
        first = date(year, month, 1)
    except ValueError:
        first = today.replace(day=1)
    prev = (first - timedelta(days=1)).replace(day=1)
    nxt = (first.replace(day=28) + timedelta(days=4)).replace(day=1)
    rows = ScheduleRow.objects.filter(employee=acting, schedule__year=first.year, schedule__month=first.month,
                                      schedule__status=DutySchedule.RECORDED).select_related("schedule__section",
                                                                                             "schedule__unit")
    blocks = []
    for r in rows:
        cells = list(r.cells.select_related("shift"))
        hours, days = rules.row_totals(cells)
        blocks.append({"schedule": r.schedule, "cells": cells, "hours": hours, "days": days})
    return render(request, "schedules/my_schedule.html", {"first": first, "prev": prev, "next": nxt, "blocks": blocks})


# -- create / edit -----------------------------------------------------------------

@login_required
def schedule_new(request):
    acting = _acting(request)
    sections, units = _areas_for(acting)
    if not (sections or units):
        raise PermissionDenied("Only a section/unit Supervisor or HR can prepare a duty schedule.")
    form = NewScheduleForm(request.POST or None, sections=sections, units=units)
    if request.method == "POST" and form.is_valid():
        section, unit = form.chosen_area()
        year, month = form.cleaned_data["year"], form.cleaned_data["month"]
        existing = DutySchedule.objects.filter(section=section if unit is None else None, unit=unit,
                                               year=year, month=month).first()
        if existing and not rules.can_view(acting, request.user, existing):
            emp = getattr(existing.prepared_by, "employee", None)
            who = emp.full_name if emp else existing.prepared_by.username
            messages.error(request, f"{who} is already preparing a draft schedule for that month. "
                                    "Ask them to submit it, or to share it with you.")
            return redirect("schedules:list")
        if existing:
            messages.info(request, "A schedule for that month already exists - opened it.")
            return redirect("schedules:detail", pk=existing.pk)
        role = rules.preparer_role(acting, section, unit)
        schedule = services.create_schedule(request.user, role, year, month,
                                            section=section if unit is None else None, unit=unit)
        return redirect("schedules:edit", pk=schedule.pk)
    from django.urls import reverse

    from formkit.spec import form_spec, render_page
    back = reverse("schedules:list")
    spec = form_spec("schedule_forms", "New duty schedule", form, description=(
        "The employees attached to the section or unit are added for you. You can add or remove people on the next "
        "page."))
    return render_page(request, "schedule_forms", "schedules/new.html", {"form": form}, spec, form,
                       cancel_url=back, submit="Create and open the grid",
                       breadcrumb=(("Duty schedules", back), ("New duty schedule", None)))


@login_required
@one_at_a_time(DutySchedule)
def schedule_edit(request, pk):
    acting, schedule = _get(request, pk)
    if not rules.can_edit(acting, request.user, schedule):
        messages.error(request, "This schedule can't be edited now.")
        return redirect("schedules:detail", pk=pk)
    if request.method == "POST":
        values = {}
        row_ids = set(schedule.rows.values_list("pk", flat=True))
        for key, val in request.POST.items():
            if not key.startswith("c-"):
                continue
            try:
                _, row_id, day = key.split("-")
                row_id, day = int(row_id), int(day)
                values[(row_id, date(schedule.year, schedule.month, day))] = int(val) if val else None
            except (ValueError, TypeError):
                continue
            if row_id not in row_ids:
                raise PermissionDenied("Unknown row.")
        refused = []
        services.save_grid(schedule, values, refused=refused)
        for problem in refused:  # Item 6: LV only on a leave/CTO day
            messages.error(request, problem)
        schedule.notes = request.POST.get("notes", schedule.notes)[:2000]
        fields = ["notes", "updated_at"]
        if is_hr(acting) and request.POST.get("cutoff_date"):
            try:
                schedule.cutoff_date = date.fromisoformat(request.POST["cutoff_date"])
                fields.append("cutoff_date")
            except ValueError:
                messages.error(request, "The cut-off date was not understood; it was not changed.")
        schedule.save(update_fields=fields)
        from exchange.regular import apply_all_to_new_draft, locked_cells

        add_id = request.POST.get("add_employee")
        if add_id:
            services.add_row(schedule, get_object_or_404(Employee, pk=add_id, is_active=True))
            apply_all_to_new_draft(schedule, request.user)
        remove_id = request.POST.get("remove_row")
        if remove_id:
            row = schedule.rows.filter(pk=remove_id).first()
            if row and any(emp_id == row.employee_id for emp_id, _ in locked_cells(schedule)):
                messages.error(request, f"{row.employee} has an approved Exchange of Duty this month, so they "
                                        "stay on the schedule.")
            elif row:
                row.delete()
        if request.POST.get("then") == "submit":
            try:
                flags = services.submit(schedule, request.user)
            except ValidationError as exc:
                messages.error(request, " ".join(exc.messages))
                return redirect("schedules:edit", pk=pk)
            messages.success(request, "Schedule submitted for HR review.")
            for flag in flags or []:
                messages.warning(request, flag)
            return redirect("schedules:detail", pk=pk)
        messages.success(request, "Draft saved. Only you can see it until you submit it."
                         if schedule.status == DutySchedule.DRAFT else "Schedule saved.")
        return redirect("schedules:edit", pk=pk)

    from exchange.regular import approved_for_schedule, locked_cells

    codes = list(ShiftCode.objects.filter(is_active=True))
    grid = _grid(schedule)
    locked = locked_cells(schedule)
    editor = {
        "codes": [{"id": c.pk, "code": c.code, "hours": float(c.paid_hours), "duty": c.is_duty} for c in codes],
        "days": [{"d": d.day, "wd": d.strftime("%a")[:2]} for d in schedule.days],
        "rows": [{"id": g["row"].pk, "name": g["row"].employee.full_name, "designation": g["row"].designation,
                  "cells": [c.shift_id if c and c.shift_id else "" for c in g["cells"]],
                  # days set by an approved regular Exchange of Duty: locked (2026-11-03)
                  "locked": [i for i, d in enumerate(schedule.days) if (g["row"].employee_id, d) in locked],
                  "marks": g["marks"]}
                 for g in grid],
    }
    in_schedule = set(schedule.rows.values_list("employee_id", flat=True))
    return render(request, "schedules/edit.html", {
        "schedule": schedule, "editor": editor, "can_set_cutoff": is_hr(acting),
        "addable": Employee.objects.filter(is_active=True, archived_at__isnull=True).exclude(pk__in=in_schedule),
        "conflicts": services.double_bookings(schedule), "latest_return": schedule.actions.filter(action="return").last(),
        "exchanges": approved_for_schedule(schedule),
        "leave_conflicts": duty_on_leave(schedule),
    })


# -- view / act ---------------------------------------------------------------------

@login_required
def schedule_detail(request, pk):
    from exchange.regular import approved_for_schedule

    acting, schedule = _get(request, pk)
    return render(request, "schedules/detail.html", {
        "leave_conflicts": duty_on_leave(schedule),
        "schedule": schedule, "grid": _grid(schedule), "history": schedule.actions.select_related("acted_by__employee"),
        "changes": schedule.changes.select_related("employee", "changed_by__employee"),
        "actions": rules.available_actions(acting, request.user, schedule),
        "can_edit": rules.can_edit(acting, request.user, schedule),
        "can_correct": rules.can_correct(acting, schedule),
        "can_recall": rules.can_recall(request.user, schedule),
        "can_set_cutoff": is_hr(acting) and schedule.status not in (
            DutySchedule.DRAFT, DutySchedule.APPROVED, DutySchedule.RECORDED),
        "codes": ShiftCode.objects.filter(is_active=True),
        "conflicts": services.double_bookings(schedule),
        "exchanges": approved_for_schedule(schedule),
    })


@login_required
@require_POST
@one_at_a_time(DutySchedule)
def schedule_action(request, pk):
    acting, schedule = _get(request, pk)
    action = request.POST.get("action")
    if action not in {code for code, _ in rules.available_actions(acting, request.user, schedule)}:
        raise PermissionDenied("You can't take this action on this schedule.")
    try:
        services.act(schedule, request.user, action, request.POST.get("notes", "").strip()[:255])
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
        return redirect("schedules:detail", pk=pk)
    messages.success(request, "Action recorded.")
    return redirect("schedules:list")


@login_required
@require_POST
def schedule_cutoff(request, pk):
    """HR sets the Exchange of Duty cut-off on a submitted schedule before
    COH approval (drafts are private to the preparer since 2026-11-03, so HR
    no longer sets it in the grid of someone else's draft)."""
    acting, schedule = _get(request, pk)
    if not is_hr(acting) or schedule.status in (DutySchedule.DRAFT, DutySchedule.APPROVED, DutySchedule.RECORDED):
        raise PermissionDenied("Only HR can change the cut-off, before the schedule is approved.")
    try:
        schedule.cutoff_date = date.fromisoformat(request.POST.get("cutoff_date", ""))
    except ValueError:
        messages.error(request, "The cut-off date was not understood; it was not changed.")
        return redirect("schedules:detail", pk=pk)
    schedule.save(update_fields=["cutoff_date", "updated_at"])
    messages.success(request, "Exchange of Duty cut-off changed.")
    return redirect("schedules:detail", pk=pk)


@login_required
@require_POST
@one_at_a_time(DutySchedule)
def schedule_correct(request, pk):
    acting, schedule = _get(request, pk)
    if not rules.can_correct(acting, schedule):
        raise PermissionDenied("Only HR can correct an approved schedule.")
    row = get_object_or_404(ScheduleRow, pk=request.POST.get("row"), schedule=schedule)
    try:
        day = date.fromisoformat(request.POST.get("date", ""))
        day_to = date.fromisoformat(request.POST.get("date_to") or request.POST.get("date", ""))
        shift_id = request.POST.get("shift")
        shift = ShiftCode.objects.get(pk=shift_id) if shift_id else None
        changed = services.hr_correction(schedule, row.employee, day, shift, request.POST.get("reason", ""),
                                         request.user, day_to=day_to)
    except (ValueError, ShiftCode.DoesNotExist):
        messages.error(request, "Choose a valid date and shift.")
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    else:
        if changed:
            messages.success(request, f"Correction saved and logged: {len(changed)} day(s) changed.")
        else:
            messages.info(request, "Nothing changed: those days already have that shift.")
    return redirect("schedules:detail", pk=pk)


@login_required
@require_POST
@one_at_a_time(DutySchedule)
def schedule_recall(request, pk):
    """Item 1: the preparer recalls a submitted schedule to correct it."""
    acting, schedule = _get(request, pk)
    try:
        services.recall(schedule, request.user, request.POST.get("reason", ""))
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
        return redirect("schedules:detail", pk=pk)
    messages.success(request, "Recalled. Edit the schedule and submit it again; it goes back to HR review.")
    return redirect("schedules:edit", pk=pk)


# -- Excel and print --------------------------------------------------------------------

@login_required
def excel_template(request, pk):
    from .excel import build_template

    acting, schedule = _get(request, pk)
    wb = build_template(schedule)
    resp = HttpResponse(content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    resp["Content-Disposition"] = f'attachment; filename="Schedule_{schedule.area_name}_{schedule.year}-{schedule.month:02d}.xlsx"'
    wb.save(resp)
    return resp


@login_required
@require_POST
def excel_import(request, pk):
    from .excel import import_workbook

    acting, schedule = _get(request, pk)
    if not rules.can_edit(acting, request.user, schedule):
        raise PermissionDenied("This schedule can't be edited now.")
    upload = request.FILES.get("file")
    if not upload or not upload.name.lower().endswith((".xlsx", ".xlsm")):
        messages.error(request, "Choose the filled Excel template (.xlsx).")
        return redirect("schedules:edit", pk=pk)
    try:
        filled, problems = import_workbook(schedule, upload)
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
        return redirect("schedules:edit", pk=pk)
    if problems:
        messages.warning(request, "Imported with notes: " + "; ".join(problems[:8]) + (" …" if len(problems) > 8 else ""))
    messages.success(request, f"Imported {filled} cell(s). Check the grid, then save or submit.")
    return redirect("schedules:edit", pk=pk)


@login_required
def schedule_print(request, pk):
    from .form_f50 import render_pdf

    acting, schedule = _get(request, pk)
    return pdf_response(request, lambda: render_pdf(schedule, printed_by=request.user),
                        f"Personnel-Work-Schedule_{schedule.area_name}_{schedule.year}-{schedule.month:02d}.pdf",
                        "schedules:list")


# -- shift codes (HR Administrator) -------------------------------------------------------

def _require_hr_admin(request):
    acting = _acting(request)
    if not acting.has_role(RoleAssignment.HR_ADMINISTRATOR):
        raise PermissionDenied("Only the HR Administrator maintains shift codes.")
    return acting


@login_required
def shift_codes(request):
    _require_hr_admin(request)
    return render(request, "schedules/shift_codes.html", {"codes": ShiftCode.objects.all()})


@login_required
def shift_code_edit(request, pk=None):
    _require_hr_admin(request)
    code = get_object_or_404(ShiftCode, pk=pk) if pk else None
    form = ShiftCodeForm(request.POST or None, instance=code)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Shift code saved.")
        return redirect("schedules:shift_codes")
    from django.urls import reverse

    from formkit.spec import form_spec, render_page
    back = reverse("schedules:shift_codes")
    title = f"Edit {code.code}" if code else "New shift code"
    return render_page(request, "schedule_forms", "schedules/shift_code_form.html", {"form": form, "code": code},
                       form_spec("schedule_forms", title, form), form, cancel_url=back, submit="Save",
                       breadcrumb=(("Shift codes", back), (title, None)))


# -- hospital-wide cut-off dates (owner decision 2026-11-03) ----------------------------

@login_required
def cutoff_dates(request):
    """HR sets one Exchange of Duty cut-off date per month, hospital-wide,
    before drafts are started. Regular exchanges close 7 days before it. A
    change also moves drafts not yet submitted; submitted schedules keep
    their own date (changed on the schedule page before COH approval)."""
    from .models import ScheduleCutoff

    acting = _acting(request)
    if not is_hr(acting):
        raise PermissionDenied("Only HR sets the schedule cut-off dates.")
    today = timezone.localdate()
    months = []
    y, m = today.year, today.month
    for _ in range(6):
        m += 1
        if m == 13:
            y, m = y + 1, 1
        months.append((y, m))
    if request.method == "POST":
        try:
            y, m = int(request.POST["year"]), int(request.POST["month"])
            new = date.fromisoformat(request.POST.get("cutoff_date", ""))
        except (KeyError, ValueError):
            messages.error(request, "The date was not understood; nothing was changed.")
            return redirect("schedules:cutoff_dates")
        if (y, m) not in months or new >= date(y, m, 1):
            messages.error(request, "Pick a date before the month starts; nothing was changed.")
            return redirect("schedules:cutoff_dates")
        ScheduleCutoff.objects.update_or_create(year=y, month=m,
                                                defaults={"cutoff_date": new, "set_by": request.user})
        moved = DutySchedule.objects.filter(year=y, month=m, status=DutySchedule.DRAFT).update(cutoff_date=new)
        messages.success(request, f"Cut-off for {date(y, m, 1):%B %Y} set to {new:%b %d, %Y}"
                                  + (f"; {moved} draft(s) updated." if moved else "."))
        return redirect("schedules:cutoff_dates")
    saved = {(c.year, c.month): c for c in ScheduleCutoff.objects.filter(
        year__in={y for y, _ in months}).select_related("set_by__employee")}
    rows = []
    for y, m in months:
        cutoff = DutySchedule.default_cutoff(y, m)
        rows.append({"year": y, "month": m, "label": date(y, m, 1), "cutoff": cutoff,
                     "last_filing": cutoff - timedelta(days=7), "saved": saved.get((y, m))})
    return render(request, "schedules/cutoff_dates.html", {"rows": rows})
