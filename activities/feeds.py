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
"""

from collections import OrderedDict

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
    out = []
    for g in groups.values():
        r = g["request"]
        out.append({
            "is_trip": True, "title": f"Travel: {r.destination or r.get_request_type_display()}",
            "type_label": "Travel", "kind": r.get_request_type_display(),
            "start_date": g["start_date"], "end_date": g["end_date"],
            "start_time": r.time_from, "end_time": r.time_to,
            "people": g["people"], "url": f"/official-requests/{r.pk}/",
        })
    return out
