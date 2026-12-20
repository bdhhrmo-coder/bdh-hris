"""Forced (Mandatory) Leave and Special Privilege Leave (owner decisions 2026-12-02, Round 1 issue 4,
Decisions 2A, 3A and 4A).

Rule source: CSC MC No. 41, s. 1998 (Omnibus Rules on Leave), as amended:
  - Sec. 25: at least 5 working days of forced leave a year for staff with 10 or more VL days; it is vacation
    leave, so it is CHARGED TO VL. Days the head of office cancels for exigency of the service are not deducted.
  - Sec. 21: Special Privilege Leave, up to 3 days a calendar year, non-cumulative.

How the HRIS applies it:
  - Forced Leave keeps its own leave type (so CSC Form No. 6 ticks the right box), but when HR records and
    verifies it the days are taken from **VL** (balance checked against VL; the ledger line is on VL).
    Returned / rejected / cancelled -> the VL days come back (leave.views._restore_credits).
  - SPL: 3 days a calendar year, not carried over, NOT charged to VL (Decision 3A, owner to confirm against
    BDH practice) - set by migration leave 0009 (ANNUAL_CAP 3, non-cumulative).
  - Unused forced days at year end are NOT deducted by the system (Decision 4A): HR sees the shortfall list
    (`shortfall_list`) and decides, as today.
  - COSP staff are untouched: both types are for Regular staff only.
"""

from datetime import date
from decimal import Decimal

from django.db.models import Sum

FORCED_CODE = "MANDATORY"
CHARGED_TO_CODE = "VL"
FORCED_DAYS_A_YEAR = Decimal("5")   # CSC Sec. 25
FORCED_APPLIES_FROM_VL = Decimal("10")  # staff with at least 10 VL days must take it


def charged_type(leave_type):
    """The leave type whose credits a leave of `leave_type` uses (Forced Leave -> VL)."""
    from .models import LeaveType

    if leave_type.code == FORCED_CODE:
        return LeaveType.objects.filter(code=CHARGED_TO_CODE).first() or leave_type
    return leave_type


def forced_taken(employee, year):
    """Days of Forced Leave whose days are taken (counted) in `year`."""
    from .models import LeaveApplication

    return LeaveApplication.objects.filter(
        LeaveApplication.counted_q(), employee=employee, leave_type__code=FORCED_CODE, start_date__year=year,
    ).aggregate(t=Sum("number_of_days"))["t"] or Decimal("0")


def forced_status(employee, today=None):
    """{'taken', 'required', 'applies'} for a Regular employee, or None for COSP."""
    from .balances import compute_available_balance
    from .models import LeaveType

    if employee.employment_status != "REGULAR":
        return None
    today = today or date.today()
    vl = LeaveType.objects.filter(code=CHARGED_TO_CODE).first()
    vl_now = compute_available_balance(employee, vl, today) if vl else Decimal("0")
    taken = forced_taken(employee, today.year)
    return {"taken": taken, "required": FORCED_DAYS_A_YEAR,
            "applies": (vl_now or Decimal("0")) + taken >= FORCED_APPLIES_FROM_VL}


def shortfall_list(year, today=None):
    """Regular staff with 10+ VL days who have taken fewer than 5 forced days in `year` (HR's Dec 1 list,
    Decision 4A). Read-only."""
    from employees.models import Employee

    out = []
    for e in Employee.objects.filter(is_active=True, archived_at__isnull=True, employment_status="REGULAR"):
        s = forced_status(e, today or date(year, 12, 1))
        if s and s["applies"] and s["taken"] < s["required"]:
            out.append((e, s["taken"]))
    return out
