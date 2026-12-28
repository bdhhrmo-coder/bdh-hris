"""Incident Reports start date (settings.INCIDENTS_START_DATE; blank = in use). Before it, the menu items and counts
are hidden and the pages say "not yet in use". "Incident Settings" stays open so the Patient Safety
Officer can set up first. No data is changed. Same pattern as joborders/availability.py."""

from functools import wraps

from django.conf import settings
from django.shortcuts import render
from django.utils import timezone


def start_date():
    return getattr(settings, "INCIDENTS_START_DATE", None)


def in_use(today=None):
    start = start_date()
    return start is None or (today or timezone.localdate()) >= start


def in_use_required(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not in_use() and request.user.is_authenticated:
            return render(request, "incidents/not_in_use.html", {"start": start_date()})
        return view(request, *args, **kwargs)
    return wrapper
