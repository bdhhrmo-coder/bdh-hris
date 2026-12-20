"""Vehicles start date (settings.VEHICLES_START_DATE; blank = in use). Before it, the menu items and counts
are hidden and the request pages say "not yet in use". "Vehicles and Drivers" stays open so HR and the
Dispatcher can set up first. No data is changed. Same pattern as joborders/availability.py."""

from functools import wraps

from django.conf import settings
from django.shortcuts import render
from django.utils import timezone


def start_date():
    return getattr(settings, "VEHICLES_START_DATE", None)


def in_use(today=None):
    start = start_date()
    return start is None or (today or timezone.localdate()) >= start


def in_use_required(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not in_use() and request.user.is_authenticated:
            return render(request, "vehicles/not_in_use.html", {"start": start_date()})
        return view(request, *args, **kwargs)
    return wrapper
