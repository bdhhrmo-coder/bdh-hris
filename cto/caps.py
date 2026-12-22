"""
CTO caps: Office Order No. 113, s. 2026 (signed; effective Jan 1, 2027). CLAUDE.md §35.

  - Monthly cap (Sec. 5): at most 40 CREDITED hours (after the 1.0 / 1.5
    multiplier) for work rendered in one calendar month, whatever the date
    the claim is filed or approved. Work on or after the effective date only.
  - Balance cap (Sec. 6): a claim credited on or after the effective date is
    credited only up to an unused balance of 120 hours. Someone already above
    120 keeps that credit and earns nothing new until at 120 or below (Sec. 9).
  - Hours above either cap are not credited: no exceptions, not held for a
    later month (Sec. 7). They stay on the claim line with the cap that applied.
  - Unused balance (Sec. 4) = all credited hours not yet used, including credit
    carried over, waiting for a carry-over decision, or not yet usable. Hours
    held for a pending CTO application stay in the balance until it is approved.
  - Warning level (Sec. 8): 80 hours. HR notifies the employee and the
    supervisor; the system flags the balance and records HR's notice.

CTO is kept in days (balances.py), so a line's hours are its own credited
hours; opening lines have days only and use the shift length kept on them.
Numbers and the start date are settings (CTO_MONTHLY_CAP_HOURS and the rest).
The approvers still decide every claim; this file only calculates and flags.
"""

from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db.models import Q, Sum

ZERO = Decimal("0")
CENT = Decimal("0.01")
ORDER = "Office Order No. 113, s. 2026"


def in_force(day):
    return day >= settings.CTO_CAPS_EFFECTIVE_DATE


def hours_text(hours):
    return f"{Decimal(hours).quantize(CENT).normalize():f} h"


# --- Figures ------------------------------------------------------------------

def _unused_hours(line, used_days):
    left = line.credited_days - (used_days or ZERO)
    if left <= 0:
        return ZERO
    if line.credited_hours > 0:
        return line.credited_hours * left / line.credited_days
    return left * line.shift_hours_used  # opening line: days only


def _balances(lines, used_filter):
    """{employee_id: unused hours} for a queryset of credit lines."""
    from .models import CTOClaimLine

    totals = {}
    lines = lines.filter(state__in=[CTOClaimLine.CREDITED, CTOClaimLine.CARRY_PENDING]).select_related("claim")
    for line in lines.annotate(used_days=Sum("allocations__days", filter=used_filter)):
        emp = line.claim.employee_id
        totals[emp] = totals.get(emp, ZERO) + _unused_hours(line, line.used_days)
    return {emp: hours.quantize(CENT, rounding=ROUND_HALF_UP) for emp, hours in totals.items()}


def unused_hours_by_employee(employee_ids=None):
    from .models import CTOClaimLine, CTOUsageApplication

    lines = CTOClaimLine.objects.all()
    if employee_ids is not None:
        lines = lines.filter(claim__employee__in=employee_ids)
    return _balances(lines, Q(allocations__usage_application__status=CTOUsageApplication.APPROVED))


def unused_hours(employee):
    return unused_hours_by_employee([employee.pk]).get(employee.pk, ZERO)


def start_balances(employee_ids=None):
    """Balances on the day the caps took effect (Sec. 9.1): opening lines (2026 credit, entered until the
    lock) and claims approved before that day, less CTO approved before it. Credit forfeited since by the
    year-end decisions is left out."""
    from .models import CTOClaimLine, CTOUsageApplication, CTOUsageApplicationAction

    start = settings.CTO_CAPS_EFFECTIVE_DATE
    lines = CTOClaimLine.objects.filter(Q(claim__is_opening=True) | Q(claim__approved_on__lt=start))
    if employee_ids is not None:
        lines = lines.filter(claim__employee__in=employee_ids)
    # CTO that covers a COSP leave has no log of its own: its approval is the leave's.
    from leave.models import LeaveApplication, LeaveApplicationAction

    approved = CTOUsageApplication.APPROVED
    late = set(CTOUsageApplicationAction.objects.filter(
        resulting_status=approved, acted_at__date__gte=start).values_list("application_id", flat=True))
    late_leaves = LeaveApplicationAction.objects.filter(
        resulting_status=LeaveApplication.APPROVED, acted_at__date__gte=start).values_list("application_id", flat=True)
    late |= set(CTOUsageApplication.objects.filter(cosp_leave__in=list(late_leaves)).values_list("pk", flat=True))
    return _balances(lines, Q(allocations__usage_application__status=approved)
                     & ~Q(allocations__usage_application__in=late))


def month_hours(employee, year, month, exclude_claim=None):
    """Credited hours already given for work in that month (used, forfeited or lapsed since: still counted)."""
    from .models import CTOClaimLine

    qs = CTOClaimLine.objects.filter(
        claim__employee=employee, claim__is_opening=False, work_date__year=year, work_date__month=month,
    ).exclude(state__in=[CTOClaimLine.PENDING, CTOClaimLine.VOIDED])
    if exclude_claim is not None:
        qs = qs.exclude(claim=exclude_claim)
    return qs.aggregate(t=Sum("credited_hours"))["t"] or ZERO


# --- The caps on a claim ------------------------------------------------------

def apply_caps(claim, lines, credit_date):
    """Cut each line's credit to what both caps allow, earliest workday first. The lines must carry their
    full computed credit (claims._preview). Changes the line objects only; the caller saves them."""
    room_month = {}
    room_balance = None
    if in_force(credit_date):
        room_balance = max(ZERO, settings.CTO_BALANCE_CAP_HOURS - unused_hours(claim.employee))
    for line in sorted(lines, key=lambda ln: (ln.work_date, ln.pk or 0)):
        full = allowed = line.credited_hours
        if in_force(line.work_date):
            key = (line.work_date.year, line.work_date.month)
            if key not in room_month:
                room_month[key] = max(ZERO, settings.CTO_MONTHLY_CAP_HOURS
                                      - month_hours(claim.employee, *key, exclude_claim=claim))
            allowed = min(allowed, room_month[key])
        line.over_monthly_hours = full - allowed
        if room_balance is not None and allowed > room_balance:
            line.over_balance_hours = allowed - room_balance
            allowed = room_balance
        else:
            line.over_balance_hours = ZERO
        if allowed != full:
            line.credited_hours = allowed
            line.credited_days = (allowed / Decimal(line.shift_hours_used)).quantize(CENT, rounding=ROUND_HALF_UP)
        if in_force(line.work_date):
            room_month[key] -= allowed
        if room_balance is not None:
            room_balance -= allowed
    return lines


def summary(claim, lines, credit_date):
    """What the claim page and the log say about the caps, or None when neither cap applies to the claim."""
    if not (in_force(credit_date) or any(in_force(ln.work_date) for ln in lines)):
        return None
    over_month = sum((ln.over_monthly_hours for ln in lines), ZERO)
    over_balance = sum((ln.over_balance_hours for ln in lines), ZERO)
    credited = sum((ln.credited_hours for ln in lines), ZERO)
    reasons = []
    if over_month:
        months = sorted({(ln.work_date.year, ln.work_date.month, f"{ln.work_date:%B %Y}")
                         for ln in lines if ln.over_monthly_hours})
        reasons.append(f"{hours_text(over_month)} above the monthly cap of "
                       f"{hours_text(settings.CTO_MONTHLY_CAP_HOURS)} ({', '.join(m[2] for m in months)})")
    if over_balance:
        reasons.append(f"{hours_text(over_balance)} above the balance cap of "
                       f"{hours_text(settings.CTO_BALANCE_CAP_HOURS)}")
    return {"computed": credited + over_month + over_balance, "credited": credited,
            "not_credited": over_month + over_balance, "reasons": reasons}


def summary_text(s):
    if not s["not_credited"]:
        return f"{hours_text(s['credited'])} to credit, within both caps ({ORDER})."
    return (f"{hours_text(s['computed'])} computed, {hours_text(s['credited'])} to credit, "
            f"{hours_text(s['not_credited'])} not credited: {'; '.join(s['reasons'])} ({ORDER}).")


# --- Warning level and notices ------------------------------------------------

def level(hours):
    """'over' above 120, 'full' at 120, 'warning' from 80, '' below."""
    if hours > settings.CTO_BALANCE_CAP_HOURS:
        return "over"
    if hours == settings.CTO_BALANCE_CAP_HOURS:
        return "full"
    return "warning" if hours >= settings.CTO_WARNING_HOURS else ""


def flag_if_reached(employee, before, after, today):
    """Tell HR when a credit brings the balance to the warning level (Sec. 8.1). HR sends the notice itself."""
    from employees.holidays import add_working_days
    from leave.permissions import hr_employees
    from notifications.services import notify

    if not in_force(today) or not (before < settings.CTO_WARNING_HOURS <= after):
        return
    due = add_working_days(today, settings.CTO_NOTICE_WORKING_DAYS)
    notify([e for e in hr_employees() if e.pk != employee.pk],
           f"{employee} now has {hours_text(after)} of unused CTO (warning level "
           f"{hours_text(settings.CTO_WARNING_HOURS)}). Send the notice by {due:%b %d, %Y}.", "/cto/balance-watch/")


def send_notice(actor, employee, today):
    """HR notifies the employee and the next-level supervisor; kept as a record (Sec. 8.1, 9.1)."""
    from employees.holidays import add_working_days
    from leave.permissions import endorsers_for, hr_step_actors
    from notifications.services import notify

    from .models import CTOBalanceNotice

    if actor not in hr_step_actors([employee]):
        raise ValidationError("Only HR sends this notice, and never to themselves. Nothing was sent.")
    if not in_force(today):
        raise ValidationError(f"The caps take effect on {settings.CTO_CAPS_EFFECTIVE_DATE:%B %d, %Y}. "
                              "Notices can be sent from that day.")
    hours = unused_hours(employee)
    if not level(hours):
        raise ValidationError(f"{employee} is below the warning level. Nothing was sent.")
    if CTOBalanceNotice.objects.filter(employee=employee, sent_on=today).exists():
        raise ValidationError(f"A notice to {employee} was already sent today.")
    start = start_balances([employee.pk]).get(employee.pk, ZERO)
    listed = start > settings.CTO_BALANCE_CAP_HOURS
    due = add_working_days(today, settings.CTO_PLAN_WORKING_DAYS)
    notice = CTOBalanceNotice.objects.create(
        employee=employee, kind=CTOBalanceNotice.REDUCTION if listed else CTOBalanceNotice.WARNING,
        balance_hours=hours, sent_by=actor, sent_on=today, plan_due_on=due)
    if listed:
        over = start - settings.CTO_BALANCE_CAP_HOURS
        ask = (f"The balance was {hours_text(start)} on {settings.CTO_CAPS_EFFECTIVE_DATE:%B %d, %Y}, "
               f"{hours_text(over)} above the cap of {hours_text(settings.CTO_BALANCE_CAP_HOURS)}. No new CTO is "
               f"credited while it is above the cap. The employee and the supervisor submit a reduction plan to HR")
    else:
        ask = "The employee and the supervisor submit a written explanation and a CTO use plan to HR"
    text = f"{employee} has {hours_text(hours)} of unused CTO. {ask} by {due:%b %d, %Y} ({ORDER})."
    notify([employee], text, "/cto/mine/")
    supervisors = [e for e in endorsers_for([employee]) if e.pk != employee.pk]
    notify(supervisors, text, "/cto/balance-watch/")
    return notice


# --- CTO Balance Watch page ---------------------------------------------------

def sees_all(actor):
    from leave.permissions import is_administrative_officer, is_chief_of_hospital, is_hr

    return is_hr(actor, True) or is_administrative_officer(actor, True) or is_chief_of_hospital(actor, True)


def can_open_watch(actor):
    from .corrections import review_areas

    return actor is not None and (sees_all(actor) or bool(review_areas(actor)))


def watch_rows(actor):
    """Staff at or above the warning level, and those listed under Sec. 9 until they are below it. HR, the AO
    and the COH see everyone; a Supervisor sees their own staff."""
    from employees.models import Employee
    from leave.permissions import hr_step_actors

    from .corrections import area_staff, review_areas
    from .models import CTOBalanceNotice

    ids = None
    if not sees_all(actor):
        ids = {e.pk for section, unit in review_areas(actor) for e in area_staff(section, unit)}
    now, start = unused_hours_by_employee(ids), start_balances(ids)
    shown = [pk for pk, hours in now.items() if level(hours)]
    last = {}
    for n in CTOBalanceNotice.objects.filter(employee__in=shown).select_related("sent_by").order_by("sent_on", "pk"):
        last[n.employee_id] = n
    rows = []
    for e in Employee.objects.filter(pk__in=shown, is_active=True).prefetch_related("sections", "units"):
        rows.append({"employee": e, "hours": now[e.pk], "level": level(now[e.pk]),
                     "area": ", ".join(str(a) for a in (list(e.units.all()) or list(e.sections.all()))),
                     "start": start.get(e.pk, ZERO), "notice": last.get(e.pk),
                     "listed": start.get(e.pk, ZERO) > settings.CTO_BALANCE_CAP_HOURS,
                     "can_notify": actor in hr_step_actors([e])})
    return sorted(rows, key=lambda r: (-r["hours"], r["employee"].surname, r["employee"].first_name))
