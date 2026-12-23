"""Comparative assessment, Recruitment Phase 4 part 1 (CLAUDE.md §29C): panel, conflict of interest (F14),
shortlist and interview schedule (F04), and the panel members' paper ratings (F05) encoded in Kaagapay.

Owner decisions 2026-12-23: panel members rate on the paper F05 and the scores are encoded here; nothing is
rounded until the final total (F19 §5.4.5), so the raw rating is kept at full precision and only shown with two
decimals. The board rules (minimum raters, tie rule, "comparatively at par" range) wait for the recruitment
manual, so this part computes no points, no ranking and no cut-off.

Who: the people who check applications (HR Processors, HR Administrators, the HRMPSB secretariat) set up the
panel, record each F14 and the schedule, and encode the sheets. The AO and the COH view. Nobody records their
own F14 or encodes their own rating sheet, an applicant to the notice cannot sit on its panel, and a member
never rates an applicant they declared a relationship with. A saved rating is locked: a correction needs a
typed reason and a different person from the one who encoded it. Once any sheet is encoded for an
application, its screening can no longer be changed.
"""

from datetime import date, time

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from employees.models import Employee

from . import applications as AP
from .models import (Application as A, ApplicationAction, Interview, PanelMember as PM, PanelRating as PR,
                     Recusal, Screening as S, VacancyPosting as VP, VacancyPostingAction)

CRITERIA = [
    "Communication and Clarity of Expression", "Job Knowledge Applied to Practice", "Judgment and Problem-Solving",
    "Interpersonal Skills and Teamwork", "Work Attitude, Dependability and Reliability",
    "Patient / Client Service Orientation", "Emotional Maturity and Composure",
    # Matrix C only (Division Chief / Executive-Managerial)
    "Decision-Making", "Team Management", "Accountability", "Strategic Thinking",
]


def may_manage(acting):
    return AP.may_encode(acting)


def criteria_for(p):
    """The F05 criteria the posting's interview context asks for (7, or 11 for context C)."""
    if not p.assessment_type:
        return []
    return CRITERIA[:11] if p.assessment_type == VP.TYPE_EXECUTIVE else CRITERIA[:7]


def _clean(v, n):
    return " ".join((v or "").split())[:n]


def _date(raw, label, allow_future=False):
    try:
        d = raw if isinstance(raw, date) else date.fromisoformat(raw or "")
    except ValueError:
        raise ValidationError(f"Enter the {label}.")
    if not allow_future and d > timezone.localdate():
        raise ValidationError(f"The {label} cannot be in the future.")
    return d


def _time(raw, label, required=True):
    if isinstance(raw, time):
        return raw
    if not raw:
        if required:
            raise ValidationError(f"Enter the {label}.")
        return None
    try:
        return time.fromisoformat(raw)
    except ValueError:
        raise ValidationError(f"Enter the {label} as hours and minutes.")


def _log(p, user, action, notes=""):
    VacancyPostingAction.objects.create(posting=p, action=action, notes=notes[:500], acted_by=user)


def _require(acting, p):
    if not may_manage(acting):
        raise ValidationError("HR or the HRMPSB secretariat does this.")
    if p.status != VP.APPROVED:
        raise ValidationError("The Notice of Vacancy is not approved.")


def has_ratings(p):
    return PR.objects.filter(application__posting=p).exists()


# --- interview context ---------------------------------------------------------------------------------------

@transaction.atomic
def set_type(acting, user, p, value):
    _require(acting, p)
    if value not in dict(VP.TYPE_CHOICES):
        raise ValidationError("Choose the interview context.")
    if value == p.assessment_type:
        return
    if has_ratings(p):
        raise ValidationError("Rating sheets are already encoded, so the interview context cannot change.")
    p.assessment_type = value
    p.save(update_fields=["assessment_type"])
    _log(p, user, "assess_type", p.get_assessment_type_display())


# --- panel and F14 -------------------------------------------------------------------------------------------

def applicant_employee_ids(p):
    return set(p.applications.exclude(applicant__employee=None).values_list("applicant__employee_id", flat=True))


@transaction.atomic
def add_member(acting, user, p, data):
    _require(acting, p)
    role = data.get("role", "")
    if role not in dict(PM.ROLE_CHOICES):
        raise ValidationError("Choose the role in the HRMPSB.")
    emp = None
    raw = str(data.get("employee") or "")
    if raw.isdigit():
        emp = Employee.objects.filter(pk=int(raw), is_active=True).first()
        if emp is None:
            raise ValidationError("Choose an active employee.")
        name = emp.full_name
    else:
        name = _clean(data.get("name"), 150)
        if not name:
            raise ValidationError("Choose the employee, or type the name of a member from outside BDH.")
    if emp is not None and emp.pk in applicant_employee_ids(p):
        raise ValidationError(f"{emp.full_name} applied to this notice and cannot sit on its panel.")
    designation = _clean(data.get("designation"), 150) or (getattr(emp, "position", "") or "" if emp else "")
    try:
        with transaction.atomic():
            m = PM.objects.create(posting=p, employee=emp, name=name, designation=designation[:150], role=role,
                                  added_by=user)
    except IntegrityError:
        raise ValidationError(f"{name} is already on this panel.")
    _log(p, user, "panel_add", f"{m.name} ({m.get_role_display()})")
    return m


@transaction.atomic
def remove_member(acting, user, m):
    _require(acting, m.posting)
    if m.ratings.exists():
        raise ValidationError(f"{m.name} has encoded rating sheets and stays on the panel.")
    p, label = m.posting, f"{m.name} ({m.get_role_display()})"
    m.delete()
    _log(p, user, "panel_remove", label)


def _own(acting, m):
    return m.employee_id is not None and acting is not None and m.employee_id == acting.pk


@transaction.atomic
def declare(acting, user, m, data):
    """Record the member's signed F14: no relationship, or the applicants they recuse themselves from."""
    p = m.posting
    _require(acting, p)
    if _own(acting, m):
        raise ValidationError("Another HR or secretariat person records your own declaration.")
    signed = _date(data.get("declared_on"), "date the F14 was signed")
    has = data.get("has_relationship") == "1"
    lines = []
    if has:
        apps = {a.pk: a for a in p.applications.all()}
        for raw_app, nature, degree in zip(data.get("rec_app", []), data.get("rec_nature", []),
                                           data.get("rec_degree", [])):
            if not str(raw_app).isdigit():
                continue
            a = apps.get(int(raw_app))
            nature = _clean(nature, 150)
            if a is None:
                raise ValidationError("Choose an applicant to this notice.")
            if not nature:
                raise ValidationError(f"Type the nature of the relationship with {a.control_no}.")
            lines.append((a, nature, _clean(degree, 40)))
        if not lines:
            raise ValidationError("List the applicant or applicants the member has a relationship with.")
        rated = set(m.ratings.values_list("application_id", flat=True))
        clash = [a.control_no for a, _, _ in lines if a.pk in rated]
        if clash:
            raise ValidationError(f"{m.name} already has an encoded rating for {', '.join(clash)}. Raise this "
                                  "with the HRMPSB before recording the relationship.")
        if len({a.pk for a, _, _ in lines}) != len(lines):
            raise ValidationError("Each applicant may be listed once.")
    m.declared_on, m.has_relationship, m.declared_by = signed, has, user
    m.save(update_fields=["declared_on", "has_relationship", "declared_by"])
    m.recusals.all().delete()
    for a, nature, degree in lines:
        Recusal.objects.create(member=m, application=a, nature=nature, degree=degree)
    note = f"{m.name}: " + ("relationship declared, recused from " + ", ".join(a.control_no for a, _, _ in lines)
                            if has else "no relationship")
    _log(p, user, "declare", note)


# --- shortlist and schedule (F04) ---------------------------------------------------------------------------

def shortlist(p):
    """Applications screened Qualified and not withdrawn, in Control No. order."""
    return list(p.applications.filter(screening__result=S.QUALIFIED).exclude(status=A.WITHDRAWN)
                .select_related("applicant", "screening").order_by("control_no"))


def on_shortlist(app):
    s = getattr(app, "screening", None)
    return s is not None and s.result == S.QUALIFIED and app.status != A.WITHDRAWN


@transaction.atomic
def schedule(acting, user, app, data):
    _require(acting, app.posting)
    if not AP.may_check(acting, app):
        raise ValidationError("You cannot schedule your own interview.")
    if not on_shortlist(app):
        raise ValidationError(f"{app.control_no} is not on the shortlist (screened Qualified).")
    on = _date(data.get("on"), "interview date", allow_future=True)
    start = _time(data.get("start"), "start time")
    end = _time(data.get("end"), "end time", required=False)
    if end is not None and end <= start:
        raise ValidationError("The end time must be after the start time.")
    venue = _clean(data.get("venue"), 150)
    if not venue:
        raise ValidationError('Type the venue or mode, e.g. "Face-to-Face - Conference Room".')
    Interview.objects.update_or_create(application=app, defaults={"on": on, "start": start, "end": end,
                                                                  "venue": venue})
    _log(app.posting, user, "schedule", f"{app.control_no}: {on:%b %d, %Y} {start:%I:%M %p}, {venue}")


# --- paper ratings (F05) -------------------------------------------------------------------------------------

def rater_state(app, m, ratings=None, recused=None):
    """Why member `m` can or cannot have a sheet for `app`: 'rated', 'recused', 'undeclared', 'no_rate', 'open'."""
    if not m.rates:
        return "no_rate"
    rated = ratings if ratings is not None else set(m.ratings.values_list("application_id", flat=True))
    if app.pk in rated:
        return "rated"
    rec = recused if recused is not None else set(m.recusals.values_list("application_id", flat=True))
    if app.pk in rec:
        return "recused"
    if not m.declared:
        return "undeclared"
    return "open"


def _scores(p, data):
    crit = criteria_for(p)
    if not crit:
        raise ValidationError("Set the interview context first: it decides how many criteria are rated.")
    out = []
    for i, label in enumerate(crit, start=1):
        v = str(data.get(f"c{i}", ""))
        if v not in ("1", "2", "3", "4", "5"):
            raise ValidationError(f"Enter a score from 1 to 5 for criterion {i}, {label}.")
        out.append(int(v))
    return out


def _sheet_checks(acting, app, m):
    p = app.posting
    _require(acting, p)
    if not AP.may_check(acting, app):
        raise ValidationError("You cannot encode ratings on your own application.")
    if _own(acting, m):
        raise ValidationError("Another HR or secretariat person encodes your own rating sheet.")
    if m.posting_id != p.pk:
        raise ValidationError("This person is not on the panel of this notice.")


@transaction.atomic
def encode(acting, user, app, m, data):
    app = A.objects.select_for_update().select_related("posting").get(pk=app.pk)
    _sheet_checks(acting, app, m)
    if not on_shortlist(app):
        raise ValidationError(f"{app.control_no} is not on the shortlist.")
    state = rater_state(app, m)
    if state == "rated":
        raise ValidationError(f"{m.name}'s sheet for {app.control_no} is already encoded. Use Correct.")
    if state == "recused":
        raise ValidationError(f"{m.name} declared a relationship with this applicant and does not rate them.")
    if state == "undeclared":
        raise ValidationError(f"Record {m.name}'s conflict of interest declaration (F14) first.")
    if state == "no_rate":
        raise ValidationError("Secretariat members do not rate.")
    scores = _scores(app.posting, data)
    rated_on = _date(data.get("rated_on"), "date on the sheet") if data.get("rated_on") else None
    r = PR.objects.create(application=app, member=m, scores=scores, remarks=_clean(data.get("remarks"), 500),
                          rated_on=rated_on, encoded_by=user, encoded_at=timezone.now())
    ApplicationAction.objects.create(application=app, action="rate", acted_by=user,
                                     notes=f"{m.name}: raw rating {fmt(r.raw)}")
    return r


@transaction.atomic
def correct(acting, user, r, data):
    r = PR.objects.select_for_update().select_related("application__posting", "member").get(pk=r.pk)
    app, m = r.application, r.member
    _sheet_checks(acting, app, m)
    if r.encoded_by_id == user.pk:
        raise ValidationError("A saved sheet is locked. Another HR or secretariat person makes the correction, "
                              "so two people have looked at it.")
    reason = _clean(data.get("reason"), 300)
    if not reason:
        raise ValidationError("Type why the encoded sheet is being corrected.")
    scores = _scores(app.posting, data)
    rated_on = _date(data.get("rated_on"), "date on the sheet") if data.get("rated_on") else None
    old = fmt(r.raw)
    r.scores, r.remarks, r.rated_on = scores, _clean(data.get("remarks"), 500), rated_on
    r.encoded_by, r.encoded_at = user, timezone.now()
    r.save()
    ApplicationAction.objects.create(application=app, action="rate_correct", acted_by=user,
                                     notes=f"{m.name}: {old} -> {fmt(r.raw)}. Reason: {reason}"[:500])
    return r


def fmt(d):
    """Two decimals for display only; the stored value is never rounded."""
    return "—" if d is None else f"{d:.2f}"


def board(p):
    """The ratings matrix for the assessment page: one row per shortlisted application."""
    members = list(p.panel.all())
    raters = [m for m in members if m.rates]
    rated = {}
    for r in PR.objects.filter(application__posting=p).select_related("member"):
        rated[(r.application_id, r.member_id)] = r
    recused = {(x.application_id, x.member_id) for x in Recusal.objects.filter(member__posting=p)}
    rows = []
    for app in shortlist(p):
        cells, raws = [], []
        for m in raters:
            r = rated.get((app.pk, m.pk))
            if r is not None:
                state = "rated"
                raws.append(r.raw)
            elif (app.pk, m.pk) in recused:
                state = "recused"
            elif not m.declared:
                state = "undeclared"
            else:
                state = "open"
            cells.append({"m": m, "state": state, "r": r})
        avg = sum(raws) / len(raws) if raws else None
        rows.append({"app": app, "cells": cells, "n": len(raws), "avg": avg, "avg_text": fmt(avg),
                     "interview": getattr(app, "interview", None)})
    return raters, rows
