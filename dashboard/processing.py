"""
Processing time per request and per approval step (KPI OP-02 to OP-08).

Nothing new is stored: every request type already keeps an action log with
the date and time of each action and the status it left the request in.
From that log each request is cut into "segments": where it was waiting, from
when, until when.

Where a request waits is read from its status:
    ENDORSE    Unit Head / Supervisor / Chief Nurse endorsement
    VALIDATE   ICTU or HR validation (attendance corrections)
    HR, AO, COH
    REQUESTER  returned for correction, or a duty schedule still a draft  } not BDH
    CONSENT    Exchange of Duty partner's consent                         } office time
    CAPITOL    regular leave / Travel Order at the Provincial Capitol     } (paused)

Rules (plan section 4, OP-03):
  - Time is in working days: the number of Monday-Friday non-holiday dates
    after the day a segment starts, up to and including the day it ends
    (same day = 0). employees.holidays gives the holidays.
  - BDH time = segments at ENDORSE, VALIDATE, HR, AO, COH only.
  - A request is "finished" at BDH's last action: approval, rejection,
    recording, or the COH's recommendation to the Capitol. Cancelled
    requests are left out of processing time.
  - A group Official Request is counted once (the batch), never per line.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta

from django.urls import reverse
from django.utils import timezone

ENDORSE, VALIDATE, HR, AO, COH = "ENDORSE", "VALIDATE", "HR", "AO", "COH"
REQUESTER, CONSENT, CAPITOL = "REQUESTER", "CONSENT", "CAPITOL"
BDH_STEPS = [ENDORSE, VALIDATE, HR, AO, COH]
STEP_LABELS = {ENDORSE: "Endorsement (Unit Head / Supervisor)", VALIDATE: "Validation (ICTU / HR)", HR: "HR",
               AO: "AO", COH: "COH", REQUESTER: "With the requester", CONSENT: "Partner consent",
               CAPITOL: "At the Capitol"}
PAUSED = {REQUESTER, CONSENT, CAPITOL}

# Common status vocabulary -> where the request waits next.
_COMMON = {
    "SUBMITTED": ENDORSE, "ENDORSED_BY_UNIT_HEAD": ENDORSE, "ENDORSED_BY_ONE_UNIT_HEAD": ENDORSE,
    "ENDORSED_BY_SUPERVISOR": HR, "PROCESSED_BY_HR": AO, "RECOMMENDED_BY_AO": COH,
    "RETURNED": REQUESTER, "PENDING_CONSENT": CONSENT,
    "FOR_CAPITOL_APPROVAL": CAPITOL, "FORWARDED_TO_CAPITOL": CAPITOL,
}


# -- working days ----------------------------------------------------------------

class WorkCalendar:
    """Working-day counts with the holidays loaded once."""

    def __init__(self, start, end):
        from employees.holidays import holiday_dates

        self.holidays = holiday_dates(start - timedelta(days=1), end + timedelta(days=1))

    def is_working(self, d):
        return d.weekday() < 5 and d not in self.holidays

    def between(self, a, b):
        """Working days after date a up to and including date b (0 if b <= a)."""
        if b <= a:
            return 0
        n, d = 0, a + timedelta(days=1)
        while d <= b:
            if self.is_working(d):
                n += 1
            d += timedelta(days=1)
        return n


def _local_date(dt):
    return timezone.localtime(dt).date() if timezone.is_aware(dt) else dt.date()


# -- request types ---------------------------------------------------------------

@dataclass
class RequestType:
    code: str
    label: str
    loader: object  # function(since) -> iterable of Track


@dataclass
class Segment:
    step: str
    start: object
    end: object  # None = still waiting

    @property
    def is_open(self):
        return self.end is None


@dataclass
class Track:
    type_code: str
    pk: int
    label: str
    link: str
    employee_ids: set
    section_ids: set
    submitted_at: object
    segments: list = field(default_factory=list)
    finished_at: object = None  # BDH's last action
    outcome: str = ""  # approved / not approved / capitol / cancelled / ""
    returned: bool = False
    returned_at_step: str = ""


def _segments_from_statuses(start, events, status_map, initial, terminal, capitol_statuses=()):
    """events: [(acted_at, resulting_status)] ordered. Returns (segments, finished_at, last_status)."""
    segs, cur, cur_from = [], initial, start
    finished_at = None
    for at, status in events:
        if at < start or not status:
            continue
        if status == cur:
            continue
        segs.append(Segment(status_map.get(cur, REQUESTER if cur == "DRAFT" else cur), cur_from, at))
        if (status in terminal or status in capitol_statuses) and status_map.get(cur) not in PAUSED:
            finished_at = at
        cur, cur_from = status, at
    if cur not in terminal:
        segs.append(Segment(status_map.get(cur, REQUESTER if cur == "DRAFT" else cur), cur_from, None))
    return segs, finished_at, cur


def _merge(segs):
    out = []
    for s in segs:
        if out and out[-1].step == s.step and out[-1].end == s.start:
            out[-1] = Segment(s.step, out[-1].start, s.end)
        else:
            out.append(s)
    return out


def _sections_of(employee_ids, cache):
    out = set()
    for e in employee_ids:
        out |= cache.get(e, set())
    return out


def _section_cache():
    from employees.models import Employee

    cache = defaultdict(set)
    for emp_id, sec_id in Employee.sections.through.objects.values_list("employee_id", "section_id"):
        cache[emp_id].add(sec_id)
    return cache


def _status_tracks(model, action_model, fk, type_code, start_field, url_name, employee_fields, since, sections,
                   initial="SUBMITTED", terminal=("APPROVED", "RECORDED", "REJECTED", "CANCELLED", "APPLIED",
                                                 "CONSENT_DECLINED"),
                   capitol=("FOR_CAPITOL_APPROVAL", "FORWARDED_TO_CAPITOL"), qs=None, extra_map=None,
                   label_fn=str):
    qs = qs if qs is not None else model.objects.all()
    qs = qs.filter(**{f"{start_field}__date__gte": since}) if since else qs
    items = list(qs)
    if not items:
        return []
    ids = [i.pk for i in items]
    events = defaultdict(list)
    returned = defaultdict(list)
    for obj_id, at, status, action in action_model.objects.filter(**{f"{fk}_id__in": ids}).order_by(
            "acted_at", "pk").values_list(f"{fk}_id", "acted_at", "resulting_status", "action"):
        events[obj_id].append((at, status))
        if status == "RETURNED" or action in ("return", "capitol_return"):
            returned[obj_id].append(at)
    status_map = dict(_COMMON)
    status_map.update(extra_map or {})
    tracks = []
    for obj in items:
        start = getattr(obj, start_field)
        if start is None:
            continue
        segs, finished, last = _segments_from_statuses(start, events[obj.pk], status_map, initial, set(terminal),
                                                       set(capitol))
        emp_ids = {getattr(obj, f) for f in employee_fields if getattr(obj, f, None)}
        t = Track(type_code, obj.pk, label_fn(obj), reverse(url_name, args=[obj.pk]), emp_ids,
                  _sections_of(emp_ids, sections), start, _merge(segs), finished)
        t.outcome = _outcome(obj.status if hasattr(obj, "status") else last, capitol)
        if t.outcome == "cancelled":
            t.finished_at = None
        if returned[obj.pk]:
            t.returned = True
            first_return = returned[obj.pk][0]
            before = [s for s in t.segments if s.end == first_return]
            t.returned_at_step = before[0].step if before else ""
        tracks.append(t)
    return tracks


def _outcome(status, capitol):
    if status in ("APPROVED", "RECORDED", "APPLIED"):
        return "approved"
    if status in ("REJECTED", "CONSENT_DECLINED"):
        return "not approved"
    if status in capitol:
        return "capitol"
    if status in ("CANCELLED", "LAPSED"):
        return "cancelled"
    return ""


def _leave(since, sections):
    from leave.models import LeaveApplication, LeaveApplicationAction

    return _status_tracks(LeaveApplication, LeaveApplicationAction, "application", "LEAVE", "submitted_at",
                          "leave:leave_detail", ["employee_id"], since, sections,
                          qs=LeaveApplication.objects.select_related("leave_type"),
                          label_fn=lambda a: f"Leave #{a.pk}")


def _cto_usage(since, sections):
    from cto.models import CTOUsageApplication, CTOUsageApplicationAction

    return _status_tracks(CTOUsageApplication, CTOUsageApplicationAction, "application", "CTO_USE", "submitted_at",
                          "cto:cto_detail", ["employee_id"], since, sections, qs=CTOUsageApplication.standalone(),
                          label_fn=lambda a: f"CTO use #{a.pk}")


def _exchange(since, sections):
    from exchange.models import DutyExchangeRequest, DutyExchangeRequestAction

    return _status_tracks(DutyExchangeRequest, DutyExchangeRequestAction, "request", "EXCHANGE", "filed_at",
                          "exchange:exchange_detail", ["employee_a_id", "employee_b_id"], since, sections,
                          initial="PENDING_CONSENT", label_fn=lambda r: f"Exchange of Duty #{r.pk}")


def _corrections(since, sections):
    from attendance.models import AttendanceCorrectionRequest as R, AttendanceCorrectionRequestAction

    return _status_tracks(R, AttendanceCorrectionRequestAction, "request", "CORRECTION", "submitted_at",
                          "attendance:correction_detail", ["employee_id"], since, sections,
                          extra_map={"SUBMITTED": VALIDATE, "VALIDATED": AO},
                          qs=R.objects.filter(correction_type=R.FORMAL),
                          label_fn=lambda r: f"Attendance correction #{r.pk}")


def _official(since, sections):
    from official_requests.models import OfficialRequest, OfficialRequestAction

    return _status_tracks(OfficialRequest, OfficialRequestAction, "request", "OFFICIAL", "submitted_at",
                          "official_requests:request_detail", ["employee_id"], since, sections,
                          qs=OfficialRequest.objects.filter(batch__isnull=True, recorded_only=False),
                          label_fn=lambda r: f"{r.get_request_type_display()} #{r.pk}")


def _official_batches(since, sections):
    from official_requests.models import OfficialRequest, OfficialRequestBatch, OfficialRequestBatchAction

    tracks = _status_tracks(OfficialRequestBatch, OfficialRequestBatchAction, "batch", "OFFICIAL_GROUP", "filed_at",
                            "official_requests:batch_detail", [], since, sections,
                            label_fn=lambda b: f"Group request #{b.pk}")
    if tracks:
        lines = defaultdict(set)
        for b_id, e_id in OfficialRequest.objects.filter(batch_id__in=[t.pk for t in tracks]).values_list(
                "batch_id", "employee_id"):
            lines[b_id].add(e_id)
        for t in tracks:
            t.employee_ids = lines[t.pk]
            t.section_ids = _sections_of(t.employee_ids, sections)
    return tracks


def _date_changes(since, sections):
    from datechange.models import DateChangeAction, DateChangeRequest

    return _status_tracks(DateChangeRequest, DateChangeAction, "request", "DATE_CHANGE", "submitted_at",
                          "datechange:detail", ["employee_id"], since, sections,
                          label_fn=lambda r: f"Date change #{r.pk}")


def _schedules(since, sections):
    """Duty schedules: the clock starts at the first submission (drafting is the preparer's own time)."""
    from schedules.models import DutySchedule, ScheduleAction

    items = list(DutySchedule.objects.select_related("section", "unit"))
    ids = [s.pk for s in items]
    events = defaultdict(list)
    for obj_id, at, status in ScheduleAction.objects.filter(schedule_id__in=ids).order_by("acted_at", "pk") \
            .values_list("schedule_id", "acted_at", "resulting_status"):
        events[obj_id].append((at, status))
    smap = {"DRAFT": REQUESTER, "SUBMITTED": HR, "REVIEWED": AO, "RECOMMENDED": COH, "APPROVED": HR,
            "RETURNED": REQUESTER}
    tracks = []
    for s in items:
        evs = events[s.pk]
        firsts = [at for at, st in evs if st == "SUBMITTED"]
        if not firsts:
            continue
        start = firsts[0]
        if since and _local_date(start) < since:
            continue
        segs, finished, last = _segments_from_statuses(start, evs, smap, "SUBMITTED", {"RECORDED"})
        # BDH's decision is the COH approval; recording by HR follows.
        approvals = [at for at, st in evs if st == "APPROVED"]
        t = Track("SCHEDULE", s.pk, f"Duty schedule {s.unit or s.section} {s.month:02d}/{s.year}",
                  reverse("schedules:detail", args=[s.pk]), set(), {s.section_id}, start, _merge(segs),
                  approvals[-1] if approvals else None)
        t.outcome = "approved" if s.status in ("APPROVED", "RECORDED") else ""
        t.returned = any(st == "RETURNED" for _, st in evs)
        tracks.append(t)
    return tracks


def _cto_claims(since, sections):
    """CTO claims log the acting step, not a status: the wait before an action
    belongs to the step that acted."""
    from cto.models import CTOClaim, CTOClaimAction

    step_map = {"SUPERVISOR": ENDORSE, "CHIEF_NURSE": ENDORSE, "HR": HR, "AO": AO, "COH": COH}
    claims = list(CTOClaim.objects.filter(is_opening=False).exclude(status="DRAFT"))
    events = defaultdict(list)
    for c_id, at, action, step in CTOClaimAction.objects.filter(claim_id__in=[c.pk for c in claims]).order_by(
            "acted_at", "pk").values_list("claim_id", "acted_at", "action", "step"):
        events[c_id].append((at, action, step))
    tracks = []
    for c in claims:
        evs = events[c.pk]
        submits = [at for at, a, _ in evs if a in ("submit", "resubmit")]
        if not submits:
            continue
        start = submits[0]
        if since and _local_date(start) < since:
            continue
        segs, cur_from, waiting, finished, returned, returned_step = [], start, True, None, False, ""
        for at, action, step in evs:
            if at < start:
                continue
            if action in ("submit", "resubmit"):
                if not waiting:
                    segs.append(Segment(REQUESTER, cur_from, at))
                cur_from, waiting = at, True
            elif action in ("approve", "return", "skip"):
                segs.append(Segment(step_map.get(step, HR), cur_from, at))
                cur_from = at
                if action == "return":
                    waiting = False
                    if not returned:
                        returned, returned_step = True, step_map.get(step, HR)
            elif action in ("cancel", "lapse"):
                break
        if c.status == "PENDING":
            segs.append(Segment(step_map.get(c.current_step, HR), cur_from, None))
        elif c.status == "RETURNED":
            segs.append(Segment(REQUESTER, cur_from, None))
        if c.status == "APPROVED":
            finished = cur_from
        t = Track("CTO_CLAIM", c.pk, f"CTO claim #{c.pk}", reverse("cto:claim_detail", args=[c.pk]),
                  {c.employee_id}, _sections_of({c.employee_id}, sections), start, _merge(segs), finished)
        t.outcome = {"APPROVED": "approved", "CANCELLED": "cancelled", "LAPSED": "cancelled"}.get(c.status, "")
        t.returned, t.returned_at_step = returned, returned_step
        tracks.append(t)
    return tracks


REQUEST_TYPES = [
    RequestType("LEAVE", "Leave", _leave),
    RequestType("CTO_USE", "CTO use", _cto_usage),
    RequestType("CTO_CLAIM", "CTO claim", _cto_claims),
    RequestType("EXCHANGE", "Exchange of Duty", _exchange),
    RequestType("CORRECTION", "Attendance correction", _corrections),
    RequestType("OFFICIAL", "Official Business / Errand / OT", _official),
    RequestType("OFFICIAL_GROUP", "Group Official Request", _official_batches),
    RequestType("DATE_CHANGE", "Date change", _date_changes),
    RequestType("SCHEDULE", "Duty schedule", _schedules),
]
TYPE_LABELS = {t.code: t.label for t in REQUEST_TYPES}


def all_tracks(since=None):
    """Every request (filed on or after `since`, None = all) as a Track."""
    sections = _section_cache()
    out = []
    for rt in REQUEST_TYPES:
        out.extend(rt.loader(since, sections))
    return out


# -- measuring -------------------------------------------------------------------

def bdh_days(track, cal, until=None):
    """Working days the request spent at BDH steps (open segment counts to `until`)."""
    until = until or timezone.now()
    total = 0
    for s in track.segments:
        if s.step in PAUSED:
            continue
        total += cal.between(_local_date(s.start), _local_date(s.end or until))
    return total


def calendar_days(track):
    if track.finished_at is None:
        return None
    return (_local_date(track.finished_at) - _local_date(track.submitted_at)).days


def step_days(track, cal, until=None):
    """{step: working days} summed over the request's visits to each BDH step."""
    until = until or timezone.now()
    out = defaultdict(int)
    for s in track.segments:
        if s.step in PAUSED:
            continue
        out[s.step] += cal.between(_local_date(s.start), _local_date(s.end or until))
    return dict(out)


def open_segment(track):
    return track.segments[-1] if track.segments and track.segments[-1].is_open else None


def median(values):
    v = sorted(values)
    if not v:
        return None
    m = len(v) // 2
    return v[m] if len(v) % 2 else (v[m - 1] + v[m]) / 2


def percentile(values, p):
    """Nearest-rank percentile (p in 0-100)."""
    v = sorted(values)
    if not v:
        return None
    import math

    k = max(1, math.ceil(p / 100 * len(v)))
    return v[k - 1]


def in_scope(track, employee_ids, section_ids):
    """Filter a track to the dashboard's section / staff-group scope (None = everything)."""
    if section_ids is None:
        return True
    if track.section_ids & section_ids:
        return True
    return bool(employee_ids is not None and track.employee_ids & employee_ids)


def aging_bucket(days):
    if days <= 3:
        return "0-3"
    if days <= 7:
        return "4-7"
    if days <= 15:
        return "8-15"
    return "over 15"


AGING_BUCKETS = ["0-3", "4-7", "8-15", "over 15"]


def sla_days(type_code, step, day=None):
    """SLA target (working days) for a type's step or TOTAL; falls back to the
    type's own then the hospital-wide 'ALL' setting. None = not set."""
    from . import store

    for key in (f"sla.{type_code}.{step}", f"sla.ALL.{step}"):
        v = store.get(key, day)
        if v is not None:
            return v
    return None


def today():
    return timezone.localdate()


def window_start(start_date):
    """Requests filed up to a year before the period can still finish in it."""
    return start_date - timedelta(days=366) if isinstance(start_date, date) else None
