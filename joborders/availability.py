"""Job Order start date (settings.JOB_ORDER_START_DATE; blank = in use). Before it, the menu items and
counts are hidden and the filing pages say "not yet in use". The service list, priority targets and the PM
schedule stay open so GSU, ICTU, the AO and HR can set them up first. No data is changed."""

from functools import wraps

from django.conf import settings
from django.shortcuts import render
from django.utils import timezone


def start_date():
    return getattr(settings, "JOB_ORDER_START_DATE", None)


def in_use(today=None):
    start = start_date()
    return start is None or (today or timezone.localdate()) >= start


def in_use_required(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not in_use() and request.user.is_authenticated:
            return render(request, "joborders/not_in_use.html", {"start": start_date()})
        return view(request, *args, **kwargs)
    return wrapper
