"""Who does what on a job order (plan section 3). Built on the shared lookups in leave/permissions.py, so the
OIC and next-level-up rules apply as everywhere else. Nobody acts on a job order they filed, at any step."""

from django.conf import settings

from accounts.models import RoleAssignment as R
from leave.permissions import (_section_level_endorsers, _supervisor_assignments, _unit_level_endorsers,
                               ao_step_actors, employees_with_role, is_supervisor_of)

from .models import JobOrder, ServiceType


def _ids(people):
    return {p.pk for p in people}


def gsu_section_name():
    return settings.JOB_ORDER_RULES["GSU_SECTION"]


# -- requesting side ----------------------------------------------------------------------------------------

def office_heads(job_or_filer):
    """The office head who notes the job order: one level up from the filer (unit head, else section head).
    Empty when the next level up is the AO (a section head's job order: the AO notes and approves in one step)
    or for the COH's own job order (no level above; the AO approves it)."""
    filer = job_or_filer.employee if isinstance(job_or_filer, JobOrder) else job_or_filer
    if filer is None or filer.has_role(R.CHIEF_OF_HOSPITAL):
        return []
    return _unit_level_endorsers([filer]) or _section_level_endorsers([filer])


def approvers(job):
    """The AO; the COH for the AO's own job order (ao_step_actors). Never the filer."""
    filers = [job.employee] if job.employee else []
    return ao_step_actors(filers)


def needs_endorsement(job):
    return not job.is_pm and bool(office_heads(job))


def may_endorse(acting, job):
    return acting is not None and job.employee_id != acting.pk and acting.pk in _ids(office_heads(job))


def may_approve(acting, job):
    return acting is not None and job.employee_id != acting.pk and acting.pk in _ids(approvers(job))


def office_supervisors(job):
    """Supervisors over the requesting office (for confirming and viewing; PM jobs have no filer)."""
    out = []
    for s in employees_with_role(R.SUPERVISOR):
        for ra in _supervisor_assignments(s):
            if (ra.unit_id and job.unit_id and ra.unit_id == job.unit_id) or \
                    (ra.section_id and ra.unit_id is None and ra.section_id == job.section_id):
                out.append(s)
                break
    return out


def may_confirm(acting, job):
    """The requester, or the office head instead (plan C8). A PM job: the office's head or its staff."""
    if acting is None or job.status != JobOrder.DONE:
        return False
    if job.employee_id == acting.pk:
        return True
    if acting.pk in _ids(office_heads(job)) or acting.pk in _ids(office_supervisors(job)):
        return job.technician_id != acting.pk
    if job.is_pm:
        return _belongs_to_office(acting, job) and job.technician_id != acting.pk
    return False


def _belongs_to_office(employee, job):
    if job.unit_id:
        return employee.units.filter(pk=job.unit_id).exists()
    return employee.sections.filter(pk=job.section_id).exists()


# -- receiving side -----------------------------------------------------------------------------------------

def gsu_heads():
    """Section-wide Supervisor line(s) on General Services (incl. an OIC in force)."""
    name = gsu_section_name()
    return [s for s in employees_with_role(R.SUPERVISOR)
            if any(ra.section_id and ra.unit_id is None and ra.section.name == name for ra in _supervisor_assignments(s))]


def ictu_staff():
    return employees_with_role(R.ICTU_STAFF)


def receivers(job_or_office):
    office = job_or_office.service_type.receiving_office if isinstance(job_or_office, JobOrder) else job_or_office
    return ictu_staff() if office == ServiceType.ICTU else gsu_heads()


def may_receive(acting, job):
    """Assign / reassign the technician, change the priority at receipt."""
    return acting is not None and job.employee_id != acting.pk and acting.pk in _ids(receivers(job))


def technicians(office):
    """Who can be assigned: active General Services staff (non-IT), or ICTU staff (IT)."""
    from employees.models import Employee

    if office == ServiceType.ICTU:
        return sorted(ictu_staff(), key=lambda e: (e.surname, e.first_name))
    return list(Employee.objects.filter(is_active=True, sections__name=gsu_section_name()).distinct()
                .order_by("surname", "first_name"))


def is_technician_of(acting, job):
    return acting is not None and job.technician_id == acting.pk


def is_receiving_staff(acting, office=None):
    """GSU head, General Services staff, or ICTU staff (the Job Order Queue)."""
    if acting is None:
        return False
    if office in (None, ServiceType.ICTU) and acting.has_role(R.ICTU_STAFF):
        return True
    if office in (None, ServiceType.GSU):
        if acting.pk in _ids(gsu_heads()):
            return True
        return acting.sections.filter(name=gsu_section_name()).exists()
    return False


def is_ao_or_coh(acting, viewing=True):
    return acting is not None and (acting.has_role(R.ADMINISTRATIVE_OFFICER, viewing=viewing)
                                   or acting.has_role(R.CHIEF_OF_HOSPITAL, viewing=viewing))


# -- viewing --------------------------------------------------------------------------------------------------

def can_view(acting, job):
    """Requester, the requesting office's head(s), the AO and COH, and the receiving side (GSU head and the
    assigned technician for GSU jobs; ICTU staff for IT jobs). HR has no special view (plan section 3).
    Sensitive IT jobs: only the requester, office head, ICTU, AO and COH."""
    if acting is None:
        return False
    if job.employee_id == acting.pk or is_ao_or_coh(acting):
        return True
    if job.employee and is_supervisor_of(acting, job.employee, viewing=True):
        return True
    if acting.pk in _ids(office_supervisors(job)):
        return True
    if job.is_pm and _belongs_to_office(acting, job):
        return True
    if job.is_it:
        return acting.has_role(R.ICTU_STAFF, viewing=True)
    if job.service_type.sensitive:
        return False
    return job.technician_id == acting.pk or acting.pk in _ids(gsu_heads())


def can_upload(acting, job):
    """Photos of the problem or the work: the requester, the technician, the receiving side."""
    return acting is not None and (job.employee_id == acting.pk or job.technician_id == acting.pk
                                   or may_receive(acting, job))


def may_print(acting, job):
    return can_view(acting, job)


# -- PM schedule ----------------------------------------------------------------------------------------------

def may_keep_pm(acting, office):
    """GSU head keeps GSU lines; ICTU staff keep IT lines."""
    return acting is not None and acting.pk in _ids(receivers(office))


def may_approve_pm(acting):
    return acting is not None and acting.pk in _ids(ao_step_actors([]))


def may_view_pm(acting):
    return acting is not None and (is_ao_or_coh(acting) or may_keep_pm(acting, ServiceType.GSU)
                                   or may_keep_pm(acting, ServiceType.ICTU))


# -- report ---------------------------------------------------------------------------------------------------

def report_scope(acting):
    """None = no access; 'all'; or a dict {'offices': [GSU/ICTU]} / {'section_ids': [...]} /
    {'all_offices': True}. The HR Administrator gets every office's job orders except the sensitive IT
    services (fix-r5 item 2, owner decisions 2-1 = A and 2-2 = A, 2026-12-17): those are left out of every
    row, count and chart, as if they were not there."""
    if acting is None:
        return None
    if is_ao_or_coh(acting):
        return "all"
    scopes = {}
    if acting.has_role(R.HR_ADMINISTRATOR):
        scopes["all_offices"] = True
    if may_keep_pm(acting, ServiceType.GSU):
        scopes["offices"] = scopes.get("offices", []) + [ServiceType.GSU]
    if acting.has_role(R.ICTU_STAFF, viewing=True):
        scopes["offices"] = scopes.get("offices", []) + [ServiceType.ICTU]
    sections = {ra.section_id for ra in _supervisor_assignments(acting, viewing=True)
                if ra.section_id and ra.unit_id is None}
    if sections:
        scopes["section_ids"] = sorted(sections)
    return scopes or None


def may_manage_settings(acting):
    return acting is not None and acting.has_role(R.HR_ADMINISTRATOR)


def approvers_for_pm():
    return ao_step_actors([])
