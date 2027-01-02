"""Monthly snapshots (plan 3.1 Trends, 5.1): every measure for a finished
month, hospital-wide and per section, saved once the month is over. HR
Administrator locks a checked month; a locked month is never recomputed, so
reports of past months can always be reproduced.

Run on the 1st of each month (Windows Task Scheduler):
    manage.py dashboard_snapshot            (the month just ended)
    manage.py dashboard_snapshot 2027 3     (a given month, if not locked)
"""

from calendar import monthrange
from datetime import date
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from .measures import REGISTRY, SAFETY, Ctx
from .models import Snapshot, SnapshotMonth

# Live-only measures (always "now") are not meaningful for a past month.
SKIP = {"OP-02", "OP-07"}


def month_ctx(year, month, section=None):
    """A finished month seen from its last day."""
    end = date(year, month, monthrange(year, month)[1])
    return Ctx(date(year, month, 1), end, date(year, month, 1).strftime("%B %Y"), section, "", today=end)


def _num(v):
    if v is None:
        return None
    try:
        return Decimal(v).quantize(Decimal("0.01"))
    except Exception:  # noqa: BLE001 - a text value is not stored
        return None


@transaction.atomic
def take(year, month):
    from orgstructure.models import Section

    sm = SnapshotMonth.objects.filter(year=year, month=month).first()
    if sm and sm.is_locked:
        raise ValueError(f"{year}-{month:02d} is locked; its figures cannot change.")
    if date(year, month, monthrange(year, month)[1]) >= timezone.localdate():
        raise ValueError("Only a finished month can be saved.")
    if sm is None:
        sm = SnapshotMonth.objects.create(year=year, month=month, computed_at=timezone.now())
    else:
        sm.figures.all().delete()
        sm.computed_at = timezone.now()
        sm.save(update_fields=["computed_at"])
    from . import processing

    scopes = [None] + list(Section.objects.filter(is_active=True))
    rows = []
    all_tracks = None
    for section in scopes:
        ctx = month_ctx(year, month, section)
        if all_tracks is None:
            all_tracks = processing.all_tracks(processing.window_start(ctx.start))
        sids = ctx.section_ids()
        ctx.cache["tracks"] = [t for t in all_tracks if processing.in_scope(t, None, sids)]
        for m in REGISTRY.values():
            if m.id in SKIP or m.domain == SAFETY:  # incidents: confidential, and reclassified later
                continue
            res, status, _ = m.run(ctx)
            rows.append(Snapshot(snapshot_month=sm, measure=m.id, section=section, value=_num(res.value),
                                 count=_num(res.count), base=_num(res.base), status=status, note=res.note[:200]))
    Snapshot.objects.bulk_create(rows)
    return sm, len(rows)


def lock(year, month, user):
    sm = SnapshotMonth.objects.get(year=year, month=month)
    if not sm.is_locked:
        sm.locked_at, sm.locked_by = timezone.now(), user
        sm.save(update_fields=["locked_at", "locked_by"])
    return sm


def figure(measure_id, year, month, section=None):
    """Saved figure for a month, or None."""
    return Snapshot.objects.filter(snapshot_month__year=year, snapshot_month__month=month, measure=measure_id,
                                   section=section).first()
