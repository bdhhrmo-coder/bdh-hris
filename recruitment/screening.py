"""Qualification screening, Recruitment Phase 3 (CLAUDE.md §29B): BDH-ADM-HR-01F03 Parts B and C.

Owner decision 2026-12-23: HR judges, the system records. The person screening answers each factor (education,
training, experience, eligibility) with the Notice of Vacancy's qualification standards shown beside it, and
each disqualification item. Kaagapay keeps no QS table and matches nothing by itself. It only suggests the
overall result from those answers and the document checklist:

- documents not complete -> Incomplete;
- any factor or item answered No -> Not qualified;
- otherwise -> Qualified.

Nothing is rejected automatically. A result other than the suggestion needs a typed remark, and so does an
answer on the posting-period item that differs from the dates on file. "Not qualified" always needs a reason
(it goes into the notice to the applicant). "Qualified" is refused while the documents are not complete:
complete the checklist first.

Who: the same people who check documents (HR Processors, HR Administrators, the HRMPSB secretariat), never on
their own application, never on a withdrawn one. A screening can be changed until the first panel rating
sheet for the application is encoded (Phase 4); every save is logged.
"""

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from . import applications as AP
from .models import Application as A, ApplicationAction, Screening as S


def locked(app):
    """Screening is fixed once a panel rating sheet is encoded for the application (Phase 4)."""
    return app.ratings.exists()


def may_screen(acting, app):
    return AP.may_check(acting, app) and app.status != A.WITHDRAWN and not locked(app)


def suggested(app, answers):
    """The result the answers point to. `answers` maps every factor and check field to Y / N."""
    if app.status != A.COMPLETE:
        return S.INCOMPLETE
    keys = [k for k, _ in S.FACTORS] + [k for k, _ in S.CHECKS]
    if any(answers.get(k) == S.NO for k in keys):
        return S.NOT_QUALIFIED
    return S.QUALIFIED


def on_time_from_dates(app):
    return S.NO if app.late else S.YES


def initial(app):
    """Values for the form: the saved screening, or the posting-period item from the dates."""
    s = getattr(app, "screening", None)
    if s is not None:
        return {f.name: getattr(s, f.name) for f in S._meta.fields
                if f.name not in ("id", "application", "screened_by", "screened_at")}
    return {"on_time": on_time_from_dates(app)}


def _clean(text, n):
    return " ".join((text or "").split())[:n]


@transaction.atomic
def save(acting, user, app, data):
    """Save (or change) the screening of `app` from `data` (the posted form). Returns the Screening."""
    app = A.objects.select_for_update().select_related("posting", "applicant").get(pk=app.pk)
    if locked(app):
        raise ValidationError("Panel ratings are already encoded for this application, so its screening is fixed.")
    if not may_screen(acting, app):
        raise ValidationError("You cannot screen this application.")
    errors = []
    answers = {}
    for key, label in S.FACTORS + S.CHECKS:
        v = data.get(key, "")
        if v not in (S.YES, S.NO):
            errors.append(f"Answer Yes or No: {label.split(' (')[0]}.")
        answers[key] = v
    notes = {f"{k}_note": _clean(data.get(f"{k}_note"), 300) for k, _ in S.FACTORS}
    result = data.get("result", "")
    reason = _clean(data.get("reason"), 500)
    override = _clean(data.get("override"), 500)
    if result not in dict(S.RESULT_CHOICES):
        errors.append("Choose the overall result.")
    if errors:
        raise ValidationError(errors)
    if result == S.QUALIFIED and app.status != A.COMPLETE:
        raise ValidationError("The documents are not complete, so the applicant cannot be marked Qualified. "
                              "Update the document checklist first, or choose Incomplete.")
    if result == S.NOT_QUALIFIED and not reason:
        raise ValidationError("Type the reason the applicant is not qualified. It goes into the notice to them.")
    hint = suggested(app, answers)
    dates_differ = answers["on_time"] != on_time_from_dates(app)
    if (result != hint or dates_differ) and not override:
        what = []
        if result != hint:
            what.append(f"the checks point to \"{dict(S.RESULT_CHOICES)[hint].split(':')[0]}\"")
        if dates_differ:
            what.append("the posting-period answer differs from the date received on file")
        raise ValidationError("Type why: " + " and ".join(what) + ".")
    if result == hint and not dates_differ:
        override = ""
    s = getattr(app, "screening", None)
    first = s is None
    if first:
        s = S(application=app)
    for k, v in answers.items():
        setattr(s, k, v)
    for k, v in notes.items():
        setattr(s, k, v)
    s.result, s.reason, s.override = result, reason if result != S.QUALIFIED else "", override
    s.screened_by, s.screened_at = user, timezone.now()
    s.save()
    note = s.get_result_display().split(":")[0]
    if s.override:
        note += f" (differs from the checks: {s.override})"
    ApplicationAction.objects.create(application=app, action="screen" if first else "rescreen",
                                     notes=note[:500], acted_by=user)
    return s


def rows(app):
    """[(key, label, qs_text)] for Part B, with the posting's QS for each factor."""
    p = app.posting
    elig = p.qs_eligibility
    if p.qs_certification:
        elig = (elig + "\n" if elig else "") + "Certification: " + p.qs_certification
    qs = {"education": p.qs_education, "training": p.qs_training, "experience": p.qs_experience,
          "eligibility": elig}
    return [(k, label, qs[k]) for k, label in S.FACTORS]


def counts(apps):
    """Screening summary for a posting's applications (withdrawn ones left out)."""
    out = {"qualified": 0, "not_qualified": 0, "incomplete": 0, "not_screened": 0}
    key = {S.QUALIFIED: "qualified", S.NOT_QUALIFIED: "not_qualified", S.INCOMPLETE: "incomplete"}
    for a in apps:
        if a.status == A.WITHDRAWN:
            continue
        s = getattr(a, "screening", None)
        out[key[s.result] if s else "not_screened"] += 1
    return out


# --- notice texts (D10: HR copies them into an email) ------------------------------------------------------

def result_text(app):
    s = getattr(app, "screening", None)
    if s is None or s.result == S.INCOMPLETE:
        return None
    p, a = app.posting, app.applicant
    head = (f"Dear {a.first_name} {a.surname},\n\n"
            f"Thank you for applying for {p.position_title} ({p.vacancy_id}), Control No. {app.control_no}.\n\n")
    if s.result == S.QUALIFIED:
        body = ("Your application passed the preliminary evaluation: you meet the minimum qualification "
                "standards of the position. We will tell you the schedule of the next step of the assessment.")
    else:
        body = ("After the preliminary evaluation, we regret that your application cannot proceed to the "
                f"comparative assessment. Reason: {s.reason}\n\n"
                "We will keep your application on file and encourage you to apply for future vacancies.")
    return head + body + "\n\nThank you,\n" + AP._sign_off()
