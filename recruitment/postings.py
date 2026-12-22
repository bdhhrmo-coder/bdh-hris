"""Notice of Vacancy (BDH-ADM-HR-01F02), Recruitment Phase 2 (CLAUDE.md §29).

HR (HR Processor or HR Administrator) prepares the notice from a request that has finished its route (COSP:
filed by HR; plantilla: approved by the Capitol). The COH approves it in Kaagapay (owner decision P2,
2026-12-22) or returns it with a remark. An HR Administrator may cancel it with a reason.

Open or closed is worked out from the dates, never stored, so nothing needs a daily job. A posting period
shorter than the Merit Selection Plan's minimum (settings.RECRUITMENT_RULES["MIN_POSTING_DAYS"], 15 calendar
days) is warned, never blocked: the COH decides.
"""

from datetime import date, timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from accounts.models import RoleAssignment as R
from leave.permissions import employees_with_role
from notifications.services import notify

from . import requests as RQ
from .models import DOCUMENTS, DEFAULT_DOCUMENTS, RecruitmentRequest as RR, VacancyPosting as VP, VacancyPostingAction

FORM_CODE = "BDH-ADM-HR-01F02"
TEXT_FIELDS = ["position_title", "item_no", "salary_grade", "salary", "benefits", "qs_education", "qs_experience",
               "qs_training", "qs_eligibility", "qs_certification", "general_function", "duties", "other_documents",
               "how_to_apply"]
LIMITS = {"position_title": 150, "item_no": 50, "salary_grade": 10, "salary": 80, "other_documents": 300}
EDITABLE = (VP.DRAFT, VP.RETURNED)


def rules():
    return settings.RECRUITMENT_RULES


# --- who ----------------------------------------------------------------------------------------------

def sees_postings(acting):
    """HR, the AO, the COH (view-only OIC cover included) and the HRMPSB secretariat."""
    from .plantilla import sees_list

    return sees_list(acting)


def may_prepare(acting):
    return RQ.is_hr(acting)


def may_edit(acting, p):
    return p.status in EDITABLE and may_prepare(acting)


def may_approve(acting, user, p):
    """The COH (an OIC for the COH included); never on a notice they prepared."""
    return (p.status == VP.FOR_APPROVAL and acting is not None and acting.has_role(R.CHIEF_OF_HOSPITAL)
            and p.prepared_by_id != acting.pk
            and not p.actions.filter(acted_by=user, action__in=("create", "edit", "submit", "resubmit")).exists())


def may_cancel(acting, p):
    return p.status != VP.CANCELLED and acting is not None and acting.has_role(R.HR_ADMINISTRATOR)


def request_ready(r):
    """A request may be posted once its route is finished and it has no posting that is not cancelled."""
    return r.status == RQ.FINAL[r.track] and not r.postings.exclude(status=VP.CANCELLED).exists()


def ready_requests():
    done = [r for r in RR.objects.filter(status__in=set(RQ.FINAL.values())).select_related("item", "section")
            .order_by("-filed_at") if r.status == RQ.FINAL[r.track]]
    live = set(VP.objects.exclude(status=VP.CANCELLED).values_list("request_id", flat=True))
    return [r for r in done if r.pk not in live]


# --- status words ----------------------------------------------------------------------------------------

def period_days(p):
    return (p.closing_date - p.posted_on).days + 1


def short_warning(p_or_dates):
    posted, closing = (p_or_dates.posted_on, p_or_dates.closing_date) if hasattr(p_or_dates, "posted_on") \
        else p_or_dates
    if not posted or not closing or closing < posted:
        return ""
    days = (closing - posted).days + 1
    least = rules()["MIN_POSTING_DAYS"]
    if days < least:
        return (f"The posting period is {days} calendar day{'s' if days != 1 else ''}. The BDH Merit Selection "
                f"Plan asks for at least {least}.")
    return ""


def is_open(p, today=None):
    today = today or timezone.localdate()
    return p.status == VP.APPROVED and p.posted_on <= today <= p.closing_date


def phase(p, today=None):
    """One status wording for lists and pages."""
    today = today or timezone.localdate()
    if p.status != VP.APPROVED:
        return p.get_status_display()
    if today < p.posted_on:
        return f"Approved, posting starts {p.posted_on:%b %d, %Y}"
    if today <= p.closing_date:
        return f"Open until {p.closing_date:%b %d, %Y}"
    return f"Closed {p.closing_date:%b %d, %Y}"


def badge(p, today=None):
    today = today or timezone.localdate()
    if p.status in (VP.CANCELLED, VP.RETURNED):
        return "badge-not-approved"
    if p.status == VP.APPROVED and today >= p.posted_on:
        return "badge-approved"
    return "badge-pending"


# --- saving -----------------------------------------------------------------------------------------------

def default_apply_text():
    email = rules()["APPLY_EMAIL"]
    where = "personally at the Human Resource Management Unit"
    if email:
        where += f", or by email to {email}"
    return f"Submit your application {where}, on or before the deadline, with the documents listed below."


def prefill(r):
    """Starting values from the request and its plantilla item."""
    today = timezone.localdate()
    item = r.item
    return {
        "position_title": r.position_title, "item_no": item.item_no if item else "",
        "salary_grade": item.salary_grade if item else "", "vacancies": r.workers_needed,
        "duties": r.duties, "qs_education": r.education_req, "how_to_apply": default_apply_text(),
        "documents": list(DEFAULT_DOCUMENTS), "posted_on": today.isoformat(),
        "closing_date": (today + timedelta(days=rules()["MIN_POSTING_DAYS"] - 1)).isoformat(),
    }


def _date(raw):
    if isinstance(raw, date) or raw is None:
        return raw
    try:
        return date.fromisoformat(raw) if raw else None
    except ValueError:
        return None


def clean(r, data):
    errors = []
    out = {}
    for f in TEXT_FIELDS:
        v = (data.get(f) or "").strip()
        out[f] = v[:LIMITS.get(f, 4000)]
    out["position_title"] = " ".join(out["position_title"].split())
    if not out["position_title"]:
        errors.append("Type the position.")
    if not out["qs_education"] and not out["qs_eligibility"]:
        errors.append("Give the qualification standards (at least education or eligibility).")
    if not out["how_to_apply"]:
        errors.append("Say how to submit the application.")
    try:
        n = int(data.get("vacancies") or 0)
    except (TypeError, ValueError):
        n = 0
    most = r.workers_needed if r.track == RR.COSP else 1
    if not 1 <= n <= most:
        errors.append(f"Number of vacancies must be from 1 to {most} (as approved in {r.reference}).")
    docs = data.get("documents") or []
    out["documents"] = [k for k, _ in DOCUMENTS if k in docs]
    if not out["documents"] and not out["other_documents"]:
        errors.append("Tick at least one document required.")
    posted, closing = _date(data.get("posted_on")), _date(data.get("closing_date"))
    if posted is None or closing is None:
        errors.append("Enter when the posting starts and the deadline for submission.")
    elif closing < posted:
        errors.append("The deadline cannot be before the posting starts.")
    out.update(vacancies=n, posted_on=posted, closing_date=closing, section=r.section)
    if errors:
        raise ValidationError(errors)
    return out


def _log(p, user, action, notes=""):
    VacancyPostingAction.objects.create(posting=p, action=action, notes=(notes or "")[:500], acted_by=user)


def _url(p):
    return reverse("recruitment:posting", args=[p.pk])


def _next_vacancy_id():
    prefix = f"VAC-{timezone.localdate().year}-"
    last = VP.objects.filter(vacancy_id__startswith=prefix).order_by("-vacancy_id").values_list(
        "vacancy_id", flat=True).first()
    n = int(last.rsplit("-", 1)[1]) + 1 if last else 1
    return f"{prefix}{n:03d}"


@transaction.atomic
def create(acting, user, r, data, submit=False):
    if not may_prepare(acting):
        raise ValidationError("HR prepares the Notice of Vacancy.")
    r = RR.objects.select_for_update().get(pk=r.pk)
    if not request_ready(r):
        raise ValidationError(f"{r.reference} cannot be posted: its route is not finished or it already has a "
                              "Notice of Vacancy.")
    fields = clean(r, data)
    p = VP.objects.create(vacancy_id=_next_vacancy_id(), request=r, prepared_by=acting, **fields)
    _log(p, user, "create")
    if submit:
        _submit(p, user, "submit")
    return p


@transaction.atomic
def update(acting, user, p, data, submit=False):
    p = VP.objects.select_for_update().get(pk=p.pk)
    if not may_edit(acting, p):
        raise ValidationError("Only HR edits a draft or a returned notice.")
    for k, v in clean(p.request, data).items():
        setattr(p, k, v)
    was_returned = p.status == VP.RETURNED
    p.save()
    _log(p, user, "edit")
    if submit:
        _submit(p, user, "resubmit" if was_returned else "submit")
    return p


def _submit(p, user, action):
    p.status = VP.FOR_APPROVAL
    p.save(update_fields=["status"])
    _log(p, user, action, short_warning(p))
    coh = [e for e in employees_with_role(R.CHIEF_OF_HOSPITAL) if e.pk != p.prepared_by_id]
    notify(coh, f"Notice of Vacancy {p.vacancy_id} ({p.position_title}) is waiting for your approval.", _url(p))


@transaction.atomic
def decide(acting, user, p, action, remark=""):
    p = VP.objects.select_for_update().get(pk=p.pk)
    remark = " ".join((remark or "").split())
    if not may_approve(acting, user, p):
        raise ValidationError("This Notice of Vacancy is not waiting for you.")
    today = timezone.localdate()
    if action == "approve":
        if p.closing_date < today:
            raise ValidationError("The deadline has passed. Return it so HR can set new dates.")
        p.status = VP.APPROVED
        moved = p.posted_on < today
        if moved:
            old = p.posted_on
            p.posted_on = today
        p.save(update_fields=["status", "posted_on"])
        _log(p, user, "approve", remark)
        if moved:
            _log(p, user, "start_moved", f"{old:%b %d, %Y} -> {today:%b %d, %Y}. " + short_warning(p))
        notify(p.prepared_by, f"Notice of Vacancy {p.vacancy_id} was approved by the COH. Post it from "
                              f"{p.posted_on:%b %d, %Y}.", _url(p))
    elif action == "return":
        if not remark:
            raise ValidationError("Type a remark first. Nothing was changed.")
        p.status = VP.RETURNED
        p.save(update_fields=["status"])
        _log(p, user, "return", remark)
        notify(p.prepared_by, f"Notice of Vacancy {p.vacancy_id} was returned: {remark}", _url(p))
    else:
        raise ValidationError("Unknown action.")
    return p


@transaction.atomic
def cancel(acting, user, p, reason):
    p = VP.objects.select_for_update().get(pk=p.pk)
    reason = " ".join((reason or "").split())
    if not may_cancel(acting, p):
        raise ValidationError("Only an HR Administrator cancels a Notice of Vacancy.")
    if not reason:
        raise ValidationError("Type the reason for cancelling.")
    p.status = VP.CANCELLED
    p.save(update_fields=["status"])
    _log(p, user, "cancel", reason)
    return p


def waiting_for(acting, user):
    if acting is None or not acting.has_role(R.CHIEF_OF_HOSPITAL):
        return []
    return [p for p in VP.objects.filter(status=VP.FOR_APPROVAL).select_related("request", "section")
            if may_approve(acting, user, p)]


def waiting_count(acting, user):
    return len(waiting_for(acting, user))


def approval_stamp(p):
    """The COH's approval for the printout: (name, position, when) or None."""
    a = p.actions.filter(action="approve").select_related("acted_by").order_by("-acted_at").first()
    if a is None:
        return None
    emp = getattr(a.acted_by, "employee", None)
    return {"name": _display(emp) if emp else a.acted_by.get_username(), "position": getattr(emp, "position", ""),
            "when": timezone.localtime(a.acted_at)}


def _display(e):
    """'Jose M. Garcia' for printing (first name, middle initial, surname, extension)."""
    parts = [e.first_name, (e.middle_name[:1] + ".") if e.middle_name else "", e.surname, e.name_extension]
    return " ".join(p for p in parts if p)


def addressees():
    """Letter of application: to the COH, through the AO (current holders; nothing is typed in the code)."""
    def first(role):
        e = next(iter(employees_with_role(role)), None)
        return {"name": _display(e), "position": e.position} if e else None
    return first(R.CHIEF_OF_HOSPITAL), first(R.ADMINISTRATIVE_OFFICER)
