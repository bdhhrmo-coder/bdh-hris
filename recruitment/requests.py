"""Recruitment requests: who files, the route, and each step (CLAUDE.md §29).

A vacancy on the plantilla list authorizes nothing (plan FR-03): recruitment starts only from an approved
request. Plantilla: BDH's steps end with the COH, then HR records that it went to the Capitol and what the
Capitol did (D2: the Governor appoints). COSP: decided inside BDH.

The route is the table ROUTES below (one line per step), so a change the owner decides is a one-line change.
Rules shared with every other module: nobody acts on a request they filed; nobody acts at two steps of the
same cycle; a return or a disapproval needs a remark; a returned request is corrected and resubmitted, and
starts again from the first step.
"""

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

# (action, role that acts, status after it). Owner decisions of 2026-12-14 (see CLAUDE.md §29).
ROUTES = {
    RR.PLANTILLA: [("endorse", R.HR_ADMINISTRATOR, RR.ENDORSED), ("recommend", R.ADMINISTRATIVE_OFFICER, RR.RECOMMENDED),
                   ("approve", R.CHIEF_OF_HOSPITAL, RR.APPROVED)],  # owner decision 2026-12-14
    RR.COSP: [("endorse", R.HR_ADMINISTRATOR, RR.ENDORSED), ("recommend", R.ADMINISTRATIVE_OFFICER, RR.RECOMMENDED),
              ("approve", R.CHIEF_OF_HOSPITAL, RR.APPROVED)],
}
ROLE_WORD = {R.HR_ADMINISTRATOR: "HR Administrator", R.ADMINISTRATIVE_OFFICER: "AO", R.CHIEF_OF_HOSPITAL: "COH",
             R.HR_PROCESSOR: "HR"}

LIVE = [RR.SUBMITTED, RR.ENDORSED, RR.RECOMMENDED, RR.APPROVED, RR.FORWARDED, RR.CAPITOL_APPROVED, RR.RETURNED]
IN_CHAIN = [RR.SUBMITTED, RR.ENDORSED, RR.RECOMMENDED]
FINAL = {RR.PLANTILLA: RR.CAPITOL_APPROVED, RR.COSP: RR.APPROVED}


# --- who ----------------------------------------------------------------------------------------------

def is_hr(acting):
    return acting is not None and (acting.has_role(R.HR_PROCESSOR) or acting.has_role(R.HR_ADMINISTRATOR))


def cosp_sections(acting):
    """Sections where this person is the section head (a Supervisor line scoped to the whole section)."""
    if acting is None:
        return []
    return [ra.section for ra in acting.active_role_assignments().filter(
        role=R.SUPERVISOR, section__isnull=False, unit__isnull=True).select_related("section")]


def may_prepare(acting, track=RR.PLANTILLA):
    if track == RR.PLANTILLA:
        return is_hr(acting)
    return bool(cosp_sections(acting))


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
    secs = [s.pk for s in cosp_sections(acting)]
    return Q(filed_by=acting) | Q(track=RR.COSP, section_id__in=secs)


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


def may_record_capitol(acting, r):
    """HR records what happened at the Capitol; never on a request they filed."""
    return (r.track == RR.PLANTILLA and r.status in (RR.APPROVED, RR.FORWARDED) and is_hr(acting)
            and r.filed_by_id != acting.pk)


def may_edit(acting, r):
    return acting is not None and r.filed_by_id == acting.pk and r.status in (RR.SUBMITTED, RR.RETURNED) and (
        r.status == RR.RETURNED or not r.actions.exclude(action__in=("file", "resubmit")).exists())


def may_cancel(acting, r):
    if acting is None or r.status not in LIVE or r.status in (RR.CAPITOL_APPROVED,):
        return False
    if r.track == RR.COSP and r.status == RR.APPROVED:
        return False
    return r.filed_by_id == acting.pk or acting.has_role(R.HR_ADMINISTRATOR)


def stage_text(r):
    step = next_step(r)
    if step:
        return f"Waiting: {ROLE_WORD[step[1]]}"
    if r.track == RR.PLANTILLA and r.status == RR.APPROVED:
        return "Approved by the COH, waiting: HR to forward to the Capitol"
    if r.status == RR.FORWARDED:
        return "Forwarded to the Capitol"
    if r.status == RR.RETURNED:
        return "Returned to the filer"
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


def clean_fields(acting, track, data, existing=None):
    """Check and normalize what was typed. Returns a dict of model fields."""
    errors = []
    just = (data.get("justification") or "").strip()
    if not just:
        errors.append("Say why the post must be filled.")
    out = {"justification": just[:4000]}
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
            out.update(item=item, section=item.section, position_title=item.position_title, workers_needed=1,
                       funding="", duration_months=None, duties="")
    else:
        sec = data.get("section")
        if sec is None or sec.pk not in {s.pk for s in cosp_sections(acting)}:
            errors.append("Choose your own section.")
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
        funding = data.get("funding") or ""
        if funding not in dict(RR.FUNDING_CHOICES):
            errors.append("Choose the funding source.")
        duties = (data.get("duties") or "").strip()
        if not duties:
            errors.append("List the main duties.")
        out.update(item=None, section=sec, position_title=title[:150], workers_needed=n, funding=funding,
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
    elif r.track == RR.PLANTILLA and r.status == RR.APPROVED:
        hr = [e for role in (R.HR_PROCESSOR, R.HR_ADMINISTRATOR) for e in employees_with_role(role)
              if e.pk != r.filed_by_id]
        notify(hr, f"Recruitment request {r.reference} was approved by the COH. Forward it to the Capitol and "
                   "record it.", _url(r))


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
        if r.status == FINAL[r.track]:
            notify(r.filed_by, f"Recruitment request {r.reference} was approved.", _url(r))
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
        if r.status != RR.APPROVED:
            raise ValidationError("Already forwarded.")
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
    for r in RR.objects.filter(status__in=[RR.SUBMITTED, RR.ENDORSED, RR.RECOMMENDED, RR.APPROVED, RR.FORWARDED]
                               ).select_related("item", "section", "filed_by"):
        if may_act(acting, user, r) or may_record_capitol(acting, r):
            out.append(r)
    return out


def waiting_count(acting, user):
    """Internal steps only (HR's Capitol records are a follow-up list, not an approval)."""
    if acting is None:
        return 0
    return sum(1 for r in RR.objects.filter(status__in=IN_CHAIN + [RR.APPROVED]) if may_act(acting, user, r))


def route_text(track):
    verbs = {"endorse": "endorses", "recommend": "recommends", "approve": "approves"}
    parts = ["HR prepares" if track == RR.PLANTILLA else "Section head files"]
    parts += [f"{ROLE_WORD[role]} {verbs[action]}" for action, role, _ in ROUTES[track]]
    if track == RR.PLANTILLA:
        parts.append("HR forwards it to the Capitol and records the Capitol's action")
    return " → ".join(parts) + "."
