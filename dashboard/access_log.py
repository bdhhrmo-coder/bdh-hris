"""Write and check the dashboard access log (hash-chained, append-only).

Owner decision 2026-12-11 (full brief): dashboard page views, record lists,
exports, setting changes and Action Center changes are logged. Other modules
are unchanged (CLAUDE.md 13 still applies to them)."""

from django.db import transaction
from django.utils import timezone

from .models import AccessLog

GENESIS = "0" * 64


@transaction.atomic
def write(user, kind, page, detail=""):
    last = AccessLog.objects.select_for_update().order_by("-pk").first()
    row = AccessLog(user=user if getattr(user, "is_authenticated", False) else None, kind=kind,
                    page=page[:120], detail=(detail or "")[:500], at=timezone.now(),
                    prev_hash=last.row_hash if last else GENESIS)
    row.row_hash = row.compute_hash()
    row.save()
    return row


def filters_text(params):
    keep = ["period", "year", "month", "quarter", "section", "group"]
    return " ".join(f"{k}={params.get(k)}" for k in keep if params.get(k))


def verify_chain():
    """(ok, first bad row id or None)."""
    prev = GENESIS
    for row in AccessLog.objects.order_by("pk").iterator():
        if row.prev_hash != prev or row.compute_hash() != row.row_hash:
            return False, row.pk
        prev = row.row_hash
    return True, None
