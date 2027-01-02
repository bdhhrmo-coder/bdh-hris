"""Reference check, deliberation and selection, Recruitment Phase 4 part 2 (CLAUDE.md §29D).

Built 2027-01-02 for a later release, from BDH's own forms. The recruitment manual (BDH-ADM-HR-00 / the BDH
Agency Merit Selection Plan) is not on file yet, so Kaagapay records what the HRMPSB decided and never works out
points, the cut-off, the "comparatively at par" range or ties itself.

- Reference check (BDH-ADM-HR-01F17): only with written consent on file ("do NOT proceed if No"). The consent is
  recorded on the application whatever form carried it (F10 Rev 1 Reference List and Consent; F09 retired, Option A, 2027-01-02).
  A saved check is locked; a wrong one is voided with a reason. Concerns are resolved by the HRMPSB (recorded
  with a note).
- Deliberation (F13) and ranking (F15 / F06): HR or the secretariat records the date, attendance, the quorum box,
  the cut-off and at-par range the board applied, and up to five ranked candidates with the total score from the
  paper F16 / F19. Without a quorum the ranking cannot be submitted (F13: "deliberation invalid if No"). HR submits
  the ranking to the COH; the COH may return it while no selection exists.
- Selection (F07): HR prepares it from the submitted ranking, the AO recommends, the COH approves. A candidate who
  is not the best-ranked one still available needs a justification (F07: deep selection or next-in-rank). COSP:
  the COH's approval is final. Plantilla (D2): the Governor appoints; HR records the forwarding and the Governor's
  action. Nobody acts on their own application or at two steps of one cycle; a return needs a remark.
"""

from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from accounts.models import RoleAssignment as R
from leave.permissions import employees_with_role
from notifications.services import notify

from . import applications as AP
from . import assessment as AS
from . import requests as RQ
from .models import (Application as A, ApplicationAction, Deliberation as D, PanelMember as PM, RankLine,
                     RecruitmentRequest as RR, ReferenceCheck as RC, Screening as S, Selection as SEL,
                     VacancyPosting as VP, VacancyPostingAction)

MAX_RANKED = 5  # F15: "Final Ranking (Top 5 or Fewer)"
LIVE = (SEL.PREPARED, SEL.RECOMMENDED, SEL.APPROVED, SEL.FORWARDED, SEL.APPOINTED, SEL.RETURNED)
FINAL_OK = (SEL.APPROVED, SEL.APPOINTED)  # outcome for notices: COSP approved / plantilla appointed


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


def _time(raw, label):
    if isinstance(raw, time):
        return raw
    try:
        return time.fromisoformat(raw or "")
    except ValueError:
        raise ValidationError(f"Enter the {label} as hours and minutes.")


def _plog(p, user, action, notes=""):
    VacancyPostingAction.objects.create(posting=p, action=action, notes=notes[:500], acted_by=user)


def _alog(app, user, action, notes=""):
    ApplicationAction.objects.create(application=app, action=action, notes=notes[:500], acted_by=user)


def _is_plantilla(p):
    return p.request.track == RR.PLANTILLA


# --- consent and reference check (F17) -----------------------------------------------------------------------

def consent_on_file(app):
    return app.consent_on is not None and app.consent_withdrawn_on is None


def _check(acting, app):
    if not AP.may_check(acting, app):
        raise ValidationError("HR or the HRMPSB secretariat does this, never on their own application.")
    if app.status == A.WITHDRAWN:
        raise ValidationError("The application is withdrawn.")


@transaction.atomic
def record_consent(acting, user, app, data):
    app = A.objects.select_for_update().get(pk=app.pk)
    _check(acting, app)
    signed = _date(data.get("consent_on"), "date the consent was signed")
    where = _clean(data.get("consent_record"), 150)
    if not where:
        raise ValidationError('Say where the signed consent is kept, e.g. "F10, in the application folder".')
    app.consent_on, app.consent_record, app.consent_withdrawn_on = signed, where, None
    app.save(update_fields=["consent_on", "consent_record", "consent_withdrawn_on"])
    _alog(app, user, "consent", f"signed {signed:%b %d, %Y}; kept: {where}")


@transaction.atomic
def withdraw_consent(acting, user, app, data):
    app = A.objects.select_for_update().get(pk=app.pk)
    _check(acting, app)
    if not consent_on_file(app):
        raise ValidationError("No consent is on file.")
    on = _date(data.get("withdrawn_on"), "date the applicant withdrew the consent in writing")
    app.consent_withdrawn_on = on
    app.save(update_fields=["consent_withdrawn_on"])
    _alog(app, user, "consent_withdraw", f"{on:%b %d, %Y}. No further reference checks.")


@transaction.atomic
def add_reference_check(acting, user, app, data):
    app = A.objects.select_for_update().get(pk=app.pk)
    _check(acting, app)
    if not consent_on_file(app):
        raise ValidationError("Written consent is not on file. Do not contact references (F17).")
    name = _clean(data.get("reference_name"), 150)
    rel = _clean(data.get("relationship"), 100)
    if not name or not rel:
        raise ValidationError("Type the reference's name and relationship to the applicant.")
    on = _date(data.get("contact_date"), "date of contact")
    at = _time(data.get("contact_time"), "time of contact")
    contacted = timezone.make_aware(datetime.combine(on, at))
    if contacted > timezone.now():
        raise ValidationError("The time of contact cannot be in the future.")
    answers = [_clean(data.get(f"q{i}"), 600) for i in range(1, len(RC.QUESTIONS) + 1)]
    if not any(answers):
        raise ValidationError("Type the reference's answers.")
    result = data.get("result", "")
    if result not in dict(RC.RESULT_CHOICES):
        raise ValidationError("Choose the overall assessment: favorable, or concerns raised.")
    concern = _clean(data.get("concern"), 500)
    if result == RC.CONCERNS and not concern:
        raise ValidationError("Specify the concerns for the HRMPSB.")
    rc = RC.objects.create(application=app, reference_name=name, relationship=rel,
                           organization=_clean(data.get("organization"), 150),
                           position=_clean(data.get("position"), 150), contact=_clean(data.get("contact"), 150),
                           contacted_at=contacted, answers=answers, result=result,
                           concern=concern if result == RC.CONCERNS else "", checked_by=user,
                           checked_at=timezone.now())
    _alog(app, user, "refcheck", rc.get_result_display())  # no reference names in the log
    return rc


@transaction.atomic
def void_reference_check(acting, user, rc, reason):
    rc = RC.objects.select_for_update().select_related("application").get(pk=rc.pk)
    _check(acting, rc.application)
    reason = _clean(reason, 300)
    if rc.voided:
        raise ValidationError("It is already voided.")
    if not reason:
        raise ValidationError("Type why this reference check is voided.")
    rc.void_reason, rc.voided_by = reason, user
    rc.save(update_fields=["void_reason", "voided_by"])
    _alog(rc.application, user, "refcheck_void", reason)


@transaction.atomic
def resolve_concerns(acting, user, rc, note):
    rc = RC.objects.select_for_update().select_related("application").get(pk=rc.pk)
    _check(acting, rc.application)
    note = _clean(note, 500)
    if rc.voided or rc.result != RC.CONCERNS or rc.resolution:
        raise ValidationError("There are no open concerns on this reference check.")
    if not note:
        raise ValidationError("Type how the HRMPSB resolved the concerns (e.g. its deliberation and date).")
    rc.resolution, rc.resolved_by = note, user
    rc.save(update_fields=["resolution", "resolved_by"])
    _alog(rc.application, user, "refcheck_resolve", note)


def reference_status(app):
    """'none', 'favorable' (every live check favorable or resolved) or 'concerns' (one still open)."""
    live = [r for r in app.reference_checks.all() if not r.voided]
    if not live:
        return "none"
    if any(r.result == RC.CONCERNS and not r.resolution for r in live):
        return "concerns"
    return "favorable"


REFERENCE_WORDS = {"none": "Not done", "favorable": "Favorable, or concerns resolved",
                   "concerns": "Concerns raised, not yet resolved"}


# --- deliberation (F13) and ranking (F15 / F06) -------------------------------------------------------------

def deliberation(p):
    return D.objects.filter(posting=p).select_related("presiding").first()


def voting(p):
    """Chairperson and Members: the F13 attendance table and the quorum count."""
    return [m for m in p.panel.all() if m.role in (PM.CHAIR, PM.MEMBER)]


def attendees(p):
    return [m for m in p.panel.all() if m.role != PM.SECRETARIAT]


def quorum_count(p, d):
    v = voting(p)
    return sum(1 for m in v if d.present(m)), len(v)


def majority(p, d):
    n, total = quorum_count(p, d)
    return total > 0 and n * 2 > total


def _editable(acting, p):
    if not AS.may_manage(acting):
        raise ValidationError("HR or the HRMPSB secretariat records the deliberation.")
    if p.status != VP.APPROVED:
        raise ValidationError("The Notice of Vacancy is not approved.")
    d = deliberation(p)
    if d is not None and d.status == D.SUBMITTED:
        raise ValidationError("The ranking was submitted to the COH and is locked.")
    return d


def deliberation_warnings(p, d):
    out = []
    if d is None:
        return out
    min_days = settings.RECRUITMENT_RULES["MIN_POSTING_DAYS"]
    if d.held_on < p.posted_on + timedelta(days=min_days):
        out.append(f"The deliberation is earlier than {min_days} calendar days from the start of posting "
                   f"({p.posted_on:%b %d, %Y}).")
    if d.quorum and not majority(p, d):
        n, total = quorum_count(p, d)
        out.append(f"Quorum is ticked, but only {n} of {total} Chairperson and Members are marked present.")
    return out


@transaction.atomic
def save_deliberation(acting, user, p, data):
    VP.objects.select_for_update().get(pk=p.pk)
    d = _editable(acting, p)
    held = _date(data.get("held_on"), "date of the deliberation")
    if held < p.posted_on:
        raise ValidationError("The deliberation cannot be before the posting started.")
    start = _time(data.get("start"), "time of the deliberation")
    venue = _clean(data.get("venue"), 150)
    if not venue:
        raise ValidationError("Type the venue.")
    members = {m.pk: m for m in attendees(p)}
    att = {}
    for pk, m in members.items():
        present = data.get(f"present_{pk}") == "1"
        reason = _clean(data.get(f"reason_{pk}"), 150)
        att[str(pk)] = {"present": present, "reason": "" if present else reason}
    presiding = None
    if str(data.get("presiding") or "").isdigit():
        presiding = members.get(int(data["presiding"]))
        if presiding is None:
            raise ValidationError("Choose the presiding officer from the panel.")
        if not att[str(presiding.pk)]["present"]:
            raise ValidationError("The presiding officer must be marked present.")
    fields = {"held_on": held, "start": start, "venue": venue, "presiding": presiding,
              "minutes_by": _clean(data.get("minutes_by"), 150), "attendance": att,
              "quorum": data.get("quorum") == "1", "cut_off": _clean(data.get("cut_off"), 60),
              "at_par": _clean(data.get("at_par"), 100),
              "other_matters": (data.get("other_matters") or "").strip()[:2000],
              "resolution_no": _clean(data.get("resolution_no"), 40),
              "resolution_on": _date(data.get("resolution_on"), "date the resolution was approved")
              if data.get("resolution_on") else None}
    if d is None:
        d = D.objects.create(posting=p, recorded_by=user, **fields)
    else:
        for k, v in fields.items():
            setattr(d, k, v)
        d.recorded_by = user
        d.save()
    n, total = quorum_count(p, d)
    _plog(p, user, "deliberate", f"{held:%b %d, %Y}; {n} of {total} present; quorum "
                                 f"{'yes' if d.quorum else 'no'}")
    return d


def _score(raw):
    try:
        v = Decimal(str(raw).strip())
    except (InvalidOperation, ValueError):
        raise ValidationError("Type the total score from the board's sheet, e.g. 86.35.")
    if v < 0 or v > 100:
        raise ValidationError("The total score must be from 0 to 100.")
    return v.quantize(Decimal("0.01"))


@transaction.atomic
def save_rank_line(acting, user, p, data):
    VP.objects.select_for_update().get(pk=p.pk)
    d = _editable(acting, p)
    if d is None:
        raise ValidationError("Record the deliberation first.")
    raw = str(data.get("application") or "")
    app = p.applications.filter(pk=int(raw)).select_related("applicant").first() if raw.isdigit() else None
    if app is None or not AS.on_shortlist(app):
        raise ValidationError("Choose an applicant on the shortlist (screened Qualified).")
    if not AP.may_check(acting, app):
        raise ValidationError("You cannot rank your own application.")
    try:
        rank = int(data.get("rank") or 0)
    except ValueError:
        rank = 0
    if rank < 1 or rank > MAX_RANKED:
        raise ValidationError(f"The rank must be from 1 to {MAX_RANKED} (F15: top five or fewer).")
    existing = RankLine.objects.filter(deliberation=d, application=app).first()
    if existing is None and d.lines.count() >= MAX_RANKED:
        raise ValidationError(f"The ranking already has {MAX_RANKED} candidates (F15: top five or fewer).")
    values = {"rank": rank, "total": _score(data.get("total")), "next_in_rank": data.get("next_in_rank") == "1",
              "at_par": data.get("at_par") == "1", "remarks": _clean(data.get("remarks"), 200)}
    RankLine.objects.update_or_create(deliberation=d, application=app, defaults=values)
    _plog(p, user, "rank", f"{app.control_no}: rank {rank}, {values['total']}")


@transaction.atomic
def remove_rank_line(acting, user, p, line):
    _editable(acting, p)
    label = f"{line.application.control_no}: rank {line.rank}"
    line.delete()
    _plog(p, user, "rank_remove", label)


def ranking_warnings(d):
    """Shown, never a block: the board decides ties and order (the tie rule waits for the manual)."""
    out = []
    lines = list(d.lines.all()) if d else []
    ranks = [x.rank for x in lines]
    dup = sorted({r for r in ranks if ranks.count(r) > 1})
    if dup:
        out.append("Same rank given to more than one candidate (rank " + ", ".join(map(str, dup)) +
                   "). Kaagapay has no tie rule yet; record the board's decision in the remarks.")
    for a in lines:
        for b in lines:
            if a.rank < b.rank and a.total < b.total:
                out.append(f"{b.application.control_no} (rank {b.rank}) has a higher total than "
                           f"{a.application.control_no} (rank {a.rank}). Check the sheet.")
    return out


def submit_errors(p, d):
    errs = []
    if d is None:
        return ["Record the deliberation first."]
    if not d.quorum:
        errs.append("No quorum: the deliberation is invalid (F13, MSP VI(B)(1)). Hold it again with a quorum.")
    if not d.lines.exists():
        errs.append("Add at least one ranked candidate.")
    if not d.resolution_no or d.resolution_on is None:
        errs.append("Type the HRMPSB Resolution No. and the date it was approved (F06).")
    if not d.cut_off or not d.at_par:
        errs.append("Type the cut-off score and the \"comparatively at par\" range the HRMPSB applied.")
    gone = [x.application.control_no for x in d.lines.select_related("application") if not AS.on_shortlist(x.application)]
    if gone:
        errs.append("No longer on the shortlist: " + ", ".join(gone) + ". Remove them from the ranking.")
    return errs


def _url(p):
    return reverse("recruitment:selection", args=[p.pk])


@transaction.atomic
def submit_ranking(acting, user, p):
    VP.objects.select_for_update().get(pk=p.pk)
    d = _editable(acting, p)
    errs = submit_errors(p, d)
    if errs:
        raise ValidationError(errs)
    d.status, d.submitted_on = D.SUBMITTED, timezone.localdate()
    d.save(update_fields=["status", "submitted_on"])
    _plog(p, user, "rank_submit", f"Resolution No. {d.resolution_no}; {d.lines.count()} candidate(s)")
    notify([e for e in employees_with_role(R.CHIEF_OF_HOSPITAL)],
           f"The HRMPSB ranking for {p.vacancy_id} ({p.position_title}) was submitted to you.", _url(p))


def may_return_ranking(acting, p, d):
    return (d is not None and d.status == D.SUBMITTED and acting is not None
            and acting.has_role(R.CHIEF_OF_HOSPITAL) and not live_selections(p))


@transaction.atomic
def return_ranking(acting, user, p, remark):
    VP.objects.select_for_update().get(pk=p.pk)
    d = deliberation(p)
    remark = _clean(remark, 500)
    if not may_return_ranking(acting, p, d):
        raise ValidationError("Only the COH returns the ranking, and only before a selection is prepared.")
    if not remark:
        raise ValidationError("Type a remark first. Nothing was changed.")
    d.status, d.submitted_on = D.DRAFT, None
    d.save(update_fields=["status", "submitted_on"])
    _plog(p, user, "rank_return", remark)
    notify(p.prepared_by, f"The HRMPSB ranking for {p.vacancy_id} was returned by the COH: {remark}", _url(p))


# --- selection (F07) ----------------------------------------------------------------------------------------

def live_selections(p):
    return list(p.selections.filter(status__in=LIVE).select_related("application__applicant"))


def top_available_rank(p, d, exclude=None):
    """The best rank among ranked candidates not already in a live selection (for more than one vacancy)."""
    taken = {s.application_id for s in live_selections(p) if s.pk != getattr(exclude, "pk", None)}
    ranks = [x.rank for x in d.lines.all() if x.application_id not in taken]
    return min(ranks) if ranks else None


def may_prepare(acting, p):
    d = deliberation(p)
    return RQ.is_hr(acting) and d is not None and d.status == D.SUBMITTED


def _own_app(acting, s):
    return AP.own(acting, s.application.applicant)


def _cycle_actor_ids(s):
    last = s.posting.actions.filter(action__in=("sel_prepare", "sel_resubmit"),
                                    notes__startswith=f"{s.application.control_no}:").order_by("-acted_at").first()
    qs = s.posting.actions.filter(action__in=("sel_recommend", "sel_approve"),
                                  notes__startswith=f"{s.application.control_no}:")
    if last is not None:
        qs = qs.filter(acted_at__gte=last.acted_at)
    return set(qs.values_list("acted_by_id", flat=True))


def may_recommend(acting, user, s):
    return (s.status == SEL.PREPARED and acting is not None and acting.has_role(R.ADMINISTRATIVE_OFFICER)
            and not _own_app(acting, s) and s.prepared_by_id != acting.pk and user.pk not in _cycle_actor_ids(s))


def may_approve(acting, user, s):
    return (s.status == SEL.RECOMMENDED and acting is not None and acting.has_role(R.CHIEF_OF_HOSPITAL)
            and not _own_app(acting, s) and s.prepared_by_id != acting.pk and user.pk not in _cycle_actor_ids(s))


def may_edit(acting, s):
    """Before the AO acts (Waiting: AO), or after a return."""
    return s.status in (SEL.PREPARED, SEL.RETURNED) and RQ.is_hr(acting) and not _own_app(acting, s)


def may_record_capitol(acting, s):
    return (_is_plantilla(s.posting) and s.status in (SEL.APPROVED, SEL.FORWARDED) and RQ.is_hr(acting)
            and not _own_app(acting, s))


def may_cancel(acting, s):
    return (s.status in (SEL.PREPARED, SEL.RECOMMENDED, SEL.RETURNED, SEL.APPROVED, SEL.FORWARDED)
            and acting is not None and acting.has_role(R.HR_ADMINISTRATOR))


def _clean_selection(acting, p, data, existing=None):
    d = deliberation(p)
    if d is None or d.status != D.SUBMITTED:
        raise ValidationError("The HRMPSB ranking has not been submitted to the COH yet.")
    raw = str(data.get("application") or "")
    line = d.lines.filter(application_id=int(raw)).select_related("application__applicant").first() \
        if raw.isdigit() else None
    if line is None:
        raise ValidationError("Choose a candidate from the HRMPSB ranking (F15).")
    app = line.application
    if AP.own(acting, app.applicant):
        raise ValidationError("You cannot prepare a selection of your own application.")
    if not AS.on_shortlist(app):
        raise ValidationError(f"{app.control_no} no longer meets the qualification standards on file.")
    others = [s for s in live_selections(p) if s.pk != getattr(existing, "pk", None)]
    if any(s.application_id == app.pk for s in others):
        raise ValidationError(f"{app.control_no} already has a selection.")
    if len(others) >= p.vacancies:
        raise ValidationError(f"The notice has {p.vacancies} vacancy(ies) and each already has a selection.")
    top = top_available_rank(p, d, exclude=existing)
    justification = (data.get("justification") or "").strip()[:2000]
    if line.rank <= top:
        basis = SEL.BASIS_TOP
    else:
        basis = data.get("basis", "")
        if basis not in (SEL.BASIS_DEEP, SEL.BASIS_NEXT):
            raise ValidationError(f"{app.control_no} is rank {line.rank}, not the best-ranked candidate still "
                                  f"available (rank {top}). Choose the basis: deep selection or next-in-rank.")
        if not justification:
            raise ValidationError("Type the justification for choosing a candidate who is not top-ranked (F07).")
    nature = data.get("nature", "")
    if nature not in dict(SEL.NATURE_CHOICES):
        raise ValidationError("Choose the nature of appointment.")
    other = _clean(data.get("nature_other"), 100)
    if nature == "OTHER" and not other:
        raise ValidationError("Type the nature of appointment.")
    eff = _date(data.get("effective_on"), "recommended effectivity date", allow_future=True)
    return {"application": app, "basis": basis, "justification": justification, "nature": nature,
            "nature_other": other if nature == "OTHER" else "", "effective_on": eff,
            "pre_employment": data.get("pre_employment") == "1"}


def _notify_ao(s):
    ao = [e for e in employees_with_role(R.ADMINISTRATIVE_OFFICER) if e.pk != s.prepared_by_id]
    notify(ao, f"A selection for {s.posting.vacancy_id} ({s.posting.position_title}) is waiting for your "
               "recommendation.", _url(s.posting))


@transaction.atomic
def prepare(acting, user, p, data):
    VP.objects.select_for_update().get(pk=p.pk)
    if not may_prepare(acting, p):
        raise ValidationError("HR prepares the selection once the HRMPSB ranking is submitted to the COH.")
    fields = _clean_selection(acting, p, data)
    s = SEL.objects.create(posting=p, prepared_by=acting, **fields)
    _plog(p, user, "sel_prepare", f"{s.application.control_no}: {s.get_basis_display()}")
    _notify_ao(s)
    return s


@transaction.atomic
def edit(acting, user, s, data):
    s = SEL.objects.select_for_update().select_related("posting", "application").get(pk=s.pk)
    if not may_edit(acting, s):
        raise ValidationError("This selection cannot be edited now.")
    VP.objects.select_for_update().get(pk=s.posting_id)
    fields = _clean_selection(acting, s.posting, data, existing=s)
    resubmit = s.status == SEL.RETURNED
    for k, v in fields.items():
        setattr(s, k, v)
    s.status = SEL.PREPARED
    s.save()
    _plog(s.posting, user, "sel_resubmit" if resubmit else "sel_edit",
          f"{s.application.control_no}: {s.get_basis_display()}")
    if resubmit:
        _notify_ao(s)
    return s


def checklist(s):
    """F07 compliance checklist, worked out from the records: (label, ok, note). Shown, never a block."""
    p, app = s.posting, s.application
    d = deliberation(p)
    min_days = settings.RECRUITMENT_RULES["MIN_POSTING_DAYS"]
    period = (p.closing_date - p.posted_on).days + 1
    sc = getattr(app, "screening", None)
    ref = reference_status(app)
    panel = list(p.panel.all())
    all_declared = all(m.declared for m in panel if m.rates)
    out = [
        (f"Vacancy posted for at least {min_days} calendar days", period >= min_days, f"{period} days"),
        (f"HRMPSB deliberation not earlier than {min_days} calendar days from posting",
         d is not None and d.held_on >= p.posted_on + timedelta(days=min_days),
         f"{d.held_on:%b %d, %Y}" if d else "not recorded"),
        ("HRMPSB Resolution and Minutes on file", d is not None and d.status == D.SUBMITTED and bool(d.resolution_no),
         f"Resolution No. {d.resolution_no}" if d and d.resolution_no else ""),
        ("Applicant meets the Qualification Standards (F03)", sc is not None and sc.result == S.QUALIFIED, ""),
        ("Reference check completed with favorable result, or concerns resolved (F17)", ref == "favorable",
         REFERENCE_WORDS[ref] + ("" if consent_on_file(app) else "; no written consent on file")),
        ("No pending nepotism or conflict-of-interest issue (F14)",
         all_declared and sc is not None and sc.no_relation == S.YES,
         "" if all_declared else "a panel member's F14 is not recorded"),
        ("Pre-employment requirements complete (F51, ticked by HR)", s.pre_employment, ""),
    ]
    return out


@transaction.atomic
def decide(acting, user, s, action, remark=""):
    s = SEL.objects.select_for_update().select_related("posting__request", "application__applicant").get(pk=s.pk)
    remark = _clean(remark, 500)
    p, tag = s.posting, f"{s.application.control_no}:"
    if action == "recommend":
        if not may_recommend(acting, user, s):
            raise ValidationError("This selection is not waiting for you.")
        s.status = SEL.RECOMMENDED
        s.save(update_fields=["status"])
        _plog(p, user, "sel_recommend", f"{tag} {remark}".strip())
        notify([e for e in employees_with_role(R.CHIEF_OF_HOSPITAL) if e.pk != s.prepared_by_id],
               f"A selection for {p.vacancy_id} ({p.position_title}) is waiting for your approval.", _url(p))
    elif action == "approve":
        if not may_approve(acting, user, s):
            raise ValidationError("This selection is not waiting for you.")
        if not AS.on_shortlist(s.application):
            raise ValidationError("The applicant no longer meets the qualification standards on file. Return it.")
        s.status = SEL.APPROVED
        s.save(update_fields=["status"])
        _plog(p, user, "sel_approve", f"{tag} {remark}".strip())
        word = ("HR forwards the appointment to the Capitol (the Governor appoints)." if _is_plantilla(p)
                else "The COH's approval is final.")
        notify(s.prepared_by, f"The selection for {p.vacancy_id} was approved by the COH. {word}", _url(p))
    elif action == "return":
        if not (may_recommend(acting, user, s) or may_approve(acting, user, s)):
            raise ValidationError("This selection is not waiting for you.")
        if not remark:
            raise ValidationError("Type a remark first. Nothing was changed.")
        s.status = SEL.RETURNED
        s.save(update_fields=["status"])
        _plog(p, user, "sel_return", f"{tag} {remark}")
        notify(s.prepared_by, f"The selection for {p.vacancy_id} was returned: {remark}", _url(p))
    else:
        raise ValidationError("Unknown action.")
    return s


@transaction.atomic
def record_capitol(acting, user, s, action, data):
    s = SEL.objects.select_for_update().select_related("posting__request", "application").get(pk=s.pk)
    if not may_record_capitol(acting, s):
        raise ValidationError("HR records the Capitol steps of a plantilla selection once the COH approved it.")
    tag = f"{s.application.control_no}:"
    on = _date(data.get("on"), "date")
    ref = _clean(data.get("ref"), 120)
    remark = _clean(data.get("remark"), 500)
    if action == "forward":
        if s.status != SEL.APPROVED:
            raise ValidationError("It was already forwarded.")
        s.status, s.forwarded_on, s.forward_ref = SEL.FORWARDED, on, ref
        note = f"{tag} {on:%b %d, %Y}" + (f", ref. {ref}" if ref else "")
        _plog(s.posting, user, "sel_forward", note)
    elif action in ("appoint", "not_appoint"):
        if s.status != SEL.FORWARDED:
            raise ValidationError("Record the forwarding to the Capitol first.")
        if s.forwarded_on and on < s.forwarded_on:
            raise ValidationError("The Governor's action cannot be before the forwarding.")
        if action == "not_appoint" and not remark:
            raise ValidationError("Type the remark the Capitol gave. Nothing was changed.")
        if action == "appoint" and not ref:
            raise ValidationError("Type the appointment or Capitol reference.")
        s.status = SEL.APPOINTED if action == "appoint" else SEL.NOT_APPOINTED
        s.capitol_on, s.capitol_ref = on, ref
        _plog(s.posting, user, "sel_appoint" if action == "appoint" else "sel_not_appoint",
              f"{tag} {on:%b %d, %Y}" + (f", ref. {ref}" if ref else "") + (f". {remark}" if remark else ""))
    else:
        raise ValidationError("Unknown action.")
    s.save()
    return s


@transaction.atomic
def cancel(acting, user, s, reason):
    s = SEL.objects.select_for_update().select_related("application").get(pk=s.pk)
    reason = _clean(reason, 300)
    if not may_cancel(acting, s):
        raise ValidationError("Only an HR Administrator cancels a selection, and not after the appointment.")
    if not reason:
        raise ValidationError("Type the reason for cancelling.")
    s.status = SEL.CANCELLED
    s.save(update_fields=["status"])
    _plog(s.posting, user, "sel_cancel", f"{s.application.control_no}: {reason}")


def waiting_for(acting, user):
    if acting is None or not (acting.has_role(R.ADMINISTRATIVE_OFFICER) or acting.has_role(R.CHIEF_OF_HOSPITAL)):
        return []
    qs = SEL.objects.filter(status__in=(SEL.PREPARED, SEL.RECOMMENDED)).select_related(
        "posting__request", "application__applicant")
    return [s for s in qs if may_recommend(acting, user, s) or may_approve(acting, user, s)]


def waiting_count(acting, user):
    return len(waiting_for(acting, user))


def stamps(s):
    """Digital stamps for the F07 printout from the latest cycle: prepared, recommended (AO), approved (COH)."""
    tag = f"{s.application.control_no}:"
    out = {}
    for code, key in (("sel_prepare", "prepared"), ("sel_resubmit", "prepared"), ("sel_edit", "prepared"),
                      ("sel_recommend", "recommended"), ("sel_approve", "approved")):
        a = s.posting.actions.filter(action=code, notes__startswith=tag).select_related("acted_by__employee") \
            .order_by("-acted_at").first()
        if a is None:
            continue
        if key in out and out[key]["when"] >= timezone.localtime(a.acted_at):
            continue
        emp = getattr(a.acted_by, "employee", None)
        from .postings import _display
        out[key] = {"name": _display(emp) if emp else a.acted_by.get_username(),
                    "position": getattr(emp, "position", ""), "when": timezone.localtime(a.acted_at)}
    if s.status in (SEL.PREPARED, SEL.RETURNED):
        out.pop("recommended", None)
        out.pop("approved", None)
    elif s.status == SEL.RECOMMENDED:
        out.pop("approved", None)
    return out


# --- notice texts (D10: HR copies them into an email) ------------------------------------------------------

def result_text(app):
    """Result of the selection, once the outcome is final (COSP: COH approved; plantilla: appointed)."""
    p = app.posting
    sels = list(p.selections.all())
    mine = next((s for s in sels if s.application_id == app.pk and s.status in FINAL_OK), None)
    if mine is not None and (mine.status == SEL.APPOINTED or not _is_plantilla(p)):
        body = (f"We are pleased to inform you that you were selected for {p.position_title} ({p.vacancy_id}). "
                "HR will contact you about the pre-employment requirements and your start date.")
    else:
        final = [s for s in sels if s.status == SEL.APPOINTED or (s.status == SEL.APPROVED and not _is_plantilla(p))]
        mine_live = any(s.application_id == app.pk and s.status in LIVE for s in sels)
        if len(final) < p.vacancies or mine_live or not AS.on_shortlist(app):
            return None
        body = (f"Thank you for taking part in the assessment for {p.position_title} ({p.vacancy_id}). After the "
                "deliberation of the HRMPSB and the decision of the appointing authority, we regret that you were "
                "not selected. We will keep your application on file for future vacancies.")
    a = app.applicant
    return (f"Dear {a.first_name} {a.surname},\n\nControl No. {app.control_no}.\n\n" + body +
            "\n\nThank you,\n" + AP._sign_off())
