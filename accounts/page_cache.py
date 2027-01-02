"""Look up roles and sections ONCE per page (go-live performance, owner request 2026-12-30; CLAUDE.md §40).

Why: "who may act on this request?" was asked again for every pending request, and each answer read the role
tables again. With 200 staff one page asked the database about 9,000 times and took 5 to 30 seconds.

How: while ONE page is being shown, the role lines in force today and everyone's sections and units are read
once and kept here. The answers follow exactly the same rules; only the repeated reading is gone.

Safe by design:
- It lasts for one page and one person's click. Nothing is kept between pages, so a new OIC, an ended role or a
  transfer counts on the very next page. There is nothing to clear and nothing to restart.
- It is on only while SHOWING a page (GET), and for the menu counts. Saving, approving and returning (POST) and
  the nightly jobs always read the database directly, as before.
- If a role or a section membership is saved while it is on, it is emptied at once.
"""

from contextlib import contextmanager
from contextvars import ContextVar

_store = ContextVar("bdh_page_cache", default=None)


def once(key, work_out):
    """The value of work_out(), worked out once per page. Outside a page: worked out every time."""
    store = _store.get()
    if store is None:
        return work_out()
    if key not in store:
        store[key] = work_out()
    return store[key]


@contextmanager
def page_cache():
    """Turn it on for a block that only READS. Inside another page_cache() it shares that one."""
    if _store.get() is not None:
        yield
        return
    token = _store.set({})
    try:
        yield
    finally:
        _store.reset(token)


def is_on():
    return _store.get() is not None


def clear(**kwargs):
    store = _store.get()
    if store is not None:
        store.clear()


class PageCacheMiddleware:
    """On for pages being shown (GET); off for anything that saves."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method not in ("GET", "HEAD"):
            return self.get_response(request)
        with page_cache():
            return self.get_response(request)


# -- the two things kept ------------------------------------------------------------------------------

def roles_today():
    """({employee id: role lines in force today}, {employee id: {(role, section, unit)} handed to an OIC})."""
    def read():
        from .models import RoleAssignment

        lines, handed = {}, {}
        for ra in RoleAssignment.objects.filter(RoleAssignment.in_force_q()).select_related("section", "unit"):
            lines.setdefault(ra.employee_id, []).append(ra)
            if ra.is_oic and ra.delegated_by_id:
                handed.setdefault(ra.delegated_by_id, set()).add((ra.role, ra.section_id, ra.unit_id))
        return lines, handed

    return once("roles", read)


def area_ids(employee, field):
    """Ids of the employee's sections or units (field = "sections" / "units")."""
    if not is_on():
        return set(getattr(employee, field).values_list("id", flat=True))

    def read():
        through = getattr(type(employee), field).through
        out = {}
        for emp_id, area_id in through.objects.values_list("employee_id", f"{field[:-1]}_id"):
            out.setdefault(emp_id, set()).add(area_id)
        return out

    return once(field, read).get(employee.pk, set())


def connect():
    """Called when the system starts (accounts/apps.py): a role or membership saved mid-page empties the cache."""
    from django.db.models.signals import m2m_changed, post_delete, post_save

    from employees.models import Employee

    from .models import RoleAssignment

    post_save.connect(clear, sender=RoleAssignment, dispatch_uid="page_cache_role_saved")
    post_delete.connect(clear, sender=RoleAssignment, dispatch_uid="page_cache_role_deleted")
    for field in (Employee.sections, Employee.units):
        m2m_changed.connect(clear, sender=field.through, dispatch_uid=f"page_cache_{field.through.__name__}")
