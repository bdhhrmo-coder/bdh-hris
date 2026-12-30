"""One action at a time on one record (go-live check, 2026-12-30; CLAUDE.md §41).

Found by loadtest/race.py: when two people (or two clicks) acted on the same request at the same second, both
were accepted, and a regular leave could be deducted twice. With this, the second one waits a moment, reads the
request as the first one left it, and is told that the step was already done. No rule, route or role changes.
"""
from functools import wraps

from django.db import connection, transaction


def one_at_a_time(model):
    """For a view that acts on ONE record (`pk` in its address). Saving only (POST); opening a page never waits.
    The record is locked first, so the view then reads its latest status. All is saved, or nothing is."""
    def wrap(view):
        @wraps(view)
        def inner(request, pk, *args, **kwargs):
            if request.method != "POST":
                return view(request, pk, *args, **kwargs)
            with transaction.atomic():
                list(model.objects.select_for_update().filter(pk=pk).order_by("pk").values_list("pk", flat=True))
                return view(request, pk, *args, **kwargs)
        return inner
    return wrap


def lock_numbering(name):
    """Before working out the next JO- / VR- / IR- / REC- number: two people filing at the same moment take turns,
    so they never get the same number. Released when the filing is saved. PostgreSQL only (nothing to do on SQLite)."""
    if connection.vendor == "postgresql":
        with connection.cursor() as c:
            c.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [f"numbering:{name}"])
