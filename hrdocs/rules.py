"""Who may see and do what (plan section 4), and which revision is current (decision D1).

Visibility levels: All staff; Supervisors and management (a Supervisor line in force, OIC included, the AO,
the COH, HR); HR and management (HR Processors, HR Administrators, the AO, the COH). The absent approver of
an OIC keeps view-only reach (viewing=True), as everywhere in the HRMS. Retired documents are seen by HR
only (D9 = B). Only an HR Administrator publishes, retires, restores or changes visibility (D2 = A).
"""

from django.utils import timezone

from accounts.models import RoleAssignment as R

from .models import HRDocument, HRDocumentRevision as Rev


def is_hr(acting):
    return acting is not None and (acting.has_role(R.HR_PROCESSOR) or acting.has_role(R.HR_ADMINISTRATOR))


def is_hr_admin(acting):
    return acting is not None and acting.has_role(R.HR_ADMINISTRATOR)


def _management(acting):
    return acting.has_role(R.ADMINISTRATIVE_OFFICER, viewing=True) or \
        acting.has_role(R.CHIEF_OF_HOSPITAL, viewing=True) or is_hr(acting)


def may_view_level(acting, level):
    if level == HRDocument.ALL:
        return True                     # any logged-in person
    if acting is None:
        return False
    if level == HRDocument.SUPERVISORS:
        return acting.has_role(R.SUPERVISOR, viewing=True) or _management(acting)
    if level == HRDocument.HR_MGMT:
        return _management(acting)
    return False


def levels_for(acting):
    return [lvl for lvl, _ in HRDocument.VISIBILITY_CHOICES if may_view_level(acting, lvl)]


def current_revision(doc, today=None, revisions=None):
    """The published revision with the latest effective date on or before today (D1: a future-dated
    revision appears on its effective date; until then the previous one stays current)."""
    today = today or timezone.localdate()
    revs = revisions if revisions is not None else list(doc.revisions.all())
    live = [r for r in revs if r.status == Rev.PUBLISHED and r.effective_date and r.effective_date <= today]
    if not live:
        return None
    return max(live, key=lambda r: (r.effective_date, r.published_at or r.uploaded_at, r.pk))


def scheduled_revisions(doc, today=None, revisions=None):
    today = today or timezone.localdate()
    revs = revisions if revisions is not None else list(doc.revisions.all())
    return sorted((r for r in revs if r.status == Rev.PUBLISHED and r.effective_date and r.effective_date > today),
                  key=lambda r: r.effective_date)


def revision_state(rev, current, today=None):
    """Draft / Withdrawn / Scheduled / Current / Superseded. Worked out, never stored."""
    today = today or timezone.localdate()
    if rev.status == Rev.DRAFT:
        return "Draft"
    if rev.status == Rev.WITHDRAWN:
        return "Withdrawn"
    if rev.effective_date and rev.effective_date > today:
        return "Scheduled"
    return "Current" if current and rev.pk == current.pk else "Superseded"


def replaced_on(rev, revisions, today=None):
    """For a superseded revision: the effective date of the revision that replaced it."""
    today = today or timezone.localdate()
    later = [r.effective_date for r in revisions if r.status == Rev.PUBLISHED and r.effective_date
             and r.pk != rev.pk and rev.effective_date and rev.effective_date < r.effective_date <= today]
    return min(later) if later else None


def document_state(doc, today=None, revisions=None):
    """For HR's list: Retired / Current / Scheduled / Draft / No file yet."""
    revs = revisions if revisions is not None else list(doc.revisions.all())
    if doc.retired_on:
        return "Retired"
    if current_revision(doc, today, revs):
        return "Current"
    if scheduled_revisions(doc, today, revs):
        return "Scheduled"
    if any(r.status == Rev.DRAFT for r in revs):
        return "Draft"
    return "Nothing published"


def staff_may_see(doc, acting, today=None, revisions=None):
    """A staff member sees a document only if it is not retired, has a current revision and its level allows."""
    if doc.retired_on or not may_view_level(acting, doc.visibility):
        return False
    return current_revision(doc, today, revisions) is not None


def keep_until(replaced):
    """Superseded and retired versions are kept at least this long (owner, from the Records Officer, 2026-12-06:
    3 years, read as from the date a version was replaced or retired). Shown only; nothing is ever deleted."""
    from django.conf import settings

    if not replaced:
        return None
    years = getattr(settings, "HR_DOCUMENT_RETENTION_YEARS", 3)
    try:
        return replaced.replace(year=replaced.year + years)
    except ValueError:            # Feb 29
        return replaced.replace(year=replaced.year + years, day=28)
