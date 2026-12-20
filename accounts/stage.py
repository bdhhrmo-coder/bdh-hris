"""Stage wording for routed requests (fix-r3 item 2, owner decisions 2026-12-07: 2 = A, 3 = A, 4 = A, 5 = A).

One wording scheme for every request type, worked out from the status the request already has and the
same routing rules that decide who may act (leave/permissions.py, official_requests/batch.py,
cto/routing.py). DISPLAY ONLY: nothing is stored, no stored status changes, and no rule about who may act
changes. A person's name is never shown here, only an office.

  Waiting: Unit Head
  Endorsed by Unit Head, waiting: Chief Nurse   ("Section Head" outside Nursing; settings.SECTION_HEAD_TITLES)
  Waiting: HR / Waiting: AO / Waiting: COH
  For Capitol approval, Approved, Returned to employee, Disapproved (stored value stays REJECTED)

Specific labels a request already has (Capitol, Governor, "Recorded (approved outside BDH)") are kept.
"""

from django.conf import settings

from accounts.models import RoleAssignment as R

UNIT_HEAD = "Unit Head"
SECTION_HEAD = "Section Head"
HR = "HR"
AO = "AO"
COH = "COH"
ICTU = "ICTU"

RETURNED_TO_EMPLOYEE = "Returned to employee"
RETURNED_TO_FILER = "Returned to the filer"
DISAPPROVED = "Disapproved"


def waiting(office):
    return f"Waiting: {office}"


def after_unit_head(title):
    return f"Endorsed by Unit Head, waiting: {title}"


def _titles():
    return getattr(settings, "SECTION_HEAD_TITLES", {}) or {}


class Offices:
    """The offices one request moves through, worked out once from its filer(s) with the shared lookup:
    the unit head, else the section-level Supervisor, else the AO, else the COH (endorsers_for)."""

    def __init__(self, filers):
        from leave.permissions import _section_level_endorsers, _supervisor_assignments, _unit_level_endorsers

        filers = [f for f in filers if f is not None]
        self.is_coh = any(f.has_role(R.CHIEF_OF_HOSPITAL) for f in filers)
        self.is_ao = any(f.has_role(R.ADMINISTRATIVE_OFFICER) for f in filers)
        self.ao = COH if self.is_ao else AO       # the AO's own request: the COH takes the AO step
        section_heads = [] if self.is_coh else _section_level_endorsers(filers)
        self.has_unit_head = bool(not self.is_coh and _unit_level_endorsers(filers))
        self.section_head = SECTION_HEAD
        titles = _titles()
        for s in section_heads:
            for ra in _supervisor_assignments(s):
                if ra.section_id and ra.unit_id is None and ra.section.name in titles:
                    self.section_head = titles[ra.section.name]
                    break
            if self.section_head != SECTION_HEAD:
                break
        self.has_section_head = bool(section_heads)
        if self.is_coh:
            self.first = HR                       # the COH's own requests are recorded by HR
        elif self.has_unit_head:
            self.first = UNIT_HEAD
        elif self.has_section_head:
            self.first = self.section_head
        else:
            self.first = self.ao                  # a section head goes to the AO; the AO to the COH


def _chain(status, o, after_hr=None):
    """Pending stage on the usual chain: Supervisor step(s) -> HR -> AO -> COH."""
    return {
        "SUBMITTED": waiting(o.first),
        "ENDORSED_BY_UNIT_HEAD": after_unit_head(o.section_head),
        "ENDORSED_BY_SUPERVISOR": waiting(HR),
        "PROCESSED_BY_HR": waiting(after_hr or o.ao),
        "RECOMMENDED_BY_AO": waiting(COH),
    }.get(status)


def _done(obj, returned=RETURNED_TO_EMPLOYEE):
    """Wording for a request that is not waiting at an approval step."""
    status = obj.status
    label = getattr(obj, "status_label", None)
    if label is None:
        label = obj.get_status_display()
    plain = obj.get_status_display()
    if status == "RETURNED":
        return label if label != plain else returned
    if status == "REJECTED":
        return label if label != plain else DISAPPROVED
    if status == "FOR_CAPITOL_APPROVAL":
        return "For Capitol approval"
    if status == "APPROVED" and label == plain:
        return "Approved"
    return label


# -- per request type ----------------------------------------------------------------

def _leave(a):
    o = Offices([a.employee])
    if a.status == "SUBMITTED" and a.route == a.ROUTE_REGULAR and o.is_coh:
        return waiting(HR)
    return _chain(a.status, o)


def _cto_use(c):
    return _chain(c.status, Offices([c.employee]))


def _cto_claim(c):
    if c.status != c.PENDING or not c.current_step:
        return None
    o = Offices([c.employee])
    return {"SUPERVISOR": waiting(o.first), "CHIEF_NURSE": after_unit_head(o.section_head), "HR": waiting(HR),
            "AO": waiting(o.ao), "COH": waiting(COH)}.get(c.current_step)


def _exchange(x):
    from exchange.permissions import unit_sides

    if x.status == x.PENDING_CONSENT:
        return waiting("partner's consent")
    if x.status == x.SUBMITTED and unit_sides(x):
        return waiting("both Unit Heads")
    if x.status == x.ENDORSED_BY_ONE_UNIT_HEAD:
        return "Endorsed by one Unit Head, waiting: the other Unit Head"
    return _chain(x.status, Offices([x.employee_a, x.employee_b]))


def _correction(c):
    if c.correction_type == c.MINOR:
        return waiting("HR Administrator") if c.status == c.SUBMITTED else None
    o = Offices([c.employee])
    return {c.SUBMITTED: waiting(ICTU if c.validator == c.VALIDATOR_ICTU else HR),
            c.VALIDATED: waiting(o.ao),
            # older formal corrections (before 2026-10-06) went Supervisor -> HR -> AO
            "ENDORSED_BY_SUPERVISOR": waiting(HR), "PROCESSED_BY_HR": waiting(o.ao)}.get(c.status)


def _official(r):
    if r.batch_id:
        return _batch(r.batch)
    o = Offices([r.employee])
    if r.recorded_only and r.status == r.SUBMITTED:
        return waiting(HR)
    if r.request_type == r.TRAVEL and r.status == r.ENDORSED_BY_SUPERVISOR:
        return waiting(o.ao)                   # a Local Official Errand: the AO approves (F59)
    return _chain(r.status, o)


def _batch(b):
    from official_requests import batch as svc
    from official_requests.models import OfficialRequest as OR

    if b.status in (OR.RETURNED, OR.REJECTED, OR.APPROVED, OR.CANCELLED, OR.RECORDED, OR.FORWARDED_TO_CAPITOL):
        return None
    nxt = svc.next_status(b)
    if nxt is None:
        return None
    people = svc.batch_people(b)
    ao_on_it = any(p.has_role(R.ADMINISTRATIVE_OFFICER) for p in people)
    ao = COH if ao_on_it else AO
    if nxt == OR.ENDORSED_BY_SUPERVISOR:
        if b.filer_role == b.FILER_UNIT_HEAD:
            o = Offices([getattr(b.filed_by, "employee", None)])
            return waiting(o.section_head if o.has_section_head else ao)
        o = Offices([line.employee for line in b.active_lines()])
        if o.has_unit_head and o.has_section_head:
            return waiting(f"Unit Head or {o.section_head}")    # one endorsement, either may give it
        return waiting(o.first)
    if nxt == OR.PROCESSED_BY_HR:
        return waiting(HR)
    if nxt == OR.RECOMMENDED_BY_AO:
        return waiting(ao)
    if nxt == OR.FORWARDED_TO_CAPITOL:
        return waiting(COH)
    if nxt == OR.APPROVED:
        if b.request_type == OR.TRAVEL:
            return waiting(ao)
        if b.request_type == OR.OFFICIAL_BUSINESS:
            return None                         # at the Capitol: HR records the Governor's decision
        return waiting(COH)
    return None


def _batch_done(b):
    from official_requests.models import OfficialRequest as OR

    if b.request_type == OR.OFFICIAL_BUSINESS and b.status == OR.APPROVED:
        return "Approved by the Governor"
    if b.request_type == OR.OFFICIAL_BUSINESS and b.status == OR.REJECTED \
            and b.actions.filter(action="record_disapproval").exists():
        return "Disapproved by the Governor"
    return _done(b, returned=RETURNED_TO_FILER)


def _date_change(d):
    from leave.models import LeaveApplication as LA

    o = Offices([d.employee])
    if d.status == d.SUBMITTED and d.kind == d.KIND_LEAVE and o.is_coh \
            and d.leave_application.route == LA.ROUTE_REGULAR:
        return waiting(HR)
    return _chain(d.status, o)


def _out_on_pass(p):
    o = Offices([p.employee])
    if p.status == p.SUBMITTED:
        return waiting(HR if p.recorded_only else o.first)
    if p.status == p.ENDORSED:
        return waiting(o.ao if p.kind == p.ORDINARY else COH)
    return None


def _job_order(j):
    """Job Order (joborders app): office head notes, AO approves, GSU / ICTU assigns, the office confirms."""
    if j.status == j.FILED:
        return waiting("Office Head")
    if j.status == j.ENDORSED:
        return waiting(Offices([j.employee]).ao if j.employee_id else AO)
    if j.status == j.APPROVED:
        return waiting(j.service_type.get_receiving_office_display())
    if j.status == j.DONE:
        return "Done, waiting: office confirmation"
    return None


def _vehicle_request(v):
    """Vehicles (Phase 2): office head notes and the AO approves a trip with no traveller; the Dispatcher
    assigns; the trip is then recorded. An ambulance trip (veh-2) is recorded after the fact and the AO notes it."""
    if v.is_ambulance:
        if v.status == v.OUT:
            return "On the trip"
        if v.ao_noted_at is None and v.status == v.NOT_SERVED:
            return "Ambulance not available, waiting: AO to note"
        if v.ao_noted_at is None and v.status == v.COMPLETED:
            return "Completed, waiting: AO to note"
        return None
    if v.status == v.FILED:
        return waiting("Office Head")
    if v.status == v.NOTED:
        return waiting(Offices([v.employee]).ao)
    if v.status == v.APPROVED:
        return waiting("Dispatcher")
    if v.status == v.ASSIGNED:
        return "Assigned, waiting to leave"
    if v.status == v.OUT:
        return "On the trip"
    return None


def _handler(obj):
    from attendance.models import AttendanceCorrectionRequest
    from cto.models import CTOClaim, CTOUsageApplication
    from datechange.models import DateChangeRequest
    from exchange.models import DutyExchangeRequest
    from leave.models import LeaveApplication
    from official_requests.models import OfficialRequest, OfficialRequestBatch
    from joborders.models import JobOrder
    from vehicles.models import VehicleRequest
    from outonpass.models import OutOnPass

    return {VehicleRequest: _vehicle_request, JobOrder: _job_order, LeaveApplication: _leave, CTOUsageApplication: _cto_use, CTOClaim: _cto_claim,
            DutyExchangeRequest: _exchange, AttendanceCorrectionRequest: _correction,
            OfficialRequest: _official, OfficialRequestBatch: _batch, DateChangeRequest: _date_change,
            OutOnPass: _out_on_pass}.get(type(obj))


def pending_stage(obj):
    """'Waiting: ...' while the request waits at an approval step; else None."""
    handler = _handler(obj)
    return handler(obj) if handler else None


def stage_label(obj):
    """The status as shown everywhere: the pending stage, or the finished wording."""
    stage = pending_stage(obj)
    if stage:
        return stage
    from cto.models import CTOClaim
    from official_requests.models import OfficialRequest, OfficialRequestBatch

    if isinstance(obj, OfficialRequestBatch):
        return _batch_done(obj)
    if isinstance(obj, OfficialRequest) and obj.batch_id:
        return _batch_done(obj.batch) if obj.status == obj.batch.status else _done(obj, RETURNED_TO_FILER)
    if isinstance(obj, CTOClaim) and obj.is_exception():
        return _done(obj, returned=RETURNED_TO_FILER)
    return _done(obj)
