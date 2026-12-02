"""When the Performance module is in use (owner decision 2026-12-02, Option A).

The module reaches the live server with Deploy 1, ahead of the COH's approval of
the regular-staff track memo and of the privacy notice. Until
settings.PERFORMANCE_START_DATE (env BDH_HRIS_PERFORMANCE_START, default
Jan 11, 2027) its menu items, home card and waiting counts are hidden, the daily
jobs (pm_finalize, pm_reminders) do nothing, and its pages show "not yet in use".
Only Performance Setup (settings and forms) and Deduction Criteria stay open, so
HR can prepare. No data is changed. A blank start date means the module is in use.
"""

from functools import wraps

from django.conf import settings
from django.shortcuts import render
from django.test import override_settings
from django.utils import timezone


def start_date():
    return getattr(settings, "PERFORMANCE_START_DATE", None)


def in_use(today=None):
    start = start_date()
    return start is None or (today or timezone.localdate()) >= start


def in_use_required(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        # Signed-out users fall through to the view, which sends them to login.
        if not in_use() and request.user.is_authenticated:
            return render(request, "performance/not_in_use.html", {"start": start_date()})
        return view(request, *args, **kwargs)
    return wrapper


# The module's own tests switch it on (setUpModule / tearDownModule in each test file).
_IN_USE = override_settings(PERFORMANCE_START_DATE=None)


def enable_for_tests():
    _IN_USE.enable()


def disable_after_tests():
    _IN_USE.disable()
