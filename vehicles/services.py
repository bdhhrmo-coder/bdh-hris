"""Vehicle request steps (plan of Dec 12, 2026). Every step is logged (VehicleRequestAction -> history, Audit Log)
and told in-app to the next person (no email). The system numbers, checks and tells; people note, approve,
assign, drive and record."""

from datetime import datetime, time, timedelta

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from accounts.one_at_a_time import lock_numbering
from leave.permissions import hr_employees
from notifications.services import notify
from official_requests.models import OfficialRequest as OR, OfficialRequestBatch as OB

from . import access
from .models import Vehicle, VehicleRequest as V, VehicleRequestAction

NEEDS_REMARK = "Please type a remark explaining why. Nothing was changed."

# When an errand / Travel Order is far enough along for its vehicle to be dispatched (decision 1; D4: a Travel
# Order's vehicle may leave on the AO's recommendation, before the Governor approves).
READY_STATUSES = {
    OR.TRAVEL: (OR.APPROVED, OR.RECORDED),
    OR.OFFICIAL_BUSINESS: (OR.RECOMMENDED_BY_AO, OR.FORWARDED_TO_CAPITOL, OR.APPROVED, OR.RECORDED),
}
DEAD_STATUSES = (OR.REJECTED, OR.CANCELLED, OR.RETURNED)


def _url(vr):
    return reverse("vehicles:detail", args=[vr.pk])


def _log(vr, action, user, notes=""):
    VehicleRequestAction.objects.create(request=vr, action=action, resulting_status=vr.status,
                                        notes=(notes or "")[:500], acted_by=user)


def _remark(notes):
    notes = (notes or "").strip()
    if not notes:
        raise ValidationError(NEEDS_REMARK)
    return notes


def next_reference(year):
    """VR-YYYY-NNNN, reset each January (Nov 29: JO, TR, VR kept)."""
    lock_numbering("VR")
    prefix = f"VR-{year}-"
    last = V.objects.filter(reference__startswith=prefix).order_by("-reference").values_list("reference", flat=True)
    n = int(last[0].rsplit("-", 1)[1]) + 1 if last else 1
    return f"{prefix}{n:04d}"


def label(vr):
    if vr.is_ambulance:
        return ambulance_label(vr)
    return f"Vehicle request {vr.reference} ({vr.destination}, {timezone.localtime(vr.depart_at):%b %d, %I:%M %p})"


def local_dt(d, t):
    return timezone.make_aware(datetime.combine(d, t), timezone.get_current_timezone())


# -- the errand / Travel Order a trip belongs to (decision 1) --------------------------------------------------

def _ready(request_type, status):
    return status in READY_STATUSES.get(request_type, ())


def linkable_parents(acting, today=None):
    """Errands and Travel Orders of this person, ready for a vehicle and not yet over: their own single
    requests, and group requests they filed or are on. [(key, object, label)]"""
    today = today or timezone.localdate()
    out = []
    types = list(READY_STATUSES)
    for r in OR.objects.filter(employee=acting, batch__isnull=True, request_type__in=types,
                               end_date__gte=today).order_by("start_date"):
        if _ready(r.request_type, r.status):
            out.append((f"r{r.pk}", r, parent_label(r)))
    batches = (OB.objects.filter(request_type__in=types)
               .filter(Q(filed_by=acting.user) | Q(lines__employee=acting)).distinct().order_by("-filed_at"))
    for b in batches:
        if _ready(b.request_type, b.status) and b.active_lines().filter(end_date__gte=today).exists():
            out.append((f"b{b.pk}", b, parent_label(b)))
    return out


def parent_label(p):
    if isinstance(p, OB):
        lines = list(p.active_lines())
        first = min(ln.start_date for ln in lines) if lines else None
        last = max(ln.end_date for ln in lines) if lines else None
        span = _span(first, last)
        return f"{p.get_request_type_display()} (group of {len({ln.employee_id for ln in lines})}): " \
               f"{p.destination}, {span}"
    return f"{p.get_request_type_display()}: {p.destination}, {_span(p.start_date, p.end_date)}"


def _span(first, last):
    if first is None:
        return ""
    if last is None or last == first:
        return f"{first:%b %d, %Y}"
    return f"{first:%b %d} to {last:%b %d, %Y}"


def parent_from_key(acting, key):
    for k, obj, _ in linkable_parents(acting):
        if k == key:
            return obj
    raise ValidationError("Choose one of your approved errands or Travel Orders.")


def parent_people_and_days(parent, depart_day):
    """The travellers on the errand / Travel Order for the day the vehicle leaves, and its first and last day."""
    if isinstance(parent, OB):
        lines = list(parent.active_lines())
        people = {ln.employee for ln in lines if ln.start_date <= depart_day <= ln.end_date}
        first = min((ln.start_date for ln in lines), default=None)
        last = max((ln.end_date for ln in lines), default=None)
        return sorted(people, key=lambda e: (e.surname, e.first_name)), first, last
    return [parent.employee], parent.start_date, parent.end_date


def parent_status(parent):
    """'ready', 'dead' (rejected, cancelled or returned) or 'waiting'."""
    if parent.status in DEAD_STATUSES:
        return "dead"
    return "ready" if _ready(parent.request_type, parent.status) else "waiting"


def before_governor(vr):
    """D4: a Travel Order's vehicle left before the Governor approved; shown until HR records the decision."""
    p = vr.parent
    return (p is not None and p.request_type == OR.OFFICIAL_BUSINESS and p.status != OR.APPROVED
            and vr.actual_out is not None)


@transaction.atomic
def sync_with_parents():
    """A trip whose errand / Travel Order was later rejected, cancelled or returned is cancelled too, unless the
    vehicle has already left. Run when the lists open (no daily job needed)."""
    qs = V.objects.filter(status__in=(V.APPROVED, V.ASSIGNED)).filter(
        Q(official_request__status__in=DEAD_STATUSES) | Q(official_batch__status__in=DEAD_STATUSES))
    for vr in qs.select_related("official_request", "official_batch", "driver", "employee"):
        vr.status = V.CANCELLED
        vr.save(update_fields=["status"])
        _log(vr, "parent_cancelled", None, f"Its {vr.parent.get_request_type_display()} was "
                                           f"{vr.parent.get_status_display().lower()}.")
        notify([vr.employee, vr.driver] + access.dispatchers(), f"{label(vr)} was cancelled because its "
               f"{vr.parent.get_request_type_display()} is no longer approved.", _url(vr))


# -- filing ---------------------------------------------------------------------------------------------------

def _route_after_filing(vr, user, action):
    now = timezone.now()
    if not vr.is_standalone:
        # Decision 1: the errand / Travel Order is the approval. Straight to the Dispatcher.
        vr.status, vr.approved_at = V.APPROVED, now
        vr.save()
        _log(vr, action, user, f"For {parent_label(vr.parent)}; goes straight to the Dispatcher.")
        notify(access.dispatchers(), f"{label(vr)} is waiting for a vehicle and a driver.", _url(vr))
        return
    if access.office_heads(vr.employee):
        vr.status = V.FILED
        vr.save()
        _log(vr, action, user)
        notify(access.office_heads(vr.employee), f"{label(vr)} is waiting for you to note it.", _url(vr))
        return
    vr.status, vr.noted_at = V.NOTED, None
    vr.save()
    _log(vr, action, user, "No office head step: goes to the AO.")
    notify(list(access.approvers(vr)), f"{label(vr)} is waiting for your approval.", _url(vr))


def _apply(vr, cleaned):
    parent = cleaned.pop("parent", None)
    for k, v in cleaned.items():
        setattr(vr, k, v)
    vr.official_request = parent if isinstance(parent, OR) else None
    vr.official_batch = parent if isinstance(parent, OB) else None
    if parent is not None:
        vr.destination = vr.destination or parent.destination
        vr.purpose = vr.purpose or parent.purpose
    return parent


def _set_passengers(vr, parent):
    if parent is None:
        vr.passengers.clear()
        return
    people, _, _ = parent_people_and_days(parent, timezone.localtime(vr.depart_at).date())
    vr.passengers.set(people)


@transaction.atomic
def file_request(employee, user, cleaned):
    vr = V(employee=employee, filed_by=user)
    parent = _apply(vr, dict(cleaned))
    vr.reference = next_reference(timezone.localdate().year)
    vr.save()
    _set_passengers(vr, parent)
    _route_after_filing(vr, user, "file")
    return vr


@transaction.atomic
def resubmit(vr, employee, user, cleaned):
    if vr.status != V.RETURNED or vr.employee_id != employee.pk:
        raise PermissionDenied
    parent = _apply(vr, dict(cleaned))
    vr.noted_at = vr.approved_at = vr.assigned_at = None
    vr.vehicle = vr.driver = None
    vr.override_reason = ""
    vr.save()
    _set_passengers(vr, parent)
    _route_after_filing(vr, user, "resubmit")
    return vr


# -- approval of a standalone request ---------------------------------------------------------------------------

@transaction.atomic
def endorse(vr, acting, user, notes=""):
    if not access.may_endorse(acting, vr):
        raise PermissionDenied
    vr.status, vr.noted_at = V.NOTED, timezone.now()
    vr.save()
    _log(vr, "endorse", user, notes)
    notify(list(access.approvers(vr)), f"{label(vr)} was noted by the office head and is waiting for your "
                                       "approval.", _url(vr))


@transaction.atomic
def approve(vr, acting, user, notes=""):
    if not access.may_approve(acting, vr):
        raise PermissionDenied
    vr.status, vr.approved_at = V.APPROVED, timezone.now()
    vr.save()
    _log(vr, "approve", user, notes)
    notify(access.dispatchers(), f"{label(vr)} was approved and is waiting for a vehicle and a driver.", _url(vr))
    notify(vr.employee, f"{label(vr)} was approved and sent to the Dispatcher.", _url(vr))


def may_return(acting, vr):
    return access.may_endorse(acting, vr) or access.may_approve(acting, vr)


@transaction.atomic
def return_request(vr, acting, user, notes):
    if not may_return(acting, vr):
        raise PermissionDenied
    notes = _remark(notes)
    vr.status = V.RETURNED
    vr.save()
    _log(vr, "return", user, notes)
    notify(vr.employee, f"{label(vr)} was returned to you: {notes}", _url(vr))


@transaction.atomic
def reject(vr, acting, user, notes):
    if not may_return(acting, vr):
        raise PermissionDenied
    notes = _remark(notes)
    vr.status = V.REJECTED
    vr.save()
    _log(vr, "reject", user, notes)
    notify(vr.employee, f"{label(vr)} was disapproved: {notes}", _url(vr))


def may_cancel(acting, vr):
    """D7: the requester may cancel until the vehicle leaves."""
    return acting is not None and vr.employee_id == acting.pk and vr.status in (
        V.FILED, V.NOTED, V.APPROVED, V.ASSIGNED, V.RETURNED)


@transaction.atomic
def cancel(vr, acting, user, notes=""):
    if not may_cancel(acting, vr):
        raise PermissionDenied
    was_booked = vr.status == V.ASSIGNED
    vr.status = V.CANCELLED
    vr.save()
    _log(vr, "cancel", user, notes)
    if was_booked:
        notify([vr.driver] + access.dispatchers(), f"{label(vr)} was cancelled by the requester.", _url(vr))


# -- dispatch -------------------------------------------------------------------------------------------------

def _days(vr):
    first = timezone.localtime(vr.depart_at).date()
    last = timezone.localtime(vr.return_by).date()
    return first, max(first, last)


def downtime_for(vehicle, vr):
    first, last = _days(vr)
    for d in vehicle.downtimes.all():
        if d.covers(first, last):
            return d
    return None


def double_bookings(vr, vehicle, driver):
    """Other trips holding the same vehicle or driver at an overlapping time."""
    qs = (V.objects.filter(status__in=V.BOOKED_STATUSES, depart_at__lt=vr.return_by, return_by__gt=vr.depart_at)
          .filter(Q(vehicle=vehicle) | Q(driver=driver)).exclude(pk=vr.pk).select_related("vehicle", "driver"))
    out = []
    for o in qs:
        what = []
        if o.vehicle_id == vehicle.pk:
            what.append(f"{vehicle.name} is already booked")
        if o.driver_id == driver.pk:
            what.append(f"{driver.full_name} already drives")
        out.append(f"{', '.join(what)} for {o.reference} ({timezone.localtime(o.depart_at):%b %d, %I:%M %p} to "
                   f"{timezone.localtime(o.return_by):%I:%M %p})")
    return out


def driver_schedule_warning(driver, vr):
    """Decision 2: a warning only. '' when the schedule shows the driver on duty for the whole trip."""
    from outonpass.rules import has_approved_schedule, scheduled_shifts

    day = timezone.localtime(vr.depart_at).date()
    if not has_approved_schedule(driver, day):
        return f"{driver.full_name} has no approved duty schedule for {day:%B %Y}; check that they are on duty."
    shifts = scheduled_shifts(driver, day)
    if any(start <= vr.depart_at and vr.return_by <= end for start, end in shifts):
        return ""
    if not shifts:
        return f"The duty schedule shows {driver.full_name} off duty on {day:%b %d}."
    return f"The trip runs outside {driver.full_name}'s scheduled shift on {day:%b %d}."


def assignment_options(vr):
    """Display only (UI refresh 2026-12-12): each vehicle and driver with what the Dispatcher should know before
    choosing (out of service, booked at the same time, off duty per schedule). The checks that decide are still
    check_assignment and assign."""
    others = list(V.objects.filter(status__in=V.BOOKED_STATUSES, depart_at__lt=vr.return_by,
                                   return_by__gt=vr.depart_at).exclude(pk=vr.pk).only(
        "reference", "vehicle_id", "driver_id", "depart_at", "return_by"))

    def booked(attr, pk):
        hits = [o for o in others if getattr(o, attr) == pk]
        return "; ".join(f"booked {timezone.localtime(o.depart_at):%I:%M %p}-{timezone.localtime(o.return_by):%I:%M %p}"
                         f" ({o.reference})" for o in hits)

    vehicles = []
    for v in Vehicle.objects.filter(active=True).prefetch_related("downtimes"):
        down = downtime_for(v, vr)
        vehicles.append({"obj": v, "down": down, "clash": "" if down else booked("vehicle_id", v.pk)})
    drivers = []
    passengers = set(vr.passengers.values_list("pk", flat=True)) if vr.pk else set()
    for d in access.drivers():
        warn = driver_schedule_warning(d, vr)
        short = ""
        if warn:
            short = ("no approved schedule" if "no approved duty schedule" in warn else
                     "off duty per schedule" if "off duty" in warn else "outside scheduled shift")
        drivers.append({"obj": d, "clash": booked("driver_id", d.pk), "schedule": short,
                        "passenger": d.pk in passengers})
    return vehicles, drivers


def check_assignment(vr, vehicle, driver):
    """(blocking error or '', double bookings, schedule warning)."""
    if not vehicle.active:
        return f"{vehicle} is switched off.", [], ""
    down = downtime_for(vehicle, vr)
    if down is not None:
        return f"{vehicle.name} is out of service ({down}: {down.reason}). Choose another vehicle.", [], ""
    if driver.pk not in {d.pk for d in access.drivers()}:
        return "Choose a driver from the Driver list.", [], ""
    if vr.passengers.filter(pk=driver.pk).exists():
        return f"{driver.full_name} is a passenger on this trip.", [], ""
    return "", double_bookings(vr, vehicle, driver), driver_schedule_warning(driver, vr)


@transaction.atomic
def assign(vr, acting, user, vehicle, driver, override_reason="", change_reason=""):
    """Assign (or, before departure, change) the vehicle and driver. A double booking needs an override reason
    (Dispatcher or AO). Returns the schedule warning ('' if none)."""
    if not access.may_dispatch(acting, vr) or vr.status not in (V.APPROVED, V.ASSIGNED):
        raise PermissionDenied
    error, clashes, warning = check_assignment(vr, vehicle, driver)
    if error:
        raise ValidationError(error)
    override_reason = (override_reason or "").strip()
    if clashes and not override_reason:
        raise ValidationError("Double booking: " + "; ".join(clashes) + ". Type an override reason to go ahead, "
                              "or choose another vehicle or driver.")
    changing = vr.status == V.ASSIGNED
    if changing:
        change_reason = _remark(change_reason)
    old_driver = vr.driver
    vr.vehicle, vr.driver = vehicle, driver
    vr.override_reason = override_reason if clashes else ""
    vr.status, vr.assigned_at = V.ASSIGNED, timezone.now()
    vr.save()
    notes = [f"{vehicle}, driver {driver.full_name}"]
    if changing:
        notes.append(f"reason: {change_reason}")
    if clashes:
        notes.append(f"double booking overridden: {override_reason}")
    if warning:
        notes.append(f"warning: {warning}")
    _log(vr, "reassign" if changing else "assign", user, "; ".join(notes))
    when = f"{timezone.localtime(vr.depart_at):%b %d, %I:%M %p}"
    if changing:
        notify([vr.employee, driver, old_driver], f"{label(vr)}: vehicle or driver changed to {vehicle.name}, "
                                                  f"driver {driver.full_name}. Reason: {change_reason}", _url(vr))
    else:
        notify(vr.employee, f"{label(vr)}: {vehicle.name} with driver {driver.full_name}, leaving {when}.", _url(vr))
        notify(driver, f"You drive {vehicle.name} for {label(vr)}.", _url(vr))
    return warning


@transaction.atomic
def not_served(vr, acting, user, notes):
    """No vehicle or driver can be given (the Dispatcher or AO, with a reason)."""
    if not access.may_dispatch(acting, vr) or vr.status not in (V.APPROVED, V.ASSIGNED):
        raise PermissionDenied
    notes = _remark(notes)
    driver = vr.driver
    vr.status = V.NOT_SERVED
    vr.save()
    _log(vr, "not_served", user, notes)
    notify([vr.employee, driver], f"{label(vr)} cannot be served: {notes}", _url(vr))


@transaction.atomic
def depart(vr, acting, user, when, odometer_out):
    if not access.may_record_trip(acting, vr) or vr.status != V.ASSIGNED:
        raise PermissionDenied
    if when is None or odometer_out is None:
        raise ValidationError("Enter the time out and the odometer reading.")
    if when > timezone.now() + timedelta(minutes=5):
        raise ValidationError("The time out cannot be in the future.")
    vr.actual_out, vr.odometer_out, vr.status = when, odometer_out, V.OUT
    vr.save()
    _log(vr, "depart", user, f"Odometer {odometer_out}")


@transaction.atomic
def complete(vr, acting, user, data):
    """The return (D5): time back, odometer in, fuel, incident. Works out the "After hours" label (decision 3)."""
    if not access.may_record_trip(acting, vr) or vr.status != V.OUT:
        raise PermissionDenied
    back, odo_in = data.get("actual_back"), data.get("odometer_in")
    if back is None or odo_in is None:
        raise ValidationError("Enter the time back and the odometer reading.")
    if back <= vr.actual_out:
        raise ValidationError("The time back must be after the time out.")
    if back > timezone.now() + timedelta(minutes=5):
        raise ValidationError("The time back cannot be in the future.")
    if odo_in < vr.odometer_out:
        raise ValidationError(f"The odometer in cannot be lower than the odometer out ({vr.odometer_out}).")
    incident = data.get("incident") or V.NONE
    if incident != V.NONE and not (data.get("incident_text") or "").strip():
        raise ValidationError("Say what happened.")
    vr.actual_back, vr.odometer_in = back, odo_in
    vr.fuel_litres, vr.fuel_ref = data.get("fuel_litres"), (data.get("fuel_ref") or "").strip()
    vr.incident = incident
    vr.incident_text = (data.get("incident_text") or "").strip() if incident != V.NONE else ""
    vr.incident_ref = (data.get("incident_ref") or "").strip() if incident != V.NONE else ""
    vr.after_hours_note = after_hours_reason(vr)
    vr.after_hours = bool(vr.after_hours_note)
    vr.status = V.COMPLETED
    vr.save()
    _log(vr, "complete", user, f"{vr.km} km" + (f"; incident: {vr.get_incident_display()}" if incident != V.NONE
                                                 else "") + (f"; After hours: {vr.after_hours_note}"
                                                            if vr.after_hours else ""))
    if incident != V.NONE:  # D10d: the AO and the GSU head are told at once
        notify(list(access.approvers(vr)) + access.gsu_heads(),
               f"Incident on {label(vr)}: {vr.get_incident_display()}. Please open the trip.", _url(vr))
    if vr.after_hours:  # decision 3: for HR's review and consideration for OT/CTO (no OT/CTO is created)
        notify(list(hr_employees()), f"{label(vr)} ended after hours ({vr.after_hours_note}). For your review "
                                     "if an OT or CTO request is filed.", _url(vr))


def after_hours_reason(vr):
    """Decision 3 (D8): '' or why the trip is marked "After hours". Information only."""
    from outonpass.rules import has_approved_schedule, scheduled_shifts

    out_l, back_l = timezone.localtime(vr.actual_out), timezone.localtime(vr.actual_back)
    if back_l.date() > out_l.date():
        return "overnight trip"
    day = out_l.date()
    end_hour = settings.VEHICLE_RULES["OFFICE_HOURS_END"]
    if vr.driver_id and has_approved_schedule(vr.driver, day):
        shifts = [s for s in scheduled_shifts(vr.driver, day) if s[0] <= vr.actual_out < s[1]]
        if not shifts:
            return "no duty shift on the driver's schedule at the time out"
        end = max(e for _, e in shifts)
        if vr.actual_back > end:
            return f"back after the driver's shift ended ({timezone.localtime(end):%I:%M %p})".replace("(0", "(")
        return ""
    if back_l.time() > time(end_hour, 0):
        return f"back after {end_hour - 12 if end_hour > 12 else end_hour}:00 PM (no duty schedule)"
    return ""


# -- ambulance trip log (step veh-2; Nov 29 D1a-D1d) --------------------------------------------------------------

def ambulance_label(vr):
    when = timezone.localtime(vr.received_at or vr.depart_at)
    return f"Ambulance trip {vr.reference} ({vr.unit or vr.section}, {when:%b %d, %I:%M %p})"


@transaction.atomic
def record_ambulance(acting, user, data):
    """Phone first, record right after (D1a). No approval: the trip is a record; the AO notes it afterwards.
    data: unit, received_at, available (bool), destination, medical_purpose, purpose (note), and either
    vehicle, driver, actual_out, odometer_out (+ optional return fields) or unavailable_handling.
    Returns (vr, [warnings])."""
    if not access.may_record_ambulance(acting):
        raise PermissionDenied
    unit = data["unit"]
    if not access.ambulance_units(acting).filter(pk=unit.pk).exists():
        raise PermissionDenied
    now = timezone.now()
    received = data["received_at"]
    if received > now + timedelta(minutes=5):
        raise ValidationError("The time the request was received cannot be in the future.")
    purpose = data["medical_purpose"]
    note = (data.get("purpose") or "").strip()
    if purpose == V.OTHER_MEDICAL and not note:
        raise ValidationError("Other medical transport: add a short note (no patient name or details).")
    vr = V(kind=Vehicle.AMBULANCE, employee=acting, filed_by=user, section=unit.section,
           unit=unit, received_at=received, medical_purpose=purpose, purpose=note,
           destination=data["destination"].strip())
    warnings = []
    if not data["available"]:
        handling = data.get("unavailable_handling") or ""
        if not handling:
            raise ValidationError("Say how the request was handled when the ambulance was not available.")
        if handling == V.OTHER_HANDLING and not note:
            raise ValidationError("Handled another way: say how in the note.")
        vr.unavailable_handling = handling
        vr.depart_at = vr.return_by = received
        vr.status = V.NOT_SERVED
        vr.reference = next_reference(timezone.localdate().year)
        vr.save()
        _log(vr, "record_unavailable", user, vr.get_unavailable_handling_display())
        return vr, warnings
    vehicle, driver = data.get("vehicle"), data.get("driver")
    out, odo_out = data.get("actual_out"), data.get("odometer_out")
    if vehicle is None or driver is None or out is None or odo_out is None:
        raise ValidationError("Enter the ambulance, the driver, the time out and the odometer out.")
    if vehicle.kind != Vehicle.AMBULANCE:
        raise ValidationError(f"{vehicle} is not an ambulance.")
    if driver.pk not in {d.pk for d in access.drivers()}:
        raise ValidationError("Choose a driver from the Driver list.")
    if out < received:
        raise ValidationError("The time out cannot be before the request was received.")
    if out > now + timedelta(minutes=5):
        raise ValidationError("The time out cannot be in the future.")
    vr.vehicle, vr.driver = vehicle, driver
    vr.depart_at = vr.return_by = out
    vr.actual_out, vr.odometer_out = out, odo_out
    vr.status = V.OUT
    vr.reference = next_reference(timezone.localdate().year)
    down = downtime_for(vehicle, vr)
    if down is not None:  # a record of what happened: told, not refused
        warnings.append(f"{vehicle.name} is marked out of service ({down.reason}). Check the out-of-service dates.")
    if not vehicle.active:
        warnings.append(f"{vehicle.name} is switched off on Vehicles and Drivers.")
    vr.save()
    _log(vr, "record_ambulance", user, f"{vehicle}, driver {driver.full_name}; odometer {odo_out}")
    if data.get("actual_back") is not None:
        complete(vr, acting, user, data)
    return vr, warnings


def ambulance_to_note(acting):
    if not access.may_note_ambulance(acting):
        return []
    qs = (V.objects.filter(kind=Vehicle.AMBULANCE, status__in=(V.COMPLETED, V.NOT_SERVED), ao_noted_at__isnull=True)
          .select_related("employee", "section", "unit", "vehicle", "driver").order_by("received_at", "pk"))
    return [vr for vr in qs if access.may_note_ambulance(acting, vr)]


@transaction.atomic
def note_ambulance(vrs, acting, user, notes=""):
    """The AO notes ambulance trips (one, or "Note all shown"). Returns how many were noted."""
    n = 0
    now = timezone.now()
    for vr in vrs:
        if not access.may_note_ambulance(acting, vr):
            continue
        vr.ao_noted_at, vr.ao_noted_by = now, user
        vr.save(update_fields=["ao_noted_at", "ao_noted_by"])
        _log(vr, "ao_note", user, notes)
        n += 1
    return n
