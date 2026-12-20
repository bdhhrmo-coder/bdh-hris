"""Per Diem and Liquidation rules (plan F1-F6, 2026-11-29; CLAUDE.md §27).

The system records, reminds and lists; HR releases and checks the
liquidation, and liquidation is due 5 working days after the trip."""

from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db.models import Q

from accounts.models import RoleAssignment as R
from official_requests.models import OfficialRequest as OR

from .models import PerDiemRecord

TRIP_STATUSES = (OR.FORWARDED_TO_CAPITOL, OR.APPROVED, OR.RECORDED)

NOT_RELEASED = "Not yet released"
RELEASED = "Released"
DUE_SOON = "Due soon"
OVERDUE = "Overdue"
LIQUIDATED = "Liquidated"
STATUSES = (NOT_RELEASED, RELEASED, DUE_SOON, OVERDUE, LIQUIDATED)


def days_before():
    return settings.PER_DIEM_RULES["REMINDER_DAYS_BEFORE"]


def is_hr(actor):
    return actor is not None and (actor.has_role(R.HR_PROCESSOR) or actor.has_role(R.HR_ADMINISTRATOR))


def sees_tracker(actor):
    """F3 / amounts: HR, the AO and the COH (view-only OIC reach included)."""
    return actor is not None and (
        is_hr(actor) or actor.has_role(R.ADMINISTRATIVE_OFFICER, viewing=True)
        or actor.has_role(R.CHIEF_OF_HOSPITAL, viewing=True))


def per_diem_trips():
    """Travel Order lines with Per Diem that reached the COH's recommendation (Forwarded, approved, recorded)."""
    return (OR.objects.filter(request_type=OR.OFFICIAL_BUSINESS, status__in=TRIP_STATUSES)
            .filter(Q(expenses_authorized=OR.PER_DIEM) | Q(batch__expenses_authorized=OR.PER_DIEM))
            .select_related("employee", "batch"))


def is_per_diem_trip(trip):
    return per_diem_trips().filter(pk=trip.pk).exists()


def assigned_vehicle_for(actor, trip):
    """F1: True if this person assigned (or changed) the vehicle of a trip linked to this Travel Order."""
    from vehicles.models import VehicleRequestAction

    return VehicleRequestAction.objects.filter(
        Q(request__official_request=trip) | (Q(request__official_batch_id=trip.batch_id) if trip.batch_id else Q(pk=None)),
        action__in=("assign", "reassign"), acted_by=actor.user,
    ).exists()


def entry_error(actor, trip):
    if not is_hr(actor):
        return "Only HR Processors and HR Administrators record per diem."
    if trip.employee_id == actor.pk:
        return "You cannot record your own per diem; another HR person does it."
    if assigned_vehicle_for(actor, trip):
        return "You assigned the vehicle for this trip, so another HR person records its money."
    return None


def status(rec, today):
    if rec is None:
        return NOT_RELEASED
    if rec.liquidated_on:
        return LIQUIDATED
    if today > rec.due_on:
        return OVERDUE
    if today >= rec.due_on - timedelta(days=days_before()):
        return DUE_SOON
    return RELEASED


def _amount(value):
    try:
        amount = Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        raise ValidationError("Enter the amount as a number, e.g. 1500 or 1500.50.")
    if amount <= 0:
        raise ValidationError("The amount must be more than zero.")
    return amount


def due_date(trip):
    """Owner rule (2026-12-13): liquidation is due five (5) working days after the activity (the trip's last day).
    Working days = Monday to Friday minus the Holidays list."""
    from employees.holidays import add_working_days

    return add_working_days(trip.end_date, settings.PER_DIEM_RULES["LIQUIDATE_WITHIN_WORKING_DAYS"])


def record_release(actor, trip, amount, released_on, release_ref, description, user):
    err = entry_error(actor, trip)
    if err:
        raise ValidationError(err)
    if not is_per_diem_trip(trip):
        raise ValidationError("This trip is not a Travel Order with Per Diem forwarded to or approved by the Capitol.")
    if hasattr(trip, "per_diem"):
        raise ValidationError("The release of this trip is already recorded. A refund or an additional "
                              "release is a remark with its reference.")
    if not (release_ref or "").strip():
        raise ValidationError("The release reference no. is required.")
    if released_on is None:
        raise ValidationError("The release date is required.")
    due_on = due_date(trip)
    rec = PerDiemRecord.objects.create(trip=trip, amount=_amount(amount), released_on=released_on,
                                       release_ref=release_ref.strip(), due_on=due_on,
                                       description=(description or "").strip(), entered_by=user)
    rec.actions.create(action="release", acted_by=user,
                       notes=f"Released {released_on:%b %d, %Y}, ref. {rec.release_ref}; due {due_on:%b %d, %Y}")
    return rec


def record_liquidation(actor, rec, liquidated_on, liquidation_ref, user):
    err = entry_error(actor, rec.trip)
    if err:
        raise ValidationError(err)
    if rec.liquidated_on:
        raise ValidationError("The liquidation is already recorded. Add a remark for anything after it.")
    if not (liquidation_ref or "").strip():
        raise ValidationError("The liquidation reference no. is required.")
    if liquidated_on is None or liquidated_on < rec.released_on:
        raise ValidationError("Enter the liquidation date (not before the release date).")
    rec.liquidated_on = liquidated_on
    rec.liquidation_ref = liquidation_ref.strip()
    rec.save(update_fields=["liquidated_on", "liquidation_ref"])
    rec.actions.create(action="liquidate", acted_by=user,
                       notes=f"Liquidated {liquidated_on:%b %d, %Y}, ref. {rec.liquidation_ref}")


def add_remark(actor, rec, text, user):
    """F6: a refund or an additional release is a remark with its reference no.; no balance is kept."""
    err = entry_error(actor, rec.trip)
    if err:
        raise ValidationError(err)
    if not (text or "").strip():
        raise ValidationError("Type the remark (with its reference no.).")
    rec.actions.create(action="remark", acted_by=user, notes=text.strip())
