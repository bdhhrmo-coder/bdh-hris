"""
Leave routing permissions.

Two chains, chosen per application by LeaveApplication.route (dry-run items
2 and 3, owner decisions 2026-11-03; replaces "regular leave is data entry
only"): COSP leave is approved inside BDH; regular leave goes through the
same internal steps but the COH only recommends it, and it ends "For
Capitol approval" - the HRIS never marks a regular leave approved.
"""

from copy import copy

from accounts.models import RoleAssignment
from accounts.page_cache import area_ids, is_on, once, roles_today
from employees.permissions import get_acting_employee  # re-exported for convenience

from .models import LeaveApplication


# viewing=True (Batch 7, owner 2026-10-13): use in VIEW-ONLY checks. An
# approver who has handed an area to an OIC keeps view access to it but
# cannot act on it; action checks keep the default viewing=False.

def _has_active_role(acting_employee, role_code, viewing=False):
    if acting_employee is None:
        return False
    return acting_employee.has_role(role_code, viewing=viewing)


def is_hr(acting_employee, viewing=False):
    return _has_active_role(acting_employee, RoleAssignment.HR_PROCESSOR, viewing) or _has_active_role(
        acting_employee, RoleAssignment.HR_ADMINISTRATOR, viewing
    )


def is_administrative_officer(acting_employee, viewing=False):
    return _has_active_role(acting_employee, RoleAssignment.ADMINISTRATIVE_OFFICER, viewing)


def is_chief_of_hospital(acting_employee, viewing=False):
    return _has_active_role(acting_employee, RoleAssignment.CHIEF_OF_HOSPITAL, viewing)


def is_supervisor_of(acting_employee, target_employee, viewing=False):
    """
    True if acting_employee holds an active Supervisor (or OIC-as-Supervisor)
    RoleAssignment whose section/unit overlaps the target's assignments.
    """
    if acting_employee is None:
        return False
    target_section_ids = area_ids(target_employee, "sections")
    target_unit_ids = area_ids(target_employee, "units")
    for ra in acting_employee.role_lines(RoleAssignment.SUPERVISOR, viewing=viewing):
        if ra.section_id is None and ra.unit_id is None:
            return True  # hospital-wide supervisor assignment
        if ra.section_id and ra.section_id in target_section_ids:
            return True
        if ra.unit_id and ra.unit_id in target_unit_ids:
            return True
    return False


def employees_with_role(role_code):
    """
    All employees holding an active RoleAssignment of this role code.

    Used for notification fan-out (Phase 10, CLAUDE.md §11): the HR/AO/COH
    routing steps aren't assigned to a named individual per request — any
    holder of that role may act — so "who should be notified" for those
    steps is every current holder of the role, the same set implicitly
    used by is_hr/is_administrative_officer/is_chief_of_hospital above.
    """
    from employees.models import Employee

    # Batch 7: same test as has_role (dates in force, OIC hand-over), so an
    # OIC is notified only during the OIC period and the absent approver
    # is not notified for the area handed over.
    if is_on():  # showing a page: from the role lines already read for it
        employee_ids = [pk for pk in roles_today()[0] if Employee(pk=pk).has_role(role_code)]
        return Employee.objects.filter(pk__in=employee_ids).distinct()
    candidate_ids = set(RoleAssignment.objects.filter(role=role_code, is_active=True).values_list(
        "employee_id", flat=True
    ))
    employee_ids = [e.pk for e in Employee.objects.filter(pk__in=candidate_ids) if e.has_role(role_code)]
    return Employee.objects.filter(pk__in=employee_ids).distinct()


def hr_employees():
    """Every active HR Processor or HR Administrator — mirrors is_hr's
    either/or check, but returns the people instead of testing one."""
    return employees_with_role(RoleAssignment.HR_PROCESSOR) | employees_with_role(RoleAssignment.HR_ADMINISTRATOR)


def supervisors_of(target_employee):
    """
    Every employee who is an active Supervisor (or OIC-as-Supervisor) of
    target_employee's sections/units — mirrors is_supervisor_of's logic,
    but returns every matching supervisor instead of testing one candidate,
    for notification fan-out.
    """
    return [
        candidate
        for candidate in employees_with_role(RoleAssignment.SUPERVISOR)
        if is_supervisor_of(candidate, target_employee)
    ]


# -- No self-approval; next level up (owner decision 2026-10-26) ------------
#
# Nobody acts on a request they filed (or, for an Exchange of Duty, a
# request they are a party to), at any step. Who acts instead:
#   Supervisor step - a Supervisor one level ABOVE the filer. For an
#       ordinary employee that is any Supervisor of their section/unit, as
#       before. For a filer who is a Supervisor themself, only someone with
#       a broader assignment counts: a unit head's request goes to the
#       section-wide Supervisor (e.g. the Chief Nurse), never to a fellow
#       head of the same unit. If there is nobody above, the AO endorses
#       (hierarchy COH -> AO -> Section Heads); if the AO is the filer, the
#       COH (the AO's own request goes straight to the COH).
#   HR / ICTU step  - any other holder of that role.
#   AO step         - the AO; if the AO is the filer, the COH.
#   COH step        - the COH, never on their own request.
# The person who acts is stamped with their own name and position, so the
# printout shows exactly who endorsed.
# View-only checks (viewing=True) are not affected.

def _ids(filers):
    return {f.pk for f in filers}


def _supervisor_assignments(employee, viewing=False):
    return employee.role_lines(RoleAssignment.SUPERVISOR, viewing=viewing)


def _is_next_level_supervisor(candidate, filer, viewing=False):
    """candidate may endorse filer's request at the Supervisor step."""
    own = _supervisor_assignments(filer)
    if not own:
        return is_supervisor_of(candidate, filer, viewing)
    if any(ra.section_id is None and ra.unit_id is None for ra in own):
        return False  # hospital-wide already; nobody above at Supervisor level
    own_section_ids = {ra.section_id for ra in own if ra.section_id}
    filer_section_ids = area_ids(filer, "sections")
    for ra in _supervisor_assignments(candidate, viewing):
        if ra.section_id is None and ra.unit_id is None:
            return True
        if ra.section_id and ra.section_id in filer_section_ids and ra.section_id not in own_section_ids:
            return True
    return False


OIC_LABELS = {RoleAssignment.ADMINISTRATIVE_OFFICER: "the AO", RoleAssignment.CHIEF_OF_HOSPITAL: "the COH"}


def _with_role_except(role_code, filers):
    excluded = _ids(filers)
    people = [e for e in once(("people", role_code), lambda: list(employees_with_role(role_code)))
              if e.pk not in excluded]
    if role_code in OIC_LABELS:
        # Item 5: someone at the AO / COH step only as OIC is told so in their notices
        # (notifications.services.notify reads this mark).
        for i, e in enumerate(people):
            if holds_only_as_oic(e, role_code):
                people[i] = e = copy(e)  # the mark must not follow this person into another role's list
                e.oic_notice_prefix = f"As OIC for {OIC_LABELS[role_code]}: "
    return people


def coh_step_actors(filers):
    return _with_role_except(RoleAssignment.CHIEF_OF_HOSPITAL, filers)


def ao_step_actors(filers):
    """The AO; the COH instead when the AO is the filer."""
    return _with_role_except(RoleAssignment.ADMINISTRATIVE_OFFICER, filers) or coh_step_actors(filers)


# -- Two-level endorsement (owner decision 2026-10-27, Option B) -------------
# Where an ordinary employee's unit has a unit head AND the section has a
# section-wide Supervisor above it (Nursing: unit head, then Chief Nurse),
# the Supervisor step is done twice, in order:
#   SUBMITTED --unit head--> ENDORSED_BY_UNIT_HEAD --section head--> ENDORSED_BY_SUPERVISOR
# A unit with no head, or a section with no section-wide Supervisor, keeps
# the single Supervisor step. A filer who is a Supervisor (a unit head)
# has no unit step: their request goes straight to the section head.

def _unit_level_endorsers(filers):
    """Unit heads (unit-scoped Supervisors, incl. an OIC) of an ordinary filer's unit."""
    out = []
    for s in _with_role_except(RoleAssignment.SUPERVISOR, filers):
        s_units = {ra.unit_id for ra in _supervisor_assignments(s) if ra.unit_id}
        if not s_units:
            continue
        for f in filers:
            if _supervisor_assignments(f):
                continue  # a Supervisor's own request has no unit step
            if s_units & area_ids(f, "units"):
                out.append(s)
                break
    return out


def _covers_at_section_level(candidate, filer):
    if _supervisor_assignments(filer):
        return _is_next_level_supervisor(candidate, filer)
    filer_section_ids = area_ids(filer, "sections")
    for ra in _supervisor_assignments(candidate):
        if ra.section_id is None and ra.unit_id is None:
            return True
        if ra.section_id and ra.section_id in filer_section_ids:
            return True
    return False


def _section_level_endorsers(filers):
    return [s for s in _with_role_except(RoleAssignment.SUPERVISOR, filers)
            if any(_covers_at_section_level(s, f) for f in filers)]


def _is_coh_filed(filers):
    return any(f.has_role(RoleAssignment.CHIEF_OF_HOSPITAL) for f in filers)


def endorsers_for(filers):
    """Who acts FIRST at the Supervisor step for a request filed by `filers`
    (one employee, or both parties of an Exchange of Duty): the unit head
    when there is one, otherwise the section-level Supervisor, otherwise the
    AO (or the COH for the AO's own request). Never a filer; nobody when a
    filer is the COH (no level above)."""
    filers = list(filers)
    if _is_coh_filed(filers):
        return []
    return _unit_level_endorsers(filers) or _section_level_endorsers(filers) or ao_step_actors(filers)


def second_endorsers_for(filers):
    """Who endorses after the unit head (the section-level Supervisor)."""
    filers = list(filers)
    if _is_coh_filed(filers):
        return []
    return _section_level_endorsers(filers)


def needs_unit_step(filers):
    """True when the Supervisor step is done twice (unit head, then section head)."""
    filers = list(filers)
    return not _is_coh_filed(filers) and bool(_unit_level_endorsers(filers)) \
        and bool(_section_level_endorsers(filers))


UNIT_STEP = "UNIT"              # the endorsement leads to ENDORSED_BY_UNIT_HEAD
SUPERVISOR_STEP = "SUPERVISOR"  # the endorsement completes the Supervisor step


def supervisor_step_result(acting_employee, filers, after_unit_endorsement=False):
    """What an endorsement by acting_employee does now: UNIT_STEP,
    SUPERVISOR_STEP, or None when this person may not endorse at this point."""
    if acting_employee is None:
        return None
    filers = list(filers)
    if after_unit_endorsement:
        return SUPERVISOR_STEP if acting_employee.pk in _ids(second_endorsers_for(filers)) else None
    if acting_employee.pk not in _ids(endorsers_for(filers)):
        return None
    return UNIT_STEP if needs_unit_step(filers) else SUPERVISOR_STEP


def can_endorse(acting_employee, filers):
    """May act at the FIRST Supervisor endorsement."""
    return acting_employee is not None and acting_employee.pk in _ids(endorsers_for(filers))


def can_endorse_second(acting_employee, filers):
    """May act at the second (section head) endorsement, after the unit head."""
    return acting_employee is not None and acting_employee.pk in _ids(second_endorsers_for(filers))


# -- Endorser may not also act at the HR step (owner decision 2026-11-03,
# Option B). Whoever endorsed a request in its current cycle (unit head or
# Supervisor step) cannot process it at the HR step; another HR Processor or
# HR Administrator must. A return and resubmission starts a new cycle.
# ENDORSED_BY_ONE_UNIT_HEAD: the first of two unit heads on a cross-unit Exchange of Duty (2026-11-26).
_ENDORSED_STATUSES = ("ENDORSED_BY_ONE_UNIT_HEAD", "ENDORSED_BY_UNIT_HEAD", "ENDORSED_BY_SUPERVISOR")


def endorser_ids(obj):
    """Employee ids of everyone who endorsed `obj` (any request with an
    `actions` log) since it was last submitted."""
    if obj is None or getattr(obj, "pk", None) is None:
        return set()
    actions = list(obj.actions.select_related("acted_by__employee").order_by("acted_at", "pk"))
    start = 0
    for i, a in enumerate(actions):
        if a.resulting_status == "SUBMITTED":
            start = i
    ids = set()
    for a in actions[start:]:
        if a.resulting_status in _ENDORSED_STATUSES:
            emp = getattr(a.acted_by, "employee", None)
            if emp is not None:
                ids.add(emp.pk)
    return ids


# -- Pilot Item 5 (owner decisions 2026-11-24, revised 2026-11-25): an OIC for the AO or the COH
#    who already acted on the same request earlier in this cycle may act again; the system adds
#    the remark automatically (any remark they type is kept after it).
OIC_REPEAT_TAG = "[OIC - acted earlier on this request]"
_CYCLE_START_ACTIONS = ("submit", "resubmit", "file", "edit")


def holds_only_as_oic(acting_employee, role):
    """True when the person can act in `role` right now only through an OIC designation."""
    if acting_employee is None:
        return False
    lines = acting_employee.role_lines(role)
    return bool(lines) and all(ra.is_oic for ra in lines)


def _cycle_actions(obj):
    """Actions on `obj` since it was last (re)submitted, oldest first."""
    if obj is None or getattr(obj, "pk", None) is None:
        return []
    actions = list(obj.actions.select_related("acted_by__employee").order_by("acted_at", "pk"))
    start = 0
    for i, a in enumerate(actions):
        if getattr(a, "resulting_status", None) == "SUBMITTED" or a.action in _CYCLE_START_ACTIONS:
            start = i + 1
    return actions[start:]


def acted_this_cycle_ids(obj):
    """Employee ids of everyone who took an action on `obj` since it was last (re)submitted."""
    ids = set()
    for a in _cycle_actions(obj):
        emp = getattr(a.acted_by, "employee", None) if a.acted_by_id else None
        if emp is not None:
            ids.add(emp.pk)
    return ids


# Audit fix F2 (owner Decision 1, 2026-11-26): wording of the remark an OIC types to act again.
_DONE_VERB = {"approve": "Approved", "recommend": "Recommended", "recommend_capitol": "Recommended",
              "review": "Reviewed", "return": "Returned", "reject": "Rejected", "endorse": "Endorsed",
              "validate": "Validated", "process": "Processed", "record": "Recorded"}
_EARLIER_VERB = {"approve": "approving", "endorse": "endorsing", "endorse_unit": "endorsing", "endorse_unit_first": "endorsing",
                 "record": "recording", "process": "processing", "validate": "validating", "review": "reviewing",
                 "recommend": "recommending", "submit_reason": "submitting the carry-over reason for"}
OIC_REMARK_NEEDED = ("You acted on this request earlier. To act on it again as OIC for {who}, type a remark "
                     "first (it is shown on the request). Nothing was changed.")


def _earlier_verb(obj, employee_pk):
    for a in reversed(_cycle_actions(obj)):
        emp = getattr(a.acted_by, "employee", None) if a.acted_by_id else None
        if emp is not None and emp.pk == employee_pk:
            return _EARLIER_VERB.get(a.action, "acting on")
    return "acting on"


def oic_repeat_guard(acting_employee, obj, step_role, notes, action=None, acted_earlier=None, earlier_verb=None):
    """(error, notes to log). Only for the AO and COH steps, only for a person who holds that role
    right now just as OIC and already acted on this request in this cycle (Item 5; owner Decision 1,
    2026-11-26: a typed remark is required). The logged remark reads, e.g.:
    "[OIC - acted earlier on this request] Approved as OIC for the COH, after recommending it earlier: <remark>".
    `acted_earlier`/`earlier_verb` let records without an action log (carry-over reasons) use it."""
    from accounts.models import RoleAssignment as RA

    notes = (notes or "").strip()
    if step_role not in (RA.ADMINISTRATIVE_OFFICER, RA.CHIEF_OF_HOSPITAL) or acting_employee is None:
        return None, notes
    if not holds_only_as_oic(acting_employee, step_role):
        return None, notes
    if acted_earlier is None:
        acted_earlier = acting_employee.pk in acted_this_cycle_ids(obj)
    if not acted_earlier:
        return None, notes
    who = OIC_LABELS.get(step_role, step_role)
    if not notes:
        return OIC_REMARK_NEEDED.format(who=who), notes
    done = _DONE_VERB.get(action, "Acted")
    earlier = earlier_verb or _earlier_verb(obj, acting_employee.pk)
    return None, f"{OIC_REPEAT_TAG} {done} as OIC for {who}, after {earlier} it earlier: {notes}"[:255]


def exclude_own_endorsements(qs, acting_employee, hr_status="ENDORSED_BY_SUPERVISOR"):
    """Drop from a queue the items waiting at the HR step that acting_employee endorsed."""
    if acting_employee is None:
        return qs
    blocked = [o.pk for o in qs.filter(status=hr_status) if acting_employee.pk in endorser_ids(o)]
    return qs.exclude(pk__in=blocked) if blocked else qs


def remark_suffix(obj):
    """' Remark: "..."' from the latest action of a returned/rejected request
    (owner request 2026-11-03: the filer must see why it was returned)."""
    last = obj.actions.order_by("-acted_at", "-pk").first() if obj.pk else None
    notes = strip_oic_tag(last.notes) if last else ""
    return f' Remark: "{notes}"' if notes else ""


def strip_oic_tag(notes):
    """The remark as the approver typed it, without the OIC wording (Item 5): the full text
    stays on the request and in the Audit Log, but the filer's notice quotes only the remark."""
    import re

    notes = notes or ""
    if notes.startswith(OIC_REPEAT_TAG):
        notes = re.sub(r"^" + re.escape(OIC_REPEAT_TAG) + r" [^:]*?: ", "", notes, count=1)
        # older automatic form (before Decision 1): "... Acted as OIC for X; this person also acted ..."
        notes = re.sub(r"^" + re.escape(OIC_REPEAT_TAG) + r" Acted as OIC for [^;]*; this person also acted at "
                       r"an earlier step\.\s*", "", notes)
    return notes.strip()


RETURN_NEEDS_REMARK = "Please type a remark explaining why it is being returned or rejected. Nothing was changed."


def can_act_hr_step(acting_employee, filers, obj=None):
    return (is_hr(acting_employee) and acting_employee.pk not in _ids(filers)
            and acting_employee.pk not in endorser_ids(obj))


def can_act_ao_step(acting_employee, filers):
    return acting_employee is not None and acting_employee.pk in _ids(ao_step_actors(filers))


def can_act_coh_step(acting_employee, filers):
    return acting_employee is not None and acting_employee.pk in _ids(coh_step_actors(filers))


def hr_step_actors(filers, obj=None):
    excluded = _ids(filers) | endorser_ids(obj)
    return [e for e in hr_employees() if e.pk not in excluded]


def can_submit_for(acting_employee, target_employee):
    """An employee may only submit a leave application for themselves."""
    return acting_employee is not None and acting_employee.pk == target_employee.pk


def can_view_application(acting_employee, application):
    """
    Who may open/print a given leave application: the applicant, anyone in
    its routing/monitoring chain (HR, AO, COH), or the applicant's
    supervisor — the same set of people who would ever see it in a queue
    or need to hand the applicant a copy of the form.
    """
    if acting_employee is None:
        return False
    if acting_employee.pk == application.employee_id:
        return True
    if is_hr(acting_employee, True) or is_administrative_officer(acting_employee, True) \
            or is_chief_of_hospital(acting_employee, True):
        return True
    return is_supervisor_of(acting_employee, application.employee, viewing=True)


# Owner decision 2026-11-18 (pilot issue 2): the person who filed a leave
# application can print its form only when every INTERNAL step is complete.
# COSP route: the COH has approved. Regular route: the COH has recommended
# approval (status "For Capitol approval"); the Capitol's own decision happens
# outside the HRIS and is not needed to print. RECORDED is the older regular
# path (filed before 2026-11-03), kept printable so old records are untouched.
PRINT_READY_STATUSES = {
    LeaveApplication.APPROVED,
    LeaveApplication.RECORDED,
    LeaveApplication.FOR_CAPITOL_APPROVAL,
}
PRINT_WAIT_MESSAGE = "Available once all internal approvals are complete."


def print_wait_reason(acting_employee, application):
    """Why this person cannot print this application yet, or None if they can.

    Applies only to the applicant printing their own application, whatever
    other roles they hold. HR, AO, COH and Supervisors printing other
    people's applications are unchanged (can_view_application decides)."""
    if acting_employee is None or acting_employee.pk != application.employee_id:
        return None
    if application.status in (LeaveApplication.RETURNED, LeaveApplication.REJECTED, LeaveApplication.CANCELLED):
        return "A returned, rejected or cancelled application cannot be printed."
    # Owner decision 2026-12-17 (replaces the 2026-11-18 timing for regular leave only): the
    # employee may print their own CSC Form No. 6 as soon as it is submitted. The COSP form
    # (01F04-A, digital stamps) keeps waiting for the COH's approval.
    if not application.is_cosp_route:
        return None
    if application.status in PRINT_READY_STATUSES:
        return None
    return PRINT_WAIT_MESSAGE


CSC6_HR_ONLY_MESSAGE = ("Only HR can print another employee's CSC Form No. 6. "
                        "You can print your own once you have submitted it.")


def may_print_csc6(acting_employee, application):
    """Part B (owner decision 2026-11-27): who may print CSC Form No. 6 of a
    regular employee's leave. HR (HR Processor or HR Administrator) at any
    stage; the filer only their own, once print_wait_reason allows it (since
    2026-12-17: from submission on, never returned, rejected or cancelled). Nobody else: not the
    Chief Nurse, a Unit Head or Supervisor, the AO, the COH, an OIC or the
    System Administrator. Rights follow the person's relationship to the
    form: an HR person's own form follows the filer rule (decision 3, A)."""
    from accounts.models import RoleAssignment as R

    if acting_employee is None:
        return False
    if acting_employee.pk == application.employee_id:
        return print_wait_reason(acting_employee, application) is None
    return any(acting_employee.has_role(r, viewing=True) for r in (R.HR_PROCESSOR, R.HR_ADMINISTRATOR))


def coh_filed_regular(application):
    """The COH's own regular leave has no level above for the Supervisor,
    AO and COH steps: HR records and verifies it and it goes straight to
    "For Capitol approval" (like the COH's other requests, recorded by HR)."""
    return application.route == LeaveApplication.ROUTE_REGULAR and _is_coh_filed([application.employee])


def can_record_capitol_decision(acting_employee, application):
    """HR records a Capitol return or rejection of a regular leave."""
    return (application.status == LeaveApplication.FOR_CAPITOL_APPROVAL and is_hr(acting_employee)
            and acting_employee.pk != application.employee_id)


def capitol_applications_for(acting_employee):
    """Regular leave waiting at the Capitol, for HR (not counted as waiting
    for HR's action: the next move is the Capitol's)."""
    if acting_employee is None or not is_hr(acting_employee):
        return LeaveApplication.objects.none()
    return LeaveApplication.objects.filter(status=LeaveApplication.FOR_CAPITOL_APPROVAL).exclude(
        employee=acting_employee)


def visible_applications_for(acting_employee):
    """
    Applications this user may act on right now, scoped by role AND status.
    Used to build each role's queue — never used for the employee's own
    "my applications" list, which shows everything of theirs regardless of
    status. Both routes share the steps up to the COH.
    """
    if acting_employee is None:
        return LeaveApplication.objects.none()
    A = LeaveApplication
    ids = set()

    if is_hr(acting_employee):
        ids |= set(A.objects.filter(status=A.ENDORSED_BY_SUPERVISOR).values_list("pk", flat=True))
        ids |= {a.pk for a in A.objects.filter(status=A.SUBMITTED, route=A.ROUTE_REGULAR)
                .select_related("employee") if coh_filed_regular(a)}

    for app in A.objects.filter(status=A.PROCESSED_BY_HR).select_related("employee"):
        if can_act_ao_step(acting_employee, [app.employee]):
            ids.add(app.pk)
    for app in A.objects.filter(status=A.RECOMMENDED_BY_AO).select_related("employee"):
        if can_act_coh_step(acting_employee, [app.employee]):
            ids.add(app.pk)
    for app in A.objects.filter(status=A.SUBMITTED).select_related("employee"):
        if can_endorse(acting_employee, [app.employee]):
            ids.add(app.pk)
    for app in A.objects.filter(status=A.ENDORSED_BY_UNIT_HEAD).select_related("employee"):
        if can_endorse_second(acting_employee, [app.employee]):
            ids.add(app.pk)

    # Never one's own application, at any step (owner decision 2026-10-26),
    # and never at the HR step after endorsing it (2026-11-03).
    qs = A.objects.filter(pk__in=ids)
    qs = exclude_own_endorsements(qs, acting_employee)
    return qs.exclude(employee=acting_employee).distinct()
