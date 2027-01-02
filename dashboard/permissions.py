"""
CLAUDE.md 12: the dashboard is a management-reporting view - headcount,
leave balances, department statistics - so it's scoped the same way the
Employee master-data screen is (employees/permissions.py): HR, AO, COH, and
System Administrator only, not every Employee/Supervisor. Reuses the
existing role checks rather than a new permission scheme.

Dashboard v2 (owner decision 2026-12-11, full brief): the new pages leave the
System Administrator out (CLAUDE.md 3: that role touches HR data only when
technically necessary). The old page keeps its access until DASHBOARD_V2 is on.
"""

from accounts.models import RoleAssignment
from leave.permissions import (  # noqa: F401 (re-exported for dashboard callers)
    get_acting_employee,
    is_administrative_officer,
    is_chief_of_hospital,
    is_hr,
)


def can_view_dashboard(acting_employee):
    if acting_employee is None:
        return False
    if can_view_v2(acting_employee):
        return True
    from django.conf import settings

    if getattr(settings, "DASHBOARD_V2", False):
        return False
    return acting_employee.has_role(RoleAssignment.SYSTEM_ADMINISTRATOR)


def can_view_v2(acting_employee):
    return acting_employee is not None and (
        is_hr(acting_employee, True)
        or is_administrative_officer(acting_employee, True)
        or is_chief_of_hospital(acting_employee, True))


def is_hr_admin(acting_employee, viewing=False):
    return acting_employee is not None and acting_employee.has_role(RoleAssignment.HR_ADMINISTRATOR, viewing=viewing)


def can_manage_actions(acting_employee):
    """Assign owners, set due dates, close items: HR Administrator, AO, COH (acting, not view-only)."""
    return acting_employee is not None and (
        is_hr_admin(acting_employee) or is_administrative_officer(acting_employee)
        or is_chief_of_hospital(acting_employee))


def can_edit_settings(acting_employee):
    return is_hr_admin(acting_employee)


def sees_names(acting_employee):
    """Record lists show names to everyone allowed on the dashboard; leave
    type only to HR (CLAUDE.md 8B)."""
    return can_view_v2(acting_employee)


def shows_leave_type(acting_employee):
    return acting_employee is not None and is_hr(acting_employee, True)


def can_view_safety(acting_employee):
    """The Patient Safety tab: only the people who read the whole Incident Log (Patient Safety Officer, Patient
    Safety Committee, COH; CLAUDE.md 36), never HR or the AO as such, and only once Incident Reports is in use.
    The PSO and the Committee get this tab alone, no staff figures."""
    from incidents.access import reads_log
    from incidents.availability import in_use

    return in_use() and reads_log(acting_employee)
