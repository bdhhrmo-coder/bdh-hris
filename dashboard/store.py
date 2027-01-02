"""Dashboard settings (targets, SLA days, thresholds) with history.

A setting is read as in force on a day: the DashboardSetting row with the
latest effective_from on or before that day. With no row, DEFAULTS applies.
A default of None means "not set": the measure shows its value with no target
(no target is ever invented - see the plan, KPI dictionary rules).
"""

from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from accounts.page_cache import is_on, once

from .models import DashboardSetting

# key: (default, label, help)
DEFAULTS = {
    # Owner decision 2026-10-06.
    "target.AT-02": ("5", "Absenteeism rate, highest acceptable (%)", "Owner decision 2026-10-06"),
    # Starting thresholds proposed in the plan (D5); HR may change them.
    "attention.step_days": ("5", "Working days at one step before a request is flagged (when no SLA is set)", ""),
    "attention.cto_days": ("30", "Flag CTO credits expiring within (days)", ""),
    "attention.contract_days": ("60", "Flag COSP contracts ending within (days)", ""),
    "attention.biometric_days": ("7", "Flag when the latest biometric record is older than (days)", ""),
    "attention.forced_leave_month": ("10", "Start flagging forced-leave shortfall from month (1-12)", ""),
    "attention.watch_days": ("1", "Mark a request 'Watch' this many working days before its SLA", ""),
    # Targets with no official figure yet: None until HR enters one.
    "target.WF-05": (None, "Turnover rate, highest acceptable (%)", ""),
    "target.WF-10": (None, "Overtime hours in the period, highest acceptable", ""),
    "target.PM-01": (None, "Evaluation completion, lowest acceptable (%)", ""),
    "target.PM-04": (None, "Development plans agreed, lowest acceptable (%)", ""),
    "target.OP-05": (None, "Requests finished within SLA, lowest acceptable (%)", ""),
    "target.OP-06": (None, "Requests returned for correction, highest acceptable (%)", ""),
    "target.OP-08": (None, "Duty schedule approval, most working days", ""),
    "target.AT-03": (None, "Leave utilization, lowest acceptable (%)", ""),
    "target.AT-05": (None, "Attendance corrections per 100 staff, highest acceptable", ""),
}

# SLA keys are made on the fly: sla.<request type>.<step> and sla.<type>.TOTAL,
# in working days, default None (not set).


def _row(key, day):
    if is_on():  # showing a page: every setting is read once for the page (accounts/page_cache.py)
        rows = once("dashboard_settings", _newest_first)
        return next((r for r in rows.get(key, []) if r.effective_from <= day), None)
    return (DashboardSetting.objects.filter(key=key, effective_from__lte=day)
            .order_by("-effective_from", "-pk").first())


def _newest_first():
    out = {}
    for r in DashboardSetting.objects.order_by("-effective_from", "-pk"):
        out.setdefault(r.key, []).append(r)
    return out


def get(key, day=None):
    """Decimal value in force on `day`, or None when not set."""
    day = day or timezone.localdate()
    row = _row(key, day)
    raw = row.value if row else DEFAULTS.get(key, (None,))[0]
    if raw in (None, ""):
        return None
    try:
        return Decimal(raw)
    except InvalidOperation:
        return None


def get_int(key, day=None, fallback=0):
    v = get(key, day)
    return int(v) if v is not None else fallback


def history(key):
    return DashboardSetting.objects.filter(key=key).select_related("entered_by")


@transaction.atomic
def change(user, key, value, effective_from, approval_ref=""):
    """Adds a row (never edits one). value '' clears the setting from that day."""
    value = (value or "").strip()
    if value:
        try:
            if Decimal(value) < 0:
                raise ValueError
        except (InvalidOperation, ValueError):
            raise ValueError("Enter a number of zero or more, or leave it blank to clear it.")
    return DashboardSetting.objects.create(key=key, value=value, effective_from=effective_from,
                                           approval_ref=(approval_ref or "").strip()[:120], entered_by=user)
