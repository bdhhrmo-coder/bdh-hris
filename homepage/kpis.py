"""
Homepage KPI figures (Batch 4, owner decisions 2026-10-09). Every number is
read straight from HRIS records when the page loads; nothing is stored.
Biometric attendance is NOT used here.

Who sees what (enforced here, on the server):
  scope "all"      HR Processor / HR Administrator / AO / COH: whole hospital
  scope "sections" Supervisor (incl. OIC): employees of their own sections/units
  scope "self"     everyone else: numbers only for Absent/Pending, and their
                   OWN requests for Pending Applications
  Only HR sees the specific leave type; everyone else sees "Leave" or "CTO".

Absent Today = approved OR recorded leave (Regular leave is recorded, COSP
leave is approved) or approved CTO covering today. One row per person.
Official Business, Official Time and Travel are not absences.
"""

from collections import OrderedDict

from django.db.models import Q
from django.utils import timezone

from accounts.stage import stage_label
from attendance.models import AttendanceCorrectionRequest
from cto.models import CTOUsageApplication
from employees.models import Employee
from exchange.models import DutyExchangeRequest
from leave.models import LeaveApplication
from leave.permissions import is_administrative_officer, is_chief_of_hospital, is_hr
from official_requests.models import OfficialRequest

# Leave counts once its days are taken: LeaveApplication.counted_q() (2026-11-03).


def scope_for(acting_employee):
    if acting_employee is None:
        return "self"
    # View-only scope: an approver who handed an area to an OIC still sees it.
    if is_hr(acting_employee, True) or is_administrative_officer(acting_employee, True) \
            or is_chief_of_hospital(acting_employee, True):
        return "all"
    if acting_employee.has_role("SUPERVISOR", viewing=True):
        return "sections"
    return "self"


def sees_all_requests(acting_employee):
    """Owner decision 2026-11-03 (dry-run item 4): only the HR Administrator,
    the AO and the COH see every pending request. HR Processors and
    Supervisors see only the requests they are involved in."""
    return acting_employee is not None and (
        acting_employee.has_role("HR_ADMINISTRATOR", viewing=True)
        or is_administrative_officer(acting_employee, True) or is_chief_of_hospital(acting_employee, True))


def involved_requests(acting_employee, user):
    """{list label: request ids} acting_employee is involved in: waiting for
    their action now, or acted on by them, plus their own. Labels match
    _pending_querysets()."""
    from attendance.permissions import visible_correction_requests_for
    from cto.permissions import visible_cto_applications_for
    from exchange.permissions import visible_exchange_requests_for
    from leave.permissions import visible_applications_for
    from official_requests.batch import batches_awaiting
    from official_requests.permissions import visible_requests_for

    out = {"Leave": set(), "CTO": set(), "Exchange of Duty": set(), "Attendance correction": set(),
           "Official Business/Errand/OT": set()}
    if acting_employee is None:
        return out
    me = acting_employee

    def ids(qs):
        return set(qs.values_list("pk", flat=True))

    out["Leave"] = ids(visible_applications_for(me)) | ids(LeaveApplication.objects.filter(
        Q(actions__acted_by=user) | Q(employee=me)))
    out["CTO"] = ids(visible_cto_applications_for(me)) | ids(CTOUsageApplication.standalone().filter(
        Q(actions__acted_by=user) | Q(employee=me)))
    out["Exchange of Duty"] = ids(visible_exchange_requests_for(me)) | ids(DutyExchangeRequest.objects.filter(
        Q(actions__acted_by=user) | Q(employee_a=me) | Q(employee_b=me)))
    out["Attendance correction"] = ids(visible_correction_requests_for(me)) | ids(
        AttendanceCorrectionRequest.objects.filter(Q(actions__acted_by=user) | Q(employee=me)))
    official = ids(visible_requests_for(me)) | ids(OfficialRequest.objects.filter(
        Q(actions__acted_by=user) | Q(batch__actions__acted_by=user) | Q(employee=me)))
    for b in batches_awaiting(me, user):
        official |= ids(b.lines.all())
    out["Official Business/Errand/OT"] = official
    return out


def add_area_requests(only, employee_ids):
    """Add to `only` every pending request of these employees (a
    Supervisor's own units/sections, owner update 2026-11-03)."""
    for label, qs, field in _pending_querysets():
        only.setdefault(label, set()).update(_in_scope(qs, field, employee_ids).values_list("pk", flat=True))
    return only


def shows_leave_type(acting_employee):
    return acting_employee is not None and is_hr(acting_employee, True)


def scoped_employee_ids(acting_employee, scope):
    """None = no limit (whole hospital)."""
    if scope == "all":
        return None
    if scope == "sections":
        from official_requests.batch import supervised_employees

        return set(supervised_employees(acting_employee, viewing=True).values_list("pk", flat=True))
    return {acting_employee.pk} if acting_employee else set()


def _limit(qs, ids, field="employee_id"):
    return qs if ids is None else qs.filter(**{f"{field}__in": ids})


def headcount():
    from employees.headcount import headcount as shared_headcount

    return shared_headcount()


# -- absent today ------------------------------------------------------------------

def absent_today(today=None, ids=None, with_type=False):
    """One row per person: name, sections, what (Leave/CTO, or the leave type
    for HR), and the dates. Sorted by first section, then name."""
    today = today or timezone.localdate()
    rows = OrderedDict()
    leave = _limit(LeaveApplication.objects.filter(LeaveApplication.counted_q(), start_date__lte=today, end_date__gte=today),
                   ids).select_related("employee", "leave_type").prefetch_related("employee__sections")
    cto = _limit(CTOUsageApplication.standalone().filter(status=CTOUsageApplication.APPROVED, start_date__lte=today,
                                                    end_date__gte=today), ids).select_related("employee").prefetch_related(
        "employee__sections")
    for app in leave:
        label = app.leave_type.name if with_type else "Leave"
        rows.setdefault(app.employee_id, {"employee": app.employee, "what": [], "dates": []})
        rows[app.employee_id]["what"].append(label)
        rows[app.employee_id]["dates"].append((app.start_date, app.end_date))
    for app in cto:
        rows.setdefault(app.employee_id, {"employee": app.employee, "what": [], "dates": []})
        rows[app.employee_id]["what"].append("CTO")
        rows[app.employee_id]["dates"].append((app.start_date, app.end_date))
    return _sorted_by_section(rows.values())


def _sorted_by_section(rows):
    rows = list(rows)
    for r in rows:
        names = sorted(s.name for s in r["employee"].sections.all())
        r["section"] = ", ".join(names) or "—"
        r["sort"] = (names[0] if names else "~", r["employee"].surname.lower(), r["employee"].first_name.lower())
    return sorted(rows, key=lambda r: r["sort"])


# -- this month: on leave / on CTO (dry-run item 7, 2026-11-03) ---------------------

def _month_bounds(today=None):
    import calendar

    today = today or timezone.localdate()
    first = today.replace(day=1)
    return first, today.replace(day=calendar.monthrange(today.year, today.month)[1])


def _month_rows(qs, label_of):
    rows = OrderedDict()
    for app in qs:
        r = rows.setdefault(app.employee_id, {"employee": app.employee, "what": [], "dates": []})
        r["what"].append(label_of(app))
        r["dates"].append((app.start_date, app.end_date))
    return _sorted_by_section(rows.values())


def on_leave_this_month(today=None, ids=None, with_type=False):
    """Approved or recorded leave with any day in the current month."""
    first, last = _month_bounds(today)
    qs = _limit(LeaveApplication.objects.filter(LeaveApplication.counted_q(), start_date__lte=last, end_date__gte=first),
                ids).select_related("employee", "leave_type").prefetch_related("employee__sections").order_by("start_date")
    return _month_rows(qs, lambda a: a.leave_type.name if with_type else "Leave")


def on_cto_this_month(today=None, ids=None):
    """Approved CTO with any day in the current month."""
    first, last = _month_bounds(today)
    qs = _limit(CTOUsageApplication.standalone().filter(status=CTOUsageApplication.APPROVED, start_date__lte=last,
                                                   end_date__gte=first), ids).select_related("employee").prefetch_related(
        "employee__sections").order_by("start_date")
    return _month_rows(qs, lambda a: "CTO")


# -- pending leave / CTO (beside Absent Today) --------------------------------------

def pending_leave_cto(ids=None, with_type=False, only=None):
    """only: involved_requests() result, to list just those requests."""
    rows = []
    leave = _limit(LeaveApplication.objects.exclude(status__in=list(LeaveApplication.TERMINAL_STATUSES)
                                                    + [LeaveApplication.RETURNED]), ids)
    if only is not None:
        leave = leave.filter(pk__in=only["Leave"])
    for app in leave.select_related("employee", "leave_type"):
        rows.append({"employee": app.employee, "what": [app.leave_type.name if with_type else "Leave"],
                     "dates": [(app.start_date, app.end_date)], "status": stage_label(app)})
    cto = _limit(CTOUsageApplication.standalone().exclude(status__in=list(CTOUsageApplication.TERMINAL_STATUSES)
                                                     + [CTOUsageApplication.RETURNED]), ids)
    if only is not None:
        cto = cto.filter(pk__in=only["CTO"])
    for app in cto.select_related("employee"):
        rows.append({"employee": app.employee, "what": ["CTO"], "dates": [(app.start_date, app.end_date)],
                     "status": stage_label(app)})
    return _sorted_by_section(rows)


# -- pending applications (all types) ------------------------------------------------

def _pending_querysets():
    """(label, queryset of requests waiting at some approval step, employee field)."""
    R = OfficialRequest
    return [
        ("Leave", LeaveApplication.objects.exclude(
            status__in=list(LeaveApplication.TERMINAL_STATUSES) + [LeaveApplication.RETURNED]), "employee_id"),
        ("CTO", CTOUsageApplication.standalone().exclude(
            status__in=list(CTOUsageApplication.TERMINAL_STATUSES) + [CTOUsageApplication.RETURNED]), "employee_id"),
        ("Exchange of Duty", DutyExchangeRequest.objects.exclude(
            status__in=list(DutyExchangeRequest.DEAD_STATUSES) + [DutyExchangeRequest.APPROVED,
                                                                 DutyExchangeRequest.RETURNED]), "employee_a_id"),
        ("Attendance correction", AttendanceCorrectionRequest.objects.filter(
            status__in=AttendanceCorrectionRequest.OPEN_STATUSES - {AttendanceCorrectionRequest.RETURNED}),
         "employee_id"),
        ("Official Business/Errand/OT", R.objects.exclude(
            status__in=list(R.TERMINAL_STATUSES) + [R.RETURNED]), "employee_id"),
    ]


def _in_scope(qs, field, ids):
    if ids is None:
        return qs
    cond = Q(**{f"{field}__in": ids})
    if field == "employee_a_id":  # an exchange concerns both partners
        cond |= Q(employee_b_id__in=ids)
    return qs.filter(cond).distinct()


def _only(qs, label, only):
    return qs if only is None else qs.filter(pk__in=only.get(label, set()))


def pending_applications(ids=None, only=None):
    """[(label, count)] of requests waiting at any approval step, within scope."""
    return [(label, _only(_in_scope(qs, field, ids), label, only).count())
            for label, qs, field in _pending_querysets()]


def pending_rows(ids=None, only=None):
    """Detailed list for the 'Pending applications' page."""
    rows = []
    for label, qs, field in _pending_querysets():
        for obj in _only(_in_scope(qs, field, ids), label, only):
            emp = getattr(obj, "employee", None) or getattr(obj, "employee_a", None)
            filed = getattr(obj, "submitted_at", None) or getattr(obj, "filed_at", None)
            rows.append({"type": label, "employee": emp, "filed": filed, "status": stage_label(obj)})
    return sorted(rows, key=lambda r: (r["filed"] is None, r["filed"]))


# -- waiting for MY action ----------------------------------------------------------

def waiting_for_me(acting_employee, user):
    """[(label, count, queue url name)] - reuses each module's own queue rules."""
    from attendance.permissions import visible_correction_requests_for
    from cto.permissions import visible_cto_applications_for
    from exchange.permissions import visible_exchange_requests_for
    from leave.permissions import visible_applications_for
    from official_requests.batch import batches_awaiting
    from official_requests.permissions import visible_requests_for
    from outonpass.gate import missed_waiting_for as missed_waiting
    from outonpass.routing import waiting_for as waiting_passes
    from schedules.rules import schedules_waiting_for

    if acting_employee is None:
        return []
    from datechange.rules import waiting_for as date_changes_waiting

    items = [
        ("Leave", visible_applications_for(acting_employee).count()
         + len(date_changes_waiting(acting_employee, "LEAVE")), "leave:leave_queue"),
        ("CTO", visible_cto_applications_for(acting_employee).count()
         + len(date_changes_waiting(acting_employee, "CTO")), "cto:cto_queue"),
        ("Exchange of Duty", visible_exchange_requests_for(acting_employee).count(), "exchange:exchange_queue"),
        ("Attendance correction", visible_correction_requests_for(acting_employee).count(),
         "attendance:correction_queue"),
        ("Official Business/Errand/OT",
         visible_requests_for(acting_employee).count() + len(batches_awaiting(acting_employee, user)),
         "official_requests:request_queue"),
        ("Duty schedule", len(schedules_waiting_for(acting_employee, user)), "schedules:list"),
        ("Out-on-Pass", len(waiting_passes(acting_employee)) + len(missed_waiting(acting_employee)),
         "outonpass:queue"),
    ]
    from employees.models import EmployeeProfileEditRequest
    from employees.permissions import can_review_profile_requests

    if can_review_profile_requests(acting_employee):  # homepage Stage 2: counted nowhere before (Image 3)
        items.append(("Profile changes", EmployeeProfileEditRequest.objects.filter(
            status=EmployeeProfileEditRequest.PENDING).exclude(employee=acting_employee).count(),
            "employees:profile_edit_request_queue"))
    from performance.result_views import waiting_count as pm_waiting

    items.append(("Performance reviews", pm_waiting(acting_employee), "performance:reviews"))
    from cto.corrections import waiting_for as cto_red_waiting
    items.append(("CTO reductions", len(cto_red_waiting(acting_employee)), "cto:reductions"))
    from outonpass.availability import in_use as oop_in_use
    if not oop_in_use():  # before the Out-on-Pass start date (2026-11-24)
        items = [i for i in items if i[2] != "outonpass:queue"]
    from performance.availability import in_use as pm_in_use
    if not pm_in_use():  # before the Performance start date (2026-12-02)
        items = [i for i in items if i[2] != "performance:reviews"]
    from joborders.availability import in_use as jo_in_use
    if jo_in_use():  # Job Orders (Phase 1, 2026-12-08): to note / approve, and work to assign or do
        from joborders.views import approvals_count, work_count

        items.append(("Job orders to note or approve", approvals_count(acting_employee), "joborders:approvals"))
        items.append(("Job orders to do", work_count(acting_employee), "joborders:queue"))
    from vehicles.availability import in_use as veh_in_use
    if veh_in_use():  # Vehicles (Phase 2, 2026-12-12): trips to note / approve, and to assign (Dispatcher)
        from vehicles.views import ambulance_note_count, approvals_count as veh_approvals, dispatch_count

        items.append(("Vehicle requests to note or approve", veh_approvals(acting_employee), "vehicles:approvals"))
        items.append(("Vehicle requests to assign", dispatch_count(acting_employee), "vehicles:board"))
        items.append(("Ambulance trips to note", ambulance_note_count(acting_employee), "vehicles:ambulance"))
    from recruitment.requests import waiting_count as rec_waiting  # Recruitment Phase 1 (CLAUDE.md §29)
    items.append(("Recruitment requests", rec_waiting(acting_employee, user), "recruitment:requests"))
    from recruitment.postings import waiting_count as nov_waiting  # Phase 2: the COH approves the notice (P2)
    items.append(("Notices of Vacancy", nov_waiting(acting_employee, user), "recruitment:postings"))
    from recruitment.selection import waiting_count as sel_waiting  # Phase 4 part 2: AO recommends, COH approves
    items.append(("Recruitment selections", sel_waiting(acting_employee, user), "recruitment:selections"))
    from incidents.availability import in_use as inc_in_use
    if inc_in_use():  # Incident Reports (CLAUDE.md §36): the PSO's new or flagged reports; Unit Head comments
        from incidents.services import head_count, pso_count

        items.append(("Incident reports to act on", pso_count(acting_employee), "incidents:log"))
        items.append(("Incidents needing your comments", head_count(acting_employee), "incidents:area"))
    return [i for i in items if i[1]]


def waiting_for_me_once(request, acting_employee, user):
    """waiting_for_me, worked out once per page: Home and the sidebar counts share it (homepage plan Stage 1,
    2026-12-06; before, every Home load did it twice). Same rules, same result."""
    if request is None:
        return waiting_for_me(acting_employee, user)
    cached = getattr(request, "_bdh_waiting_for_me", None)
    if cached is None or cached[0] != getattr(acting_employee, "pk", None):
        from accounts.page_cache import page_cache

        with page_cache():  # also when a refused form shows its page again (POST): this only reads
            cached = (getattr(acting_employee, "pk", None), waiting_for_me(acting_employee, user))
        request._bdh_waiting_for_me = cached
    return cached[1]


# -- Homepage plan Stage 2 (owner, 2026-12-06) -------------------------------------------------------

def returned_to_me(acting_employee, user):
    """[(label, count, url name)] of the person's OWN requests sent back for correction (decision H1:
    the "Returned to me" tile). Same records the My Requests pages list; nothing new is read."""
    if acting_employee is None:
        return []
    from cto.models import CTOClaim
    from outonpass.availability import in_use as oop_in_use
    from schedules.models import DutySchedule

    me = acting_employee
    rows = [
        ("Leave", LeaveApplication.objects.filter(employee=me, status=LeaveApplication.RETURNED).count(),
         "leave:my_applications"),
        ("CTO", CTOUsageApplication.standalone().filter(employee=me, status=CTOUsageApplication.RETURNED).count()
         + CTOClaim.objects.filter(employee=me, status=CTOClaim.RETURNED).count(), "cto:my_cto"),
        ("Exchange of Duty", DutyExchangeRequest.objects.filter(
            employee_a=me, status=DutyExchangeRequest.RETURNED).count(), "exchange:my_exchanges"),
        ("Attendance correction", AttendanceCorrectionRequest.objects.filter(
            employee=me, correction_type=AttendanceCorrectionRequest.FORMAL,
            status=AttendanceCorrectionRequest.RETURNED).count(), "attendance:my_attendance"),
        ("Official Business/Errand/OT", OfficialRequest.objects.filter(
            employee=me, batch__isnull=True, status=OfficialRequest.RETURNED).count()
         + OfficialRequest.objects.filter(batch__filed_by=user, status=OfficialRequest.RETURNED)
         .values("batch").distinct().count(), "official_requests:my_requests"),
        ("Duty schedule", DutySchedule.objects.filter(prepared_by=user, status=DutySchedule.RETURNED).count(),
         "schedules:list"),
    ]
    if oop_in_use():
        from outonpass.models import OutOnPass

        rows.append(("Out-on-Pass", OutOnPass.objects.filter(employee=me, status=OutOnPass.RETURNED).count(),
                     "outonpass:mine"))
    from joborders.availability import in_use as jo_in_use
    if jo_in_use():
        from joborders.models import JobOrder

        rows.append(("Job Order", JobOrder.objects.filter(employee=me, status=JobOrder.RETURNED).count(),
                     "joborders:mine"))
    from vehicles.availability import in_use as veh_in_use
    if veh_in_use():
        from vehicles.models import VehicleRequest

        rows.append(("Vehicle Request", VehicleRequest.objects.filter(employee=me,
                                                                       status=VehicleRequest.RETURNED).count(),
                     "vehicles:mine"))
    return [r for r in rows if r[1]]


def my_pending_count(acting_employee):
    """The person's own requests not yet final (the Pending Requests tile); the same rule as before."""
    if acting_employee is None:
        return 0
    return sum(n for _, n in pending_applications(ids=[acting_employee.pk]))


def my_upcoming_leave_cto(acting_employee, today=None, limit=5):
    """Decision H6 (owner, 2026-12-06): the employee's OWN approved leave and CTO from today on, in place of the
    hospital-wide "Absent today". Leave counts once its days are taken (LeaveApplication.counted_q, the same rule
    as balances); CTO once approved; CTO covering a COSP leave shows as that leave (standalone())."""
    if acting_employee is None:
        return []
    today = today or timezone.localdate()
    rows = []
    for a in (LeaveApplication.objects.filter(LeaveApplication.counted_q(), employee=acting_employee,
                                              end_date__gte=today).select_related("leave_type")):
        rows.append({"kind": "Leave", "what": a.leave_type.name, "start": a.start_date, "end": a.end_date,
                     "url_name": "leave:leave_detail", "pk": a.pk})
    for c in CTOUsageApplication.standalone().filter(employee=acting_employee, end_date__gte=today,
                                                     status=CTOUsageApplication.APPROVED):
        rows.append({"kind": "CTO", "what": "CTO", "start": c.start_date, "end": c.end_date,
                     "url_name": "cto:cto_detail", "pk": c.pk})
    rows.sort(key=lambda r: r["start"])
    return rows[:limit]
