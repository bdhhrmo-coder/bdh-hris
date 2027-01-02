"""Recruitment requests: who files, the route, and each step (CLAUDE.md §29).

A vacancy on the plantilla list authorizes nothing (plan FR-03): recruitment starts only from an approved
request. The route follows the Manpower Requisition Form BDH-ADM-HR-01F01 (owner decision P3, 2026-12-22):
the immediate head (unit head or section head) files, the AO recommends, the COH approves, and HR marks it
"Filed" (the form's "For HRS use only" box). Plantilla: HR may also file, for any vacant item; after HR files
it, HR records that it went to the Capitol and what the Capitol did (D2: the Governor appoints). COSP: decided
inside BDH; "Filed" is its last step.

The route is the table ROUTES below (one line per step), so a change the owner decides is a one-line change.
Rules shared with every other module: nobody acts on a request they filed; nobody acts at two steps of the
same cycle; a return or a disapproval needs a remark; a returned request is corrected and resubmitted, and
starts again from the first step.
"""

from datetime import date

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from accounts.models import RoleAssignment as R
from accounts.one_at_a_time import lock_numbering
from leave.permissions import employees_with_role
from notifications.services import notify

from .models import PlantillaItem, RecruitmentRequest as RR, RecruitmentRequestAction

# (action, role that acts, status after it). Owner decision P3 of 2026-12-22 (F01); see CLAUDE.md §29.
F01_ROUTE = [("recommend", R.ADMINISTRATIVE_OFFICER, RR.RECOMMENDED), ("approve", R.CHIEF_OF_HOSPITAL, RR.APPROVED)]
ROUTES = {RR.PLANTILLA: F01_ROUTE, RR.COSP: F01_ROUTE}
ROLE_WORD = {R.HR_ADMINISTRATOR: "HR Administrator", R.ADMINISTRATIVE_OFFICER: "AO", R.CHIEF_OF_HOSPITAL: "COH",
             R.HR_PROCESSOR: "HR"}

LIVE = [RR.SUBMITTED, RR.RECOMMENDED, RR.APPROVED, RR.FILED, RR.FORWARDED, RR.CAPITOL_APPROVED, RR.RETURNED,
        RR.ON_HOLD]
# F01 "For HRS use only": HR may put a request on hold once the COH approved it (owner 2026-12-23).
HOLDABLE = [RR.APPROVED, RR.FILED, RR.FORWARDED, RR.CAPITOL_APPROVED]
IN_CHAIN = [RR.SUBMITTED, RR.RECOMMENDED]
FINAL = {RR.PLANTILLA: RR.CAPITOL_APPROVED, RR.COSP: RR.FILED}


# --- who ----------------------------------------------------------------------------------------------

def is_hr(acting):
    return acting is not None and (acting.has_role(R.HR_PROCESSOR) or acting.has_role(R.HR_ADMINISTRATOR))


def head_areas(acting):
    """Where this person is the immediate head: [(section, unit or None)] from their Supervisor lines in force
    (a section head: (section, None); a unit head: (the unit's section, unit)). OIC cover counts."""
    if acting is None:
        return []
    out = []
    for ra in acting.active_role_assignments().filter(role=R.SUPERVISOR).select_related("section", "unit__section"):
        if ra.unit_id:
            out.append((ra.unit.section, ra.unit))
        elif ra.section_id:
            out.append((ra.section, None))
    return out


def area_key(section, unit=None):
    return f"u{unit.pk}" if unit else f"s{section.pk}"


def area_label(section, unit=None):
    return f"{unit.name}, {section}" if unit else str(section)


def head_sections(acting):
    return {sec.pk for sec, _ in head_areas(acting)}


def may_prepare(acting, track=RR.PLANTILLA):
    if track == RR.PLANTILLA:
        return is_hr(acting) or bool(head_areas(acting))
    return bool(head_areas(acting))


def may_prepare_any(acting):
    return may_prepare(acting, RR.PLANTILLA) or may_prepare(acting, RR.COSP)


def sees_all(acting):
    """HR, the AO, the COH (view-only OIC cover included) and the HRMPSB secretariat see every request."""
    return acting is not None and any(acting.has_role(r, viewing=True) for r in (
        R.HR_PROCESSOR, R.HR_ADMINISTRATOR, R.ADMINISTRATIVE_OFFICER, R.CHIEF_OF_HOSPITAL, R.HRMPSB_SECRETARIAT))


def visible_q(acting):
    if acting is None:
        return Q(pk__in=[])
    if sees_all(acting):
        return Q()
    areas = head_areas(acting)
    secs = [s.pk for s, u in areas if u is None]
    units = [u.pk for s, u in areas if u is not None]
    return Q(filed_by=acting) | Q(section_id__in=secs) | Q(unit_id__in=units)


def may_view(acting, r):
    return RR.objects.filter(visible_q(acting), pk=r.pk).exists()


# --- the route ----------------------------------------------------------------------------------------

def next_step(r):
    """(action, role, resulting status) of the step waiting now, or None."""
    route = ROUTES[r.track]
    done = [RR.SUBMITTED] + [s[2] for s in route]
    if r.status not in done[:-1]:
        return None
    return route[done.index(r.status)]


def _cycle_actor_ids(r):
    """Users who acted at a step of the current cycle (since it was last filed or resubmitted)."""
    acts = list(r.actions.order_by("acted_at", "pk"))
    start = max((i for i, a in enumerate(acts) if a.action in ("file", "resubmit")), default=0)
    return {a.acted_by_id for a in acts[start:] if a.action in ("endorse", "recommend", "approve")}


def may_act(acting, user, r):
    step = next_step(r)
    if step is None or acting is None or r.filed_by_id == acting.pk:
        return False
    if user.pk in _cycle_actor_ids(r):
        return False
    return acting.has_role(step[1])


def may_mark_filed(acting, user, r):
    """HR marks an approved request "Filed" (F01, For HRS use only); never on a request they filed or acted on."""
    return (r.status == RR.APPROVED and is_hr(acting) and r.filed_by_id != acting.pk
            and user.pk not in _cycle_actor_ids(r))


def may_hold(acting, user, r):
    """HR puts a request on hold (F01, For HRS use only): after COH approval, before a Notice of Vacancy is
    prepared; never on a request they filed or acted on in this cycle."""
    return (r.status in HOLDABLE and is_hr(acting) and r.filed_by_id != acting.pk
            and user.pk not in _cycle_actor_ids(r) and not r.postings.exclude(status="CANCELLED").exists())


def may_release(acting, r):
    return r.status == RR.ON_HOLD and is_hr(acting) and r.filed_by_id != acting.pk


def may_record_capitol(acting, r):
    """HR records what happened at the Capitol; never on a request they filed."""
    return (r.track == RR.PLANTILLA and r.status in (RR.FILED, RR.FORWARDED) and is_hr(acting)
            and r.filed_by_id != acting.pk)


def may_edit(acting, r):
    return acting is not None and r.filed_by_id == acting.pk and r.status in (RR.SUBMITTED, RR.RETURNED) and (
        r.status == RR.RETURNED or not r.actions.exclude(action__in=("file", "resubmit")).exists())


def may_cancel(acting, r):
    if acting is None or r.status not in LIVE or r.status == FINAL[r.track]:
        return False
    return r.filed_by_id == acting.pk or acting.has_role(R.HR_ADMINISTRATOR)


def stage_text(r):
    step = next_step(r)
    if step:
        return f"Waiting: {ROLE_WORD[step[1]]}"
    if r.status == RR.APPROVED:
        return "Approved by the COH, waiting: HR to file"
    if r.track == RR.PLANTILLA and r.status == RR.FILED:
        return "Filed by HR, waiting: HR to forward to the Capitol"
    if r.status == RR.FORWARDED:
        return "Forwarded to the Capitol"
    if r.status == RR.RETURNED:
        return "Returned to the filer"
    if r.status == RR.ON_HOLD:
        return "On hold (HR)"
    return r.get_status_display()


# --- checks and saving ----------------------------------------------------------------------------------

def live_request_for(item):
    """A live request filed for this vacancy (on or after the date the item became vacant), if any."""
    qs = item.requests.filter(status__in=LIVE)
    if item.vacant_since:
        qs = qs.filter(filed_at__date__gte=item.vacant_since)
    return qs.order_by("-pk").first()


def open_request_by_item():
    out = {}
    for r in RR.objects.filter(status__in=LIVE, item__isnull=False).select_related("item").order_by("pk"):
        if r.item.vacant_since and r.filed_at.date() >= r.item.vacant_since:
            out[r.item_id] = r
    return out


def _next_reference():
    year = timezone.localdate().year
    lock_numbering("REC")
    prefix = f"REC-{year}-"
    last = RR.objects.filter(reference__startswith=prefix).order_by("-reference").values_list("reference", flat=True).first()
    n = int(last.rsplit("-", 1)[1]) + 1 if last else 1
    return f"{prefix}{n:04d}"


def _area_for(acting, key):
    for sec, unit in head_areas(acting):
        if area_key(sec, unit) == key:
            return sec, unit
    return None, None


def _choice(data, name, choices):
    v = data.get(name) or ""
    return v if v in dict(choices) else ""


def clean_fields(acting, track, data, existing=None):
    """Check and normalize what was typed. Returns a dict of model fields. F01 items: date required, reason,
    nature, employee replaced, mode of hiring, duties, education, preferred qualifications, justification
    (the form lets a replacement skip duties to justification)."""
    errors = []
    today = timezone.localdate()
    filed_on = timezone.localtime(existing.filed_at).date() if existing else today
    out = {}
    req_date = data.get("date_required")
    if isinstance(req_date, str):
        try:
            req_date = date.fromisoformat(req_date) if req_date else None
        except ValueError:
            req_date = None
    if req_date is None:
        errors.append("Enter the date the post is required.")
    elif req_date < filed_on:
        errors.append("The date required cannot be before the date filed.")
    reason = _choice(data, "vacancy_reason", RR.REASON_CHOICES)
    reason_other = " ".join((data.get("vacancy_reason_other") or "").split())[:150]
    if not reason:
        errors.append("Choose the reason for the vacancy.")
    elif reason == "OTHER" and not reason_other:
        errors.append("Say the other reason for the vacancy.")
    nature = _choice(data, "nature", RR.NATURE_CHOICES)
    if not nature:
        errors.append("Choose the nature of the request (new, replacement or additional).")
    replaces = " ".join((data.get("replaces_name") or "").split())[:150]
    if nature == RR.NATURE_REPLACEMENT and not replaces:
        errors.append("Type the name of the employee to replace.")
    mode = _choice(data, "hiring_mode", RR.MODE_CHOICES)
    if not mode:
        errors.append("Choose the recommended mode of hiring.")
    just = (data.get("justification") or "").strip()
    duties = (data.get("duties") or "").strip()
    if nature != RR.NATURE_REPLACEMENT and not just:
        errors.append("Give the justification for the request.")
    out.update(date_required=req_date, vacancy_reason=reason, vacancy_reason_other=reason_other if reason == "OTHER" else "",
               nature=nature, replaces_name=replaces if nature == RR.NATURE_REPLACEMENT else "", hiring_mode=mode,
               justification=just[:4000], education_req=(data.get("education_req") or "").strip()[:2000],
               preferred_quals=(data.get("preferred_quals") or "").strip()[:2000])
    if track == RR.PLANTILLA:
        item = data.get("item")
        if item is None:
            errors.append("Choose the plantilla item.")
        else:
            if item.status != PlantillaItem.ACTIVE:
                errors.append(f"Item {item.item_no} is abolished.")
            if item.current is not None:
                errors.append(f"Item {item.item_no} is held by {item.current.employee.full_name}; it is not vacant.")
            other = live_request_for(item)
            if other and (existing is None or other.pk != existing.pk):
                errors.append(f"Item {item.item_no} already has request {other.reference}.")
            if not is_hr(acting) and item.section_id not in head_sections(acting):
                errors.append(f"Item {item.item_no} is not in your section. Ask HR to file it.")
        unit = None
        if item is not None and not is_hr(acting):
            unit = next((u for s, u in head_areas(acting) if s.pk == item.section_id and u is not None), None)
            if any(s.pk == item.section_id and u is None for s, u in head_areas(acting)):
                unit = None  # the section head files for the whole section
        out.update(item=item, section=item.section if item else None, unit=unit,
                   position_title=item.position_title if item else "", workers_needed=1, funding="",
                   duration_months=None, duties=duties[:4000])
    else:
        sec, unit = _area_for(acting, data.get("area") or "")
        if sec is None:
            errors.append("Choose your own section or unit.")
        title = " ".join((data.get("position_title") or "").split())
        if not title:
            errors.append("Type the position.")
        try:
            n = int(data.get("workers_needed") or 0)
        except ValueError:
            n = 0
        if not 1 <= n <= 50:
            errors.append("Number needed must be from 1 to 50.")
        try:
            months = int(data.get("duration_months") or 0)
        except ValueError:
            months = 0
        if not 1 <= months <= 12:
            errors.append("Contract length must be from 1 to 12 months.")
        funding = _choice(data, "funding", RR.FUNDING_CHOICES)
        if not funding:
            errors.append("Choose the funding source.")
        if nature != RR.NATURE_REPLACEMENT and not duties:
            errors.append("List the main duties.")
        out.update(item=None, section=sec, unit=unit, position_title=title[:150], workers_needed=n, funding=funding,
                   duration_months=months, duties=duties[:4000])
    if errors:
        raise ValidationError(errors)
    return out


def _log(r, user, action, notes=""):
    RecruitmentRequestAction.objects.create(request=r, action=action, resulting_status=r.status,
                                            notes=(notes or "")[:500], acted_by=user)


def _url(r):
    return reverse("recruitment:request", args=[r.pk])


def _notify_next(r):
    step = next_step(r)
    if step:
        who = [e for e in employees_with_role(step[1]) if e.pk != r.filed_by_id]
        notify(who, f"Recruitment request {r.reference} ({r.position_title}) is waiting for you.", _url(r))
    elif r.status == RR.APPROVED:
        hr = [e for role in (R.HR_PROCESSOR, R.HR_ADMINISTRATOR) for e in employees_with_role(role)
              if e.pk != r.filed_by_id]
        then = " Then forward it to the Capitol and record it." if r.track == RR.PLANTILLA else ""
        notify(list({e.pk: e for e in hr}.values()),
               f"Recruitment request {r.reference} was approved by the COH. Mark it filed.{then}", _url(r))


@transaction.atomic
def file_request(acting, user, track, data):
    if not may_prepare(acting, track):
        raise ValidationError("You cannot file this kind of recruitment request.")
    fields = clean_fields(acting, track, data)
    r = RR.objects.create(reference=_next_reference(), track=track, filed_by=acting, **fields)
    _log(r, user, "file")
    _notify_next(r)
    return r


@transaction.atomic
def edit_request(acting, user, r, data):
    if not may_edit(acting, r):
        raise ValidationError("Only the filer edits a request, before anyone acts or after it is returned.")
    fields = clean_fields(acting, r.track, data, existing=r)
    for k, v in fields.items():
        setattr(r, k, v)
    resubmit = r.status == RR.RETURNED
    r.status = RR.SUBMITTED
    r.forwarded_on, r.forward_ref, r.capitol_on, r.capitol_ref = None, "", None, ""
    r.save()
    _log(r, user, "resubmit" if resubmit else "edit")
    if resubmit:
        _notify_next(r)
    return r


@transaction.atomic
def act(acting, user, r, action, remark=""):
    r = RR.objects.select_for_update().get(pk=r.pk)
    remark = " ".join((remark or "").split())
    if not may_act(acting, user, r):
        raise ValidationError("This request is not waiting for you.")
    step = next_step(r)
    if action == step[0]:
        if r.track == RR.PLANTILLA and r.item and r.item.current is not None:
            raise ValidationError(f"Item {r.item.item_no} now has a holder; it is no longer vacant. Return or "
                                  "cancel the request.")
        r.status = step[2]
        r.save(update_fields=["status"])
        _log(r, user, action, remark)
        _notify_next(r)
        if r.status == RR.APPROVED:
            notify(r.filed_by, f"Recruitment request {r.reference} was approved by the COH.", _url(r))
    elif action in ("return", "reject"):
        if not remark:
            raise ValidationError("Type a remark first. Nothing was changed.")
        r.status = RR.RETURNED if action == "return" else RR.REJECTED
        r.save(update_fields=["status"])
        _log(r, user, action, remark)
        word = "returned" if action == "return" else "disapproved"
        notify(r.filed_by, f"Recruitment request {r.reference} was {word}: {remark}", _url(r))
    else:
        raise ValidationError("Unknown action.")
    return r


@transaction.atomic
def mark_filed(acting, user, r, remark=""):
    r = RR.objects.select_for_update().get(pk=r.pk)
    if not may_mark_filed(acting, user, r):
        raise ValidationError("Only HR marks an approved request filed, never one they filed or acted on.")
    r.status = RR.FILED
    r.save(update_fields=["status"])
    _log(r, user, "mark_filed", " ".join((remark or "").split()))
    if r.track == RR.COSP:
        notify(r.filed_by, f"Recruitment request {r.reference} was filed by HR.", _url(r))
    return r


@transaction.atomic
def hold(acting, user, r, reason):
    r = RR.objects.select_for_update().get(pk=r.pk)
    reason = " ".join((reason or "").split())
    if not may_hold(acting, user, r):
        raise ValidationError("HR puts a request on hold after the COH approved it and before a Notice of "
                              "Vacancy is prepared, never one they filed or acted on.")
    if not reason:
        raise ValidationError("Type the reason for the hold. Nothing was changed.")
    r.held_from, r.status = r.status, RR.ON_HOLD
    r.save(update_fields=["status", "held_from"])
    _log(r, user, "hold", reason)
    notify(r.filed_by, f"Recruitment request {r.reference} was put on hold by HR: {reason}", _url(r))
    return r


@transaction.atomic
def release(acting, user, r, remark):
    r = RR.objects.select_for_update().get(pk=r.pk)
    remark = " ".join((remark or "").split())
    if not may_release(acting, r):
        raise ValidationError("Only HR takes a request off hold, never one they filed.")
    if not remark:
        raise ValidationError("Type why the hold ends. Nothing was changed.")
    if r.track == RR.PLANTILLA and r.item and r.item.current is not None:
        raise ValidationError(f"Item {r.item.item_no} now has a holder; it is no longer vacant. Cancel the "
                              "request instead.")
    r.status, r.held_from = r.held_from or RR.APPROVED, ""
    r.save(update_fields=["status", "held_from"])
    _log(r, user, "release", remark)
    notify(r.filed_by, f"Recruitment request {r.reference} is no longer on hold: {remark}", _url(r))
    return r


@transaction.atomic
def record_capitol(acting, user, r, action, on_date, reference="", remark=""):
    r = RR.objects.select_for_update().get(pk=r.pk)
    if not may_record_capitol(acting, r):
        raise ValidationError("Only HR records the Capitol steps, never on a request they filed.")
    reference = " ".join((reference or "").split())[:120]
    remark = " ".join((remark or "").split())
    if on_date is None:
        raise ValidationError("Enter the date.")
    if on_date > timezone.localdate():
        raise ValidationError("The date cannot be in the future.")
    if action == "forward":
        if r.status != RR.FILED:
            raise ValidationError("Mark it filed first." if r.status == RR.APPROVED else "Already forwarded.")
        approved = r.actions.filter(action="approve").order_by("-acted_at").first()
        if approved and on_date < timezone.localtime(approved.acted_at).date():
            raise ValidationError("The date sent cannot be before the COH approved it.")
        r.status, r.forwarded_on, r.forward_ref = RR.FORWARDED, on_date, reference
        notes = f"Sent {on_date:%b %d, %Y}" + (f", ref. {reference}" if reference else "")
    else:
        if r.status != RR.FORWARDED:
            raise ValidationError("Record first that it was forwarded to the Capitol.")
        if r.forwarded_on and on_date < r.forwarded_on:
            raise ValidationError("The Capitol's date cannot be before the date it was forwarded.")
        if action == "capitol_approve":
            r.status = RR.CAPITOL_APPROVED
        elif action in ("capitol_return", "capitol_reject"):
            if not remark:
                raise ValidationError("Type what the Capitol said. Nothing was changed.")
            r.status = RR.RETURNED if action == "capitol_return" else RR.REJECTED
        else:
            raise ValidationError("Unknown action.")
        r.capitol_on, r.capitol_ref = on_date, reference
        notes = f"{on_date:%b %d, %Y}" + (f", ref. {reference}" if reference else "") + (f": {remark}" if remark else "")
    r.save()
    _log(r, user, action, notes)
    if action != "forward":
        notify(r.filed_by, f"Recruitment request {r.reference}: {RecruitmentRequestAction.LABELS[action]}.", _url(r))
    return r


@transaction.atomic
def cancel(acting, user, r, reason):
    reason = " ".join((reason or "").split())
    if not may_cancel(acting, r):
        raise ValidationError("You cannot cancel this request.")
    if not reason:
        raise ValidationError("Type the reason for cancelling.")
    r.status = RR.CANCELLED
    r.save(update_fields=["status"])
    _log(r, user, "cancel", reason)
    if r.filed_by_id != acting.pk:
        notify(r.filed_by, f"Recruitment request {r.reference} was cancelled: {reason}", _url(r))


def waiting_for(acting, user):
    """Requests at a step this person can act on now (internal steps and the Capitol records)."""
    if acting is None:
        return []
    out = []
    for r in RR.objects.filter(status__in=[RR.SUBMITTED, RR.RECOMMENDED, RR.APPROVED, RR.FILED, RR.FORWARDED]
                               ).select_related("item", "section", "unit", "filed_by"):
        if may_act(acting, user, r) or may_mark_filed(acting, user, r) or may_record_capitol(acting, r):
            out.append(r)
    return out


def waiting_count(acting, user):
    """Internal steps, HR's filing included (HR's Capitol records are a follow-up list, not counted)."""
    if acting is None:
        return 0
    return sum(1 for r in RR.objects.filter(status__in=IN_CHAIN + [RR.APPROVED])
               if may_act(acting, user, r) or may_mark_filed(acting, user, r))


def route_text(track):
    verbs = {"endorse": "endorses", "recommend": "recommends", "approve": "approves"}
    parts = ["The immediate head (unit or section head) files" + (" (or HR)" if track == RR.PLANTILLA else "")]
    parts += [f"{ROLE_WORD[role]} {verbs[action]}" for action, role, _ in ROUTES[track]]
    parts.append("HR marks it filed")
    if track == RR.PLANTILLA:
        parts.append("HR forwards it to the Capitol and records the Capitol's action")
    return " → ".join(parts) + "."
