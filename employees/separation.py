"""
Date of separation: resignation, retirement, termination or death (Employee.separation_date).

Owner request 2026-12-23: HR Processors and HR Administrators may set, correct or clear it (before: the System
Administrator only). A reason is required, the change goes to the employee's edit history (and so the Audit Log),
and nobody sets their own.

Saving the date never closes the login, archives the record or changes a leave or CTO balance. It is what
Dashboard v2 and the record-retention list read (the Home headcount follows active and archived status only). The CTO separation status and last day of service
(cto/separation.py) are separate: they are set before the person leaves.
"""

from django.core.exceptions import ValidationError
from django.db import transaction

from accounts.models import RoleAssignment

from .models import EmployeeEditHistory

LABEL = "Separation date"


def can_record_separation_date(actor):
    return actor is not None and (actor.has_role(RoleAssignment.HR_PROCESSOR)
                                  or actor.has_role(RoleAssignment.HR_ADMINISTRATOR))


def date_error(employee, day):
    """Why `day` cannot be this employee's separation date, or ""."""
    if day and employee.date_hired and day < employee.date_hired:
        return f"The separation date cannot be before the date hired ({employee.date_hired:%B %d, %Y})."
    return ""


@transaction.atomic
def set_separation_date(actor, employee, day, reason, user):
    """day None clears it. Returns True if anything changed."""
    if not can_record_separation_date(actor):
        raise ValidationError("Only an HR Processor or HR Administrator can record a separation date.")
    if actor.pk == employee.pk:
        raise ValidationError("You cannot record your own separation date; another HR person must.")
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError("A reason is required.")
    error = date_error(employee, day)
    if error:
        raise ValidationError(error)
    old = employee.separation_date
    if old == day:
        return False
    employee.separation_date = day
    employee.save(update_fields=["separation_date", "updated_at"])
    EmployeeEditHistory.objects.create(
        employee=employee, field_name="separation_date", field_label=LABEL,
        old_value=str(old) if old else "", new_value=str(day) if day else "", reason=reason, changed_by=user)
    return True
