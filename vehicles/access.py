"""Who does what on a vehicle request (plan of Dec 12, 2026; Nov 29 section 7). Built on the shared lookups in
leave/permissions.py, so the OIC and next-level-up rules apply as everywhere else. Nobody acts on a request they
filed, at any step."""

from accounts.models import RoleAssignment as R
from leave.permissions import (_section_level_endorsers, _unit_level_endorsers, ao_step_actors,
                               employees_with_role, is_supervisor_of)

from .models import Driver, VehicleRequest as V


def _ids(people):
    return {p.pk for p in people}


# -- approval of a standalone request (decision 1) ------------------------------------------------------------

def office_heads(filer):
    """One level up from the filer (unit head, else section head). Empty when the next level up is the AO
    (a section head's own request) or for the COH's own request (the AO approves it)."""
    if filer is None or filer.has_role(R.CHIEF_OF_HOSPITAL):
        return []
    return _unit_level_endorsers([filer]) or _section_level_endorsers([filer])


def approvers(vr):
    """The AO; the COH for the AO's own request (ao_step_actors). Never the filer."""
    return ao_step_actors([vr.employee])


def may_endorse(acting, vr):
    return (acting is not None and vr.status == V.FILED and vr.employee_id != acting.pk
            and acting.pk in _ids(office_heads(vr.employee)))


def may_approve(acting, vr):
    return (acting is not None and vr.status == V.NOTED and vr.employee_id != acting.pk
            and acting.pk in _ids(approvers(vr)))


# -- dispatch ---------------------------------------------------------------------------------------------------

def dispatchers():
    return list(employees_with_role(R.DISPATCHER))


def is_dispatcher(acting, viewing=False):
    return acting is not None and acting.has_role(R.DISPATCHER, viewing=viewing)


def is_ao_or_coh(acting, viewing=True):
    return acting is not None and (acting.has_role(R.ADMINISTRATIVE_OFFICER, viewing=viewing)
                                   or acting.has_role(R.CHIEF_OF_HOSPITAL, viewing=viewing))


def is_ao(acting):
    return acting is not None and acting.has_role(R.ADMINISTRATIVE_OFFICER)


def may_dispatch(acting, vr=None):
    """Assign, change, mark "not served": the Dispatcher, or the AO (who may also override a double booking,
    Nov 29 table). Never on one's own request."""
    if acting is None or not (is_dispatcher(acting) or is_ao(acting)):
        return False
    return vr is None or vr.employee_id != acting.pk


def may_record_trip(acting, vr):
    """Time out and the return (D5): the Dispatcher (or the AO) or the assigned driver."""
    if acting is None:
        return False
    if vr.is_ambulance and acting.pk == vr.employee_id:  # the person who recorded the ambulance trip (veh-2)
        return True
    return acting.pk == vr.driver_id or may_dispatch(acting, vr)


def drivers():
    return [d.employee for d in Driver.objects.filter(active=True, employee__is_active=True)
            .select_related("employee")]


def gsu_heads():
    from joborders.access import gsu_heads as jo_gsu_heads
    return jo_gsu_heads()


def is_hr(acting, viewing=True):
    return acting is not None and (acting.has_role(R.HR_PROCESSOR, viewing=viewing)
                                   or acting.has_role(R.HR_ADMINISTRATOR, viewing=viewing))


def may_keep_vehicles(acting):
    """"Vehicles and Drivers": the HR Administrator and the Dispatcher (D1, Nov 29 section 10)."""
    return acting is not None and (acting.has_role(R.HR_ADMINISTRATOR) or is_dispatcher(acting))


def may_see_trip_list(acting):
    """All trips: AO and COH, Dispatcher, GSU head, and HR (to review "After hours" trips, decision 3)."""
    return acting is not None and (is_ao_or_coh(acting) or is_dispatcher(acting, viewing=True) or is_hr(acting)
                                   or acting.pk in _ids(gsu_heads()))


def can_view(acting, vr):
    """Requester, passengers, the requester's supervisors, the driver, and everyone on the trip list."""
    if acting is None:
        return False
    if acting.pk in (vr.employee_id, vr.driver_id) or may_see_trip_list(acting):
        return True
    if vr.is_ambulance and vr.unit_id and ambulance_units(acting).filter(pk=vr.unit_id).exists():
        return True  # staff of the requesting unit see its ambulance log
    if vr.passengers.filter(pk=acting.pk).exists():
        return True
    return is_supervisor_of(acting, vr.employee, viewing=True)


# -- ambulance trip log (step veh-2; Nov 29 D1a) ----------------------------------------------------------------

def is_driver(acting):
    return acting is not None and Driver.objects.filter(employee=acting, active=True).exists()


def ambulance_units(acting):
    """The requesting units this person may record for: the Dispatcher and the drivers any unit; staff of a
    unit (Nursing: OPD, ER, ...) their own units only."""
    from orgstructure.models import Unit

    if acting is None:
        return Unit.objects.none()
    qs = Unit.objects.filter(is_active=True, section__is_active=True).select_related("section")
    if is_dispatcher(acting) or is_driver(acting):
        return qs.order_by("section__name", "name")
    return qs.filter(pk__in=acting.units.values("pk")).order_by("section__name", "name")


def may_record_ambulance(acting):
    """Nursing (unit) staff, the Dispatcher or a driver: phone first, record right after (D1a)."""
    return ambulance_units(acting).exists()


def may_note_ambulance(acting, vr=None):
    """The AO (or the AO's OIC) notes completed ambulance trips; never one they recorded or drove."""
    if not is_ao(acting):
        return False
    if vr is None:
        return True
    return (vr.is_ambulance and vr.ao_noted_at is None and vr.status in (V.COMPLETED, V.NOT_SERVED)
            and acting.pk not in (vr.employee_id, vr.driver_id))
