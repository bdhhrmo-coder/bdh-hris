"""
E6: approved trips show on the calendar automatically, read-only, as Travel.

Until the Trips module (plan Phase 2) exists, the trips are the approved
Official Business (Travel Order) and Local Official Errand requests already in
the HRMS (and old Official Time records). When Phase 2 is built, this file is
the one place to switch the source to Trips.

"Approved" = Official Business approved by the Governor (HR recorded it) or
the COH's own trip recorded by HR; a Local Official Errand approved by the AO.
A group request is one entry listing its travellers. Nothing here is stored.

Visibility follows E4 and Part C: HR, the AO and the COH see every trip; a
Supervisor sees the trips of their own staff, listing only those staff; anyone
sees their own trips.

Phase 2 (vehicles, step veh-3): the errand / Travel Order stays the source
(owner decision 1, Dec 12: it is the trip approval). Once a vehicle is
assigned, the entry names it. Vehicle trips with no traveller (supplies,
documents) show as "Vehicle trip" to the Trip List people only (vehicles
access.may_see_trip_list). Ambulance trips are never shown.
"""

from collections import OrderedDict

from django.db import models

from official_requests.models import OfficialRequest as R

from . import rules

TRIP_TYPES = [R.OFFICIAL_BUSINESS, R.TRAVEL, R.OFFICIAL_TIME]
DONE = [R.APPROVED, R.RECORDED]


def trips(acting, first, last):
    """Read-only Travel entries overlapping [first, last] that `acting` may see."""
    if acting is None:
        return []
    qs = (R.objects.filter(request_type__in=TRIP_TYPES, status__in=DONE, start_date__lte=last, end_date__gte=first)
          .select_related("employee").order_by("start_date", "pk"))
    allowed = None
    if not rules.sees_all(acting):
        allowed = rules.supervised_ids(acting) | {acting.pk}
        qs = qs.filter(employee_id__in=allowed)
    groups = OrderedDict()
    for r in qs:
        key = ("b", r.batch_id) if r.batch_id else ("r", r.pk)
        g = groups.setdefault(key, {"request": r, "people": [], "start_date": r.start_date, "end_date": r.end_date})
        g["people"].append(r.employee.full_name)
        g["start_date"] = min(g["start_date"], r.start_date)
        g["end_date"] = max(g["end_date"], r.end_date)
    cars = _vehicles_for(groups)
    out = []
    for key, g in groups.items():
        r = g["request"]
        car = f" ({cars[key]})" if key in cars else ""
        out.append({
            "is_trip": True, "title": f"Travel: {r.destination or r.get_request_type_display()}{car}",
            "type_label": "Travel", "kind": r.get_request_type_display(),
            "start_date": g["start_date"], "end_date": g["end_date"],
            "start_time": r.time_from, "end_time": r.time_to,
            "people": g["people"], "url": f"/official-requests/{r.pk}/",
        })
    return out + _standalone_vehicle_trips(acting, first, last)


BOOKED = ("ASSIGNED", "OUT", "COMPLETED")


def _vehicles_for(groups):
    """{group key: vehicle names} for errands / Travel Orders with a vehicle assigned (display only)."""
    from vehicles.availability import in_use
    from vehicles.models import VehicleRequest

    if not groups or not in_use():
        return {}
    req_ids = [k[1] for k in groups if k[0] == "r"]
    batch_ids = [k[1] for k in groups if k[0] == "b"]
    out = {}
    for vr in (VehicleRequest.objects.filter(status__in=BOOKED, vehicle__isnull=False)
               .filter(models.Q(official_request_id__in=req_ids) | models.Q(official_batch_id__in=batch_ids))
               .select_related("vehicle").order_by("depart_at")):
        key = ("b", vr.official_batch_id) if vr.official_batch_id else ("r", vr.official_request_id)
        names = out.setdefault(key, [])
        if vr.vehicle.name not in names:
            names.append(vr.vehicle.name)
    return {k: ", ".join(v) for k, v in out.items()}


def _standalone_vehicle_trips(acting, first, last):
    """Service-vehicle trips with no traveller, for the Trip List people only."""
    from datetime import datetime, time, timedelta

    from django.utils import timezone

    from vehicles import access
    from vehicles.availability import in_use
    from vehicles.models import Vehicle, VehicleRequest

    if not in_use() or not access.may_see_trip_list(acting):
        return []
    tz = timezone.get_current_timezone()
    qs = (VehicleRequest.objects.filter(kind=Vehicle.SERVICE, status__in=BOOKED, official_request__isnull=True,
                                        official_batch__isnull=True,
                                        depart_at__lt=timezone.make_aware(datetime.combine(last + timedelta(days=1),
                                                                                           time.min), tz),
                                        return_by__gte=timezone.make_aware(datetime.combine(first, time.min), tz))
          .select_related("vehicle").order_by("depart_at"))
    out = []
    for vr in qs:
        leave, back = timezone.localtime(vr.depart_at), timezone.localtime(vr.return_by)
        out.append({
            "is_trip": True, "title": f"Vehicle trip: {vr.destination}", "type_label": "Travel",
            "kind": "Vehicle trip", "start_date": leave.date(), "end_date": max(back.date(), leave.date()),
            "start_time": leave.time(), "end_time": back.time() if back.date() == leave.date() else None,
            "people": [], "venue": vr.vehicle.name if vr.vehicle else "", "url": f"/vehicles/{vr.pk}/",
        })
    return out
