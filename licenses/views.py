"""License and Certificate Register screens: one page with a list, filters, 'missing' list and HR's forms;
a types page for the HR Administrator; an Excel export of what the page shows."""

from datetime import date

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from accounts import branding
from dashboard.exports import _xlsx_response
from employees.headcount import current_staff
from employees.models import Employee, Position
from employees.permissions import get_acting_employee

from . import rules as L
from .models import Credential, CredentialType

STATUSES = [L.EXPIRED, L.EXPIRING, L.VALID, L.NO_EXPIRY]


def _date(raw, label):
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise ValidationError(f"Enter a valid date for {label}.")


def _rows(acting, request):
    staff = current_staff().filter(L.staff_q(acting)).distinct()
    qs = L.live().filter(employee__in=staff).select_related("employee", "ctype", "entered_by__employee")
    t = request.GET.get("type") or ""
    if t.isdigit():
        qs = qs.filter(ctype_id=int(t))
    q = (request.GET.get("q") or "").strip()
    if q:
        from django.db.models import Q
        qs = qs.filter(Q(employee__surname__icontains=q) | Q(employee__first_name__icontains=q)
                       | Q(employee__employee_id__icontains=q))
    today = timezone.localdate()
    rows = []
    for c in L.current_lines(qs) if request.GET.get("all") != "1" else list(qs):
        st = L.status(c, today)
        rows.append({"c": c, "status": st, "days": (c.expires_on - today).days if c.expires_on else None})
    want = request.GET.get("status") or ""
    if want in STATUSES:
        rows = [r for r in rows if r["status"] == want]
    order = {L.EXPIRED: 0, L.EXPIRING: 1, L.VALID: 2, L.NO_EXPIRY: 3}
    rows.sort(key=lambda r: (order[r["status"]], r["c"].expires_on or date.max, r["c"].employee.surname))
    return staff, rows


@login_required
def register(request):
    acting = get_acting_employee(request.user)
    if acting is None:
        raise PermissionDenied("No employee record.")
    if request.method == "POST":
        try:
            if request.POST.get("what") == "void":
                c = get_object_or_404(Credential, pk=request.POST.get("pk"))
                L.void_line(acting, request.user, c, request.POST.get("reason"))
                messages.success(request, "Line voided.")
            else:
                emp = get_object_or_404(Employee, pk=request.POST.get("employee"))
                ctype = get_object_or_404(CredentialType, pk=request.POST.get("ctype"))
                c = L.add_line(acting, request.user, emp, ctype, request.POST.get("number"),
                               _date(request.POST.get("issued_on"), "Issued on"),
                               _date(request.POST.get("expires_on"), "Valid until"), request.POST.get("remarks"))
                messages.success(request, f"Added: {c.ctype} for {emp.full_name}.")
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        return redirect(request.get_full_path())
    staff, rows = _rows(acting, request)
    if request.GET.get("format") == "xlsx":
        return _export(staff, rows)
    counts = {s: sum(1 for r in rows if r["status"] == s) for s in STATUSES}
    return render(request, "licenses/register.html", {
        "rows": rows, "me": acting, "counts": counts, "statuses": STATUSES, "types": CredentialType.objects.all(),
        "missing": L.missing(staff), "can_enter": L.is_hr(acting), "is_admin": L.is_hr_admin(acting),
        "sees_all": L.sees_all(acting), "own_only": not L.sees_all(acting) and staff.count() <= 1,
        "pick_list": current_staff().exclude(pk=acting.pk).order_by("surname", "first_name") if L.is_hr(acting) else [],
        "active_types": CredentialType.objects.filter(is_active=True),
        "f": {"type": request.GET.get("type", ""), "status": request.GET.get("status", ""),
              "q": request.GET.get("q", ""), "all": request.GET.get("all", "")},
        "expiring_days": settings.LICENSE_RULES["EXPIRING_WITHIN_DAYS"]})


def _export(staff, rows):
    data = [[r["c"].employee.employee_id, r["c"].employee.full_name, r["c"].employee.position, str(r["c"].ctype),
             r["c"].number, r["c"].issued_on, r["c"].expires_on, r["status"],
             r["days"] if r["days"] is not None else ""] for r in rows]
    miss = [[e.employee_id, e.full_name, e.position, str(t), why] for e, t, why in L.missing(staff)]
    return _xlsx_response(f"{branding.file_prefix()}_License_Register_{timezone.localdate():%Y-%m-%d}", [
        ("Register", ["Employee ID", "Name", "Position", "License or certificate", "Number", "Issued on",
                      "Valid until", "Status", "Days left"], data),
        ("Missing", ["Employee ID", "Name", "Position", "Needed", "Why"], miss)])


@login_required
def types(request):
    acting = get_acting_employee(request.user)
    if not L.is_hr(acting):
        raise PermissionDenied("The list of types is kept by HR.")
    if request.method == "POST":
        try:
            if request.POST.get("what") == "toggle":
                L.toggle_type(acting, request.user, get_object_or_404(CredentialType, pk=request.POST.get("pk")))
            else:
                pk = request.POST.get("pk")
                ct = get_object_or_404(CredentialType, pk=pk) if pk else None
                kind = request.POST.get("kind")
                if kind not in dict(CredentialType.KIND_CHOICES):
                    kind = CredentialType.LICENSE
                L.save_type(acting, request.user, ct, request.POST.get("name"), kind,
                            (request.POST.get("issued_by") or "").strip()[:120],
                            [int(x) for x in request.POST.getlist("positions") if x.isdigit()])
            messages.success(request, "Saved.")
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        return redirect("licenses:types")
    # fix-r5 item 5: positions A-Z whatever their capitals; each type carries its ticked ids and titles.
    positions = sorted(Position.objects.all(), key=lambda p: (p.title.casefold(), p.pk))
    types = list(CredentialType.objects.prefetch_related("positions"))
    for t in types:
        mine = sorted(t.positions.all(), key=lambda p: p.title.casefold())
        t.sel = {p.pk for p in mine}
        t.sel_titles = [p.title for p in mine]
    return render(request, "licenses/types.html", {
        "types": types, "positions": positions, "none_selected": set(),
        "kinds": CredentialType.KIND_CHOICES, "is_admin": L.is_hr_admin(acting)})
