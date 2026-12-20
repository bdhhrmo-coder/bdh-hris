"""Plantilla list screens: the list (with Vacant and Checks tabs), one item's page, and loading a copy."""

import base64
import io
from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from openpyxl import Workbook
from openpyxl.styles import Font

from accounts import branding
from dataimport.common import SheetError
from employees.headcount import current_staff
from employees.models import Employee
from employees.permissions import get_acting_employee
from orgstructure.models import Section

from . import plantilla as P
from .models import PlantillaItem

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MAX_UPLOAD_BYTES = 5 * 1024 * 1024
SESSION_KEY = "recruitment_plantilla_upload"


def _viewer(request):
    acting = get_acting_employee(request.user)
    if not P.sees_list(acting):
        raise PermissionDenied("The plantilla list is for HR, the AO, the COH and the HRMPSB secretariat.")
    return acting


def _keeper(request):
    acting = get_acting_employee(request.user)
    if not P.may_keep(acting):
        raise PermissionDenied("Only the HR Administrator changes the plantilla list.")
    return acting


def _date(raw, label):
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise ValidationError(f"Enter a valid date for {label}.")


def _open_requests():
    from .requests import open_request_by_item

    return open_request_by_item()


@login_required
def plantilla_list(request):
    acting = _viewer(request)
    tab = request.GET.get("tab") or "all"
    if tab == "checks" and not P.is_hr(acting):
        tab = "all"
    if request.method == "POST":  # add an item (HR Administrator)
        _keeper(request)
        try:
            sec = request.POST.get("section")
            item = P.save_item(acting, request.user, None, request.POST.get("item_no"),
                               request.POST.get("position_title"), request.POST.get("salary_grade"),
                               get_object_or_404(Section, pk=sec) if sec else None, request.POST.get("remarks"))
            messages.success(request, f"Item {item.item_no} added, vacant. Record its holder on its page if "
                                      "someone holds it.")
            return redirect("recruitment:item", pk=item.pk)
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        return redirect("recruitment:plantilla")
    f = {"q": request.GET.get("q", ""), "section": request.GET.get("section", ""),
         "status": request.GET.get("status", "")}
    items = PlantillaItem.objects.select_related("section").prefetch_related("occupancies__employee")
    if tab == "vacant":
        items = P.vacant_items()
    elif f["status"] in (PlantillaItem.ACTIVE, PlantillaItem.ABOLISHED):
        items = items.filter(status=f["status"])
    if f["section"].isdigit():
        items = items.filter(section_id=int(f["section"]))
    items = P.search(items, f["q"])
    today = timezone.localdate()
    open_req = _open_requests()
    rows = []
    for it in items:
        cur = next((o for o in it.occupancies.all() if o.end_date is None), None)
        rows.append({"item": it, "holder": cur.employee if cur else None,
                     "days": (today - it.vacant_since).days if (cur is None and it.vacant_since) else None,
                     "request": open_req.get(it.pk)})
    if request.GET.get("format") == "xlsx":
        return _export(rows)
    all_active = PlantillaItem.objects.filter(status=PlantillaItem.ACTIVE)
    vacant = P.vacant_items().count()
    counts = {"active": all_active.count(), "vacant": vacant, "held": all_active.count() - vacant,
              "abolished": PlantillaItem.objects.filter(status=PlantillaItem.ABOLISHED).count()}
    from .models import PlantillaChange
    last_load = PlantillaChange.objects.filter(action="import").first()
    return render(request, "recruitment/plantilla_list.html", {
        "rows": rows, "tab": tab, "f": f, "counts": counts, "sections": Section.objects.filter(is_active=True),
        "may_keep": P.may_keep(acting), "is_hr": P.is_hr(acting), "last_load": last_load,
        "checks": P.masterlist_checks() if tab == "checks" else None,
        "may_request": _may_prepare(acting)})


def _may_prepare(acting):
    from .requests import may_prepare

    return may_prepare(acting)


def _export(rows):
    wb = Workbook()
    ws = wb.active
    ws.title = P.SHEET
    ws.append([t for _, t in P.COLUMNS] + ["Holder Name", "Status", "Open Request"])
    for c in ws[1]:
        c.font = Font(bold=True)
    for r in rows:
        it, h = r["item"], r["holder"]
        cur = it.current
        ws.append([it.item_no, it.position_title, it.salary_grade, it.section.name if it.section else "",
                   h.employee_id if h else "", cur.start_date if (cur and cur.start_date) else None,
                   it.vacant_since if not h else None, it.remarks, h.full_name if h else "",
                   it.get_status_display(), r["request"].reference if r["request"] else ""])
    ws.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    resp = HttpResponse(buf.getvalue(), content_type=XLSX)
    resp["Content-Disposition"] = (f'attachment; filename="{branding.file_prefix()}_Plantilla_'
                                   f'{timezone.localdate():%Y-%m-%d}.xlsx"')
    return resp


@login_required
def item_detail(request, pk):
    acting = _viewer(request)
    item = get_object_or_404(PlantillaItem.objects.select_related("section"), pk=pk)
    if request.method == "POST":
        _keeper(request)
        what = request.POST.get("what")
        try:
            if what == "edit":
                sec = request.POST.get("section")
                P.save_item(acting, request.user, item, request.POST.get("item_no"),
                            request.POST.get("position_title"), request.POST.get("salary_grade"),
                            get_object_or_404(Section, pk=sec) if sec else None, request.POST.get("remarks"))
                messages.success(request, "Item saved.")
            elif what == "holder":
                if item.status != PlantillaItem.ACTIVE:
                    raise ValidationError("The item is abolished.")
                emp_pk = request.POST.get("employee")
                emp = get_object_or_404(Employee, pk=emp_pk) if emp_pk else None
                changed = P.set_holder(request.user, item, emp, _date(request.POST.get("effective"), "the date"),
                                       note=" ".join((request.POST.get("note") or "").split())[:200])
                messages.success(request, "Holder recorded." if changed else "Nothing changed.")
            elif what in ("abolish", "restore"):
                P.set_status(acting, request.user, item, what == "abolish", request.POST.get("reason"))
                messages.success(request, "Item abolished." if what == "abolish" else "Item active again.")
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        return redirect("recruitment:item", pk=item.pk)
    return render(request, "recruitment/plantilla_item.html", {
        "item": item, "cur": item.current, "may_keep": P.may_keep(acting),
        "lines": item.occupancies.select_related("employee").order_by("-end_date", "-start_date"),
        "changes": item.changes.select_related("changed_by__employee")[:50],
        "requests": item.requests.order_by("-pk"),
        "sections": Section.objects.filter(is_active=True), "today": timezone.localdate(),
        "pick_list": current_staff().order_by("surname", "first_name") if P.may_keep(acting) else [],
        "may_request": _may_prepare(acting) and item.status == PlantillaItem.ACTIVE and item.current is None})


@login_required
def import_copy(request):
    acting = _keeper(request)
    ctx = {"columns": P.COLUMNS, "today": timezone.localdate()}
    if request.method == "POST":
        if request.POST.get("step") == "confirm":
            stored = request.session.get(SESSION_KEY)
            if not stored:
                messages.error(request, "Please upload the file again.")
                return redirect("recruitment:import")
            as_of = date.fromisoformat(stored["as_of"])
            try:
                rows, _ = P.build_plan(io.BytesIO(base64.b64decode(stored["file"])), as_of)
                added, changed, holders = P.apply_plan(acting, request.user, rows, as_of, stored["ref"], stored["name"])
            except (SheetError, ValidationError) as exc:
                messages.error(request, str(exc) if isinstance(exc, SheetError) else " ".join(exc.messages))
                return redirect("recruitment:import")
            request.session.pop(SESSION_KEY, None)
            messages.success(request, f"Copy loaded: {added} new item(s), {changed} changed, {holders} holder change(s).")
            return redirect("recruitment:plantilla")
        f = request.FILES.get("file")
        try:
            as_of = _date(request.POST.get("as_of"), "Copy as of")
            if as_of is None:
                raise ValidationError("Enter the date of the copy (Copy as of).")
            if as_of > timezone.localdate():
                raise ValidationError("The copy's date cannot be in the future.")
            if f is None or not f.name.lower().endswith(".xlsx") or f.size > MAX_UPLOAD_BYTES:
                raise ValidationError("Choose the .xlsx file (5 MB at most).")
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
            return render(request, "recruitment/plantilla_import.html", ctx)
        data = f.read()
        ref = " ".join((request.POST.get("reference") or "").split())[:200]
        try:
            rows, missing = P.build_plan(io.BytesIO(data), as_of)
        except SheetError as exc:
            messages.error(request, str(exc))
            return render(request, "recruitment/plantilla_import.html", ctx)
        request.session[SESSION_KEY] = {"file": base64.b64encode(data).decode(), "name": f.name,
                                        "as_of": as_of.isoformat(), "ref": ref}
        ctx.update({"rows": rows, "missing": missing, "as_of": as_of, "ref": ref, "file_name": f.name,
                    "errors": sum(1 for r in rows if r.errors),
                    "n_new": sum(1 for r in rows if r.kind == "new"),
                    "n_changed": sum(1 for r in rows if r.kind == "changed"),
                    "n_same": sum(1 for r in rows if r.kind == "same"),
                    "n_holder": sum(1 for r in rows if r.holder_change)})
    return render(request, "recruitment/plantilla_import.html", ctx)


@login_required
def import_template(request):
    _keeper(request)
    wb = Workbook()
    ws = wb.active
    ws.title = P.SHEET
    ws.append([t for _, t in P.COLUMNS])
    for c in ws[1]:
        c.font = Font(bold=True)
    ws.freeze_panes = "A2"
    help_ws = wb.create_sheet("How to fill")
    for line in [
        "One row per plantilla item, copied from the Provincial HRMO's plantilla.",
        "Item No. and Position Title are required. Item No. is how rows are matched to items already loaded.",
        "Section: the section name as in Kaagapay (or its short label). May be blank.",
        "Employee ID of Holder: blank = vacant. Use the Employee ID in Kaagapay.",
        "Holder Since: the date the holder started on the item (optional).",
        "Vacant Since: for a vacant item, the first day it had no holder (optional).",
        "Items already loaded but not on this copy are listed for you; nothing is removed by the load.",
        "Tip: 'Excel' on the Plantilla List gives the current list in this same layout.",
    ]:
        help_ws.append([line])
    buf = io.BytesIO()
    wb.save(buf)
    resp = HttpResponse(buf.getvalue(), content_type=XLSX)
    resp["Content-Disposition"] = f'attachment; filename="{branding.file_prefix()}_Plantilla_Template.xlsx"'
    return resp


@login_required
@require_POST
def import_cancel(request):
    _keeper(request)
    request.session.pop(SESSION_KEY, None)
    messages.info(request, "Nothing was loaded.")
    return redirect("recruitment:plantilla")
