"""Who may read and act on incident reports (AO-10 Section 5; plan of 2026-12-24). Checked on the server for
every page; a report a person may not read answers "not found".

  Reporter            own reports: what they wrote, the status and the feedback
  Unit / Section Head reports of incidents in their area, only while open, never "PSO only" ones
  PSO (and alternate) everything
  PSC members, COH    read everything
  DPO, IPC Nurse, Safety Officer   read the reports of their own concern
  AO, HR, System Administrator     nothing, unless they also hold one of the above
"""

from django.db.models import Q

from accounts.models import RoleAssignment as R
from leave.permissions import employees_with_role

from .models import IncidentFocal, IncidentReport as IR

FOCAL_TYPES = {IncidentFocal.DPO: ["Records/ data privacy/ EMR"],
               IncidentFocal.IPC: ["Needlestick/ sharps injury", "Blood/ body fluid exposure"]}


def is_pso(acting):
    return acting is not None and acting.has_role(R.PATIENT_SAFETY_OFFICER)


def reads_log(acting):
    """The whole Incident Log and the summary: PSO, PSC members, COH (an OIC for the COH included)."""
    return acting is not None and any(acting.has_role(role, viewing=True) for role in (
        R.PATIENT_SAFETY_OFFICER, R.PATIENT_SAFETY_COMMITTEE, R.CHIEF_OF_HOSPITAL))


def _area_q(acting):
    """Reports in the person's Supervisor areas. A Supervisor line with no scope gives nothing here."""
    q = Q(pk__in=[])
    if acting is None:
        return q
    for ra in acting.active_role_assignments().filter(role=R.SUPERVISOR):
        if ra.unit_id:
            q |= Q(unit_id=ra.unit_id)
        elif ra.section_id:
            q |= Q(section_id=ra.section_id)
    return q


def is_area_head(acting):
    return acting is not None and acting.active_role_assignments().filter(role=R.SUPERVISOR).filter(
        Q(unit__isnull=False) | Q(section__isnull=False)).exists()


def area_reports(acting):
    return IR.objects.filter(_area_q(acting), pso_only=False,
                             status__in=[IR.SUBMITTED, IR.OPEN, IR.REVIEW, IR.ACTIONS])


def focal_kinds(acting):
    if acting is None:
        return []
    return list(IncidentFocal.objects.filter(employee=acting).values_list("kind", flat=True))


def _concern_q(kind):
    if kind == IncidentFocal.SAFETY:
        return Q(person="Personnel")
    q = Q()
    for name in FOCAL_TYPES[kind]:
        q |= Q(types__contains=f"|{name}|") | Q(category=name)
    return q


def concern_reports(kind):
    return IR.objects.filter(_concern_q(kind)).exclude(status=IR.NOT_LOGGED)


def readable(acting):
    """Every report the person may open in full (the reporter's own page is narrower, see views.detail)."""
    if acting is None:
        return IR.objects.none()
    if reads_log(acting):
        return IR.objects.all()
    ids = set(area_reports(acting).values_list("pk", flat=True))
    for kind in focal_kinds(acting):
        ids |= set(concern_reports(kind).values_list("pk", flat=True))
    return IR.objects.filter(pk__in=ids)


def may_comment(acting, r):
    """Part E: the head of the area, while the report is open."""
    return acting is not None and r.is_open and area_reports(acting).filter(pk=r.pk).exists()


def area_heads(r):
    """Who is told about a new report: the unit head(s); with none, the section head(s)."""
    heads = [(e, e.active_role_assignments().filter(role=R.SUPERVISOR)) for e in employees_with_role(R.SUPERVISOR)]
    if r.unit_id:
        found = [e for e, lines in heads if any(ra.unit_id == r.unit_id for ra in lines)]
        if found:
            return found
    return [e for e, lines in heads if any(ra.section_id == r.section_id and not ra.unit_id for ra in lines)]


def psos():
    return list(employees_with_role(R.PATIENT_SAFETY_OFFICER))


def cohs():
    return list(employees_with_role(R.CHIEF_OF_HOSPITAL))
