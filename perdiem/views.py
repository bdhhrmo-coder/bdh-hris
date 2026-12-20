"""Per Diem and Liquidation pages (CLAUDE.md §27)."""

from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date

from accounts.branding import file_prefix
from dashboard.exports import _xlsx_response
from employees.permissions import get_acting_employee

from . import rules
from .models import PerDiemRecord


def _actor(request):
    actor = get_acting_employee(request.user)
    if actor is None:
        raise PermissionDenied("No employee record is linked to your account.")
    return actor


def _month(value, today):
    try:
        y, m = (int(x) for x in (value or "").split("-"))
        return date(y, m, 1)
    except ValueError:
        return today.replace(day=1)


def _rows(month, today, status_filter=""):
    nxt = date(month.year + (month.month == 12), month.month % 12 + 1, 1)
    trips = rules.per_diem_trips().filter(start_date__lt=nxt, end_date__gte=month)
    recs = {r.trip_id: r for r in PerDiemRecord.objects.filter(trip__in=trips)}
    rows = []
    for t in trips.order_by("start_date", "employee__surname"):
        rec = recs.get(t.pk)
        st = rules.status(rec, today)
        if not status_filter or st == status_filter:
            rows.append({"trip": t, "rec": rec, "status": st})
    return rows


def _overdue(today):
    return [{"trip": r.trip, "rec": r, "status": rules.OVERDUE}
            for r in PerDiemRecord.objects.filter(liquidated_on__isnull=True, due_on__lt=today)
            .select_related("trip__employee")]


@login_required
def tracker(request):
    actor = _actor(request)
    if not rules.sees_tracker(actor):
        raise PermissionDenied("Only HR, the AO and the COH open the Per Diem tracker.")
    today = timezone.localdate()
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "release":
                trip = get_object_or_404(rules.per_diem_trips(), pk=request.POST.get("trip"))
                rules.record_release(actor, trip, request.POST.get("amount"), parse_date(request.POST.get("released_on") or ""),
                                     request.POST.get("release_ref", ""), request.POST.get("description", ""),
                                     request.user)
                messages.success(request, "Release recorded.")
            else:
                rec = get_object_or_404(PerDiemRecord, pk=request.POST.get("record"))
                if action == "liquidate":
                    rules.record_liquidation(actor, rec, parse_date(request.POST.get("liquidated_on") or ""),
                                             request.POST.get("liquidation_ref", ""), request.user)
                    messages.success(request, "Liquidation recorded.")
                elif action == "remark":
                    rules.add_remark(actor, rec, request.POST.get("remark", ""), request.user)
                    messages.success(request, "Remark added.")
        except ValidationError as exc:
            for m in exc.messages:
                messages.error(request, m)
        return redirect(request.POST.get("back") or request.path)

    month = _month(request.GET.get("month"), today)
    status_filter = request.GET.get("status", "")
    rows = _rows(month, today, status_filter if status_filter in rules.STATUSES else "")
    if request.GET.get("format") == "xlsx":
        header = ["Traveller", "Travel Order (HRMS no.)", "Destination", "Dates", "Amount", "Released on",
                  "Release ref. no.", "Due", "Liquidated on", "Liquidation ref. no.", "Description / details",
                  "Remarks", "Status"]
        data = []
        for r in rows:
            t, rec = r["trip"], r["rec"]
            remarks = "; ".join(a.notes for a in rec.actions.filter(action="remark")) if rec else ""
            data.append([t.employee.full_name, f"OB-{t.pk:06d}", t.destination,
                         f"{t.start_date:%b %d} - {t.end_date:%b %d, %Y}",
                         float(rec.amount) if rec else "", rec.released_on if rec else "",
                         rec.release_ref if rec else "", rec.due_on if rec else "",
                         (rec.liquidated_on or "") if rec else "", rec.liquidation_ref if rec else "",
                         rec.description if rec else "", remarks, r["status"]])
        return _xlsx_response(f"{file_prefix()}_Per_Diem_{month:%Y-%m}", [("Per Diem", header, data)])

    focus_trip = focus_rec = None
    if request.GET.get("trip"):
        focus_trip = rules.per_diem_trips().filter(pk=request.GET["trip"]).first()
        focus_rec = PerDiemRecord.objects.filter(trip=focus_trip).first() if focus_trip else None
    return render(request, "perdiem/tracker.html", {
        "rows": rows, "month": month, "status_filter": status_filter, "statuses": rules.STATUSES,
        "overdue": _overdue(today), "today": today, "days_before": rules.days_before(),
        "focus_trip": focus_trip, "focus_rec": focus_rec,
        "focus_due": rules.due_date(focus_trip) if focus_trip else None,
        "focus_error": rules.entry_error(actor, focus_trip) if focus_trip else None,
        "focus_actions": focus_rec.actions.select_related("acted_by") if focus_rec else [],
        "may_enter": rules.is_hr(actor),
    })


@login_required
def mine(request):
    """My Per Diem (fix-r5 item 4, owner decisions 4-1 = B, 4-2 = A): the person's own per diem records, and
    their approved per diem trips that HR has not released yet (no amount). Only their own."""
    from official_requests.travel_order import reference_no

    actor = _actor(request)
    today = timezone.localdate()
    recs = {r.trip_id: r for r in PerDiemRecord.objects.filter(trip__employee=actor)
            .select_related("trip", "trip__batch").prefetch_related("actions")}
    trips = {t.pk: t for t in rules.per_diem_trips().filter(employee=actor)}
    trips.update({r.trip_id: r.trip for r in recs.values()})
    rows = []
    for trip in sorted(trips.values(), key=lambda t: (t.start_date, t.pk), reverse=True):
        rec = recs.get(trip.pk)
        remarks = [a for a in rec.actions.all() if a.action == "remark"] if rec else []
        rows.append({"trip": trip, "rec": rec, "status": rules.status(rec, today),
                     "ref": reference_no(batch=trip.batch) if trip.batch_id else reference_no(req=trip),
                     "due": rec.due_on if rec else rules.due_date(trip),
                     "remark": remarks[-1].notes if remarks else ""})
    return render(request, "perdiem/mine.html", {"rows": rows})
