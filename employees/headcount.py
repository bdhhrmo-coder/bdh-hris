"""One shared definition of "current staff" for every headcount.

Current staff = an active account that is not archived. Home, the classic
Dashboard and its reports all count from here, so the figures cannot drift
apart (owner decision 2026-12-12: the Dashboard leaves out archived
employees, like Home). The Dashboard v2 counts staff as of a date
(dashboard/measures/base.py Ctx.employees), which also leaves out archived
employees.
"""
from employees.models import Employee


def current_staff():
    return Employee.objects.filter(is_active=True, archived_at__isnull=True)


def headcount(section=None):
    qs = current_staff()
    if section is not None:
        qs = qs.filter(sections=section)
    return qs.distinct().count()
