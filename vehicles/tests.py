"""Vehicles (Phase 2, veh-1): routing, link to an errand / Travel Order, dispatch checks, the trip record and the
"After hours" label (decision 3). Made-up data only."""

from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import RoleAssignment as R
from joborders.testutil import Cast
from notifications.models import Notification
from official_requests.models import OfficialRequest as OR
from schedules.models import DutySchedule, ScheduleCell, ScheduleRow, ShiftCode

from . import services
from .models import Driver, SettingChange, Vehicle, VehicleDowntime, VehicleRequest as V

TZ = timezone.get_current_timezone()


def at(d, h, mi=0):
    return timezone.make_aware(datetime.combine(d, time(h, mi)), TZ)


class VCast(Cast):
    """The Job Order cast plus a Dispatcher, two drivers and two vehicles."""

    def __init__(self):
        super().__init__()
        self.disp = self.emp("vdisp", self.gsu, role=R.DISPATCHER)
        self.drv = self.emp("vdrv", self.gsu)
        self.drv2 = self.emp("vdrv2", self.gsu)
        Driver.objects.create(employee=self.drv)
        Driver.objects.create(employee=self.drv2)
        self.van = Vehicle.objects.create(name="Van 1", plate_no="TEST 001")
        self.pickup = Vehicle.objects.create(name="Pick-up 1", plate_no="TEST 002")


def standalone(cast, who, day, h=9, hours=3, **kw):
    data = dict(parent=None, section=who.sections.first(), unit=who.units.first(), purpose="Pick up made-up supplies",
                pickup="BDH", destination="Made-up warehouse", depart_at=at(day, h), return_by=at(day, h + hours),
                other_passengers="Boxes", **kw)
    return services.file_request(who, who.user, data)


def errand(emp, day, status=OR.APPROVED, kind=OR.TRAVEL):
    return OR.objects.create(request_type=kind, employee=emp, start_date=day, end_date=day, destination="Made-up town",
                             purpose="Made-up errand", status=status,
                             expenses_authorized=OR.PER_DIEM if kind == OR.OFFICIAL_BUSINESS else "")


def linked(cast, parent, day, h=8, hours=4):
    who = parent.employee
    data = dict(parent=parent, section=who.sections.first(), unit=None, purpose="", pickup="BDH", destination="",
                depart_at=at(day, h), return_by=at(day, h + hours), other_passengers="")
    return services.file_request(who, who.user, data)


def schedule(cast, emp, day, start=8, end=17):
    shift, _ = ShiftCode.objects.get_or_create(code=f"T{start}-{end}", defaults=dict(
        start_time=time(start), end_time=time(end), is_duty=True))
    sched, _ = DutySchedule.objects.get_or_create(section=cast.gsu, year=day.year, month=day.month, defaults=dict(
        status=DutySchedule.APPROVED, prepared_by=cast.hradmin.user, preparer_role="HR",
        cutoff_date=day.replace(day=1)))
    row, _ = ScheduleRow.objects.get_or_create(schedule=sched, employee=emp)
    ScheduleCell.objects.update_or_create(row=row, date=day, defaults={"shift": shift})


class RoutingTests(TestCase):
    def setUp(self):
        self.c = VCast()
        self.day = timezone.localdate() - timedelta(days=2)

    def test_standalone_route_and_no_self_acting(self):
        c = self.c
        vr = standalone(c, c.labstaff, self.day)
        self.assertEqual(vr.status, V.FILED)
        self.assertTrue(vr.reference.startswith(f"VR-{timezone.localdate().year}-"))
        with self.assertRaises(PermissionDenied):
            services.endorse(vr, c.labstaff, c.labstaff.user)
        with self.assertRaises(PermissionDenied):
            services.approve(vr, c.ao, c.ao.user)  # not before the office head
        services.endorse(vr, c.labhead, c.labhead.user)
        self.assertEqual(vr.status, V.NOTED)
        services.approve(vr, c.ao, c.ao.user)
        self.assertEqual(vr.status, V.APPROVED)
        self.assertTrue(Notification.objects.filter(recipient=c.disp).exists())
        with self.assertRaises(PermissionDenied):
            services.assign(vr, c.labstaff, c.labstaff.user, c.van, c.drv)  # not a dispatcher
        services.assign(vr, c.disp, c.disp.user, c.van, c.drv)
        self.assertEqual(vr.status, V.ASSIGNED)
        services.depart(vr, c.drv, c.drv.user, at(self.day, 9), 1000)
        services.complete(vr, c.drv, c.drv.user, {"actual_back": at(self.day, 11), "odometer_in": 1042,
                                                  "fuel_litres": Decimal("5"), "fuel_ref": "F-1", "incident": V.NONE})
        self.assertEqual((vr.status, vr.km), (V.COMPLETED, 42))
        self.assertEqual([a.action for a in vr.actions.all()],
                         ["file", "endorse", "approve", "assign", "depart", "complete"])

    def test_section_head_goes_to_ao_and_ao_own_goes_to_coh(self):
        c = self.c
        vr = standalone(c, c.labhead, self.day)
        self.assertEqual(vr.status, V.NOTED)
        c.ao.sections.add(c.lab)
        own = standalone(c, c.ao, self.day)
        services.endorse(own, c.labhead, c.labhead.user)
        with self.assertRaises(PermissionDenied):
            services.approve(own, c.ao, c.ao.user)
        services.approve(own, c.coh, c.coh.user)
        self.assertEqual(own.status, V.APPROVED)

    def test_return_needs_remark_and_resubmit_starts_again(self):
        c = self.c
        vr = standalone(c, c.labstaff, self.day)
        with self.assertRaises(ValidationError):
            services.return_request(vr, c.labhead, c.labhead.user, "  ")
        services.return_request(vr, c.labhead, c.labhead.user, "Wrong date")
        self.assertEqual(vr.status, V.RETURNED)
        data = dict(parent=None, section=c.lab, unit=None, purpose="Supplies", pickup="BDH", destination="Depot",
                    depart_at=at(self.day, 13), return_by=at(self.day, 15), other_passengers="")
        services.resubmit(vr, c.labstaff, c.labstaff.user, data)
        self.assertEqual(vr.status, V.FILED)

    def test_cancel_until_the_vehicle_leaves(self):
        c = self.c
        vr = standalone(c, c.labhead, self.day)
        services.approve(vr, c.ao, c.ao.user)
        services.assign(vr, c.disp, c.disp.user, c.van, c.drv)
        services.depart(vr, c.disp, c.disp.user, at(self.day, 9), 10)
        with self.assertRaises(PermissionDenied):
            services.cancel(vr, c.labhead, c.labhead.user)


class LinkTests(TestCase):
    def setUp(self):
        self.c = VCast()
        self.day = timezone.localdate() + timedelta(days=3)

    def test_approved_errand_goes_straight_to_dispatcher_with_its_traveller(self):
        c = self.c
        e = errand(c.labstaff, self.day)
        self.assertIn(f"r{e.pk}", [k for k, _, _ in services.linkable_parents(c.labstaff)])
        vr = linked(c, e, self.day)
        self.assertEqual(vr.status, V.APPROVED)
        self.assertEqual((vr.destination, vr.purpose), ("Made-up town", "Made-up errand"))
        self.assertEqual(list(vr.passengers.all()), [c.labstaff])

    def test_pending_errand_cannot_be_linked_but_a_recommended_travel_order_can(self):
        c = self.c
        errand(c.labstaff, self.day, status=OR.SUBMITTED)
        self.assertEqual(services.linkable_parents(c.labstaff), [])
        to = errand(c.labstaff, self.day, status=OR.RECOMMENDED_BY_AO, kind=OR.OFFICIAL_BUSINESS)
        self.assertEqual([o for _, o, _ in services.linkable_parents(c.labstaff)], [to])
        vr = linked(c, to, self.day)
        services.assign(vr, c.disp, c.disp.user, c.van, c.drv)
        vr.actual_out = at(self.day, 8)
        self.assertTrue(services.before_governor(vr))  # D4

    def test_cancelled_errand_cancels_its_trip(self):
        c = self.c
        e = errand(c.labstaff, self.day)
        vr = linked(c, e, self.day)
        e.status = OR.CANCELLED
        e.save()
        services.sync_with_parents()
        vr.refresh_from_db()
        self.assertEqual(vr.status, V.CANCELLED)
        self.assertEqual(vr.actions.last().action, "parent_cancelled")


class DispatchTests(TestCase):
    def setUp(self):
        self.c = VCast()
        self.day = timezone.localdate() + timedelta(days=5)
        c = self.c
        self.vr = linked(c, errand(c.labstaff, self.day), self.day, h=8, hours=4)

    def test_out_of_service_vehicle_is_refused(self):
        c = self.c
        VehicleDowntime.objects.create(vehicle=c.van, start_date=self.day, end_date=None, reason="Brakes",
                                       created_by=c.hradmin.user)
        with self.assertRaises(ValidationError):
            services.assign(self.vr, c.disp, c.disp.user, c.van, c.drv)

    def test_driver_must_be_on_the_list(self):
        c = self.c
        with self.assertRaises(ValidationError):
            services.assign(self.vr, c.disp, c.disp.user, c.van, c.tech)

    def test_double_booking_needs_an_override_reason(self):
        c = self.c
        other = linked(c, errand(c.nurse, self.day), self.day, h=10, hours=2)
        services.assign(self.vr, c.disp, c.disp.user, c.van, c.drv)
        with self.assertRaises(ValidationError):
            services.assign(other, c.disp, c.disp.user, c.van, c.drv2)
        services.assign(other, c.disp, c.disp.user, c.van, c.drv2, override_reason="Same route, AO agreed")
        self.assertEqual(other.override_reason, "Same route, AO agreed")

    def test_schedule_warns_but_never_blocks(self):
        c = self.c
        warning = services.assign(self.vr, c.disp, c.disp.user, c.van, c.drv)
        self.assertIn("no approved duty schedule", warning)
        schedule(c, c.drv2, self.day, 8, 17)
        self.assertEqual(services.driver_schedule_warning(c.drv2, self.vr), "")
        schedule(c, c.drv, self.day + timedelta(days=1))  # a schedule, but no duty on the trip day
        self.assertIn("off duty", services.driver_schedule_warning(c.drv, self.vr))

    def test_change_before_departure_needs_reason_and_tells_people(self):
        c = self.c
        services.assign(self.vr, c.disp, c.disp.user, c.van, c.drv)
        with self.assertRaises(ValidationError):
            services.assign(self.vr, c.disp, c.disp.user, c.pickup, c.drv2)
        services.assign(self.vr, c.disp, c.disp.user, c.pickup, c.drv2, change_reason="Van needs washing")
        self.assertEqual(self.vr.actions.last().action, "reassign")
        self.assertTrue(Notification.objects.filter(recipient=c.drv, message__contains="changed").exists())

    def test_not_served_needs_reason(self):
        c = self.c
        with self.assertRaises(ValidationError):
            services.not_served(self.vr, c.disp, c.disp.user, "")
        services.not_served(self.vr, c.disp, c.disp.user, "Both vans out")
        self.assertEqual(self.vr.status, V.NOT_SERVED)

    def test_dispatcher_never_assigns_own_request(self):
        c = self.c
        own = linked(c, errand(c.disp, self.day), self.day)
        with self.assertRaises(PermissionDenied):
            services.assign(own, c.disp, c.disp.user, c.van, c.drv)
        services.assign(own, c.ao, c.ao.user, c.van, c.drv)  # the AO may dispatch


class TripRecordTests(TestCase):
    def setUp(self):
        self.c = VCast()
        self.day = timezone.localdate() - timedelta(days=3)

    def _trip(self, h_out, back, odo_in=1050):
        c = self.c
        vr = standalone(c, c.labhead, self.day, h=h_out, hours=2)
        services.approve(vr, c.ao, c.ao.user)
        services.assign(vr, c.disp, c.disp.user, c.van, c.drv)
        services.depart(vr, c.drv, c.drv.user, at(self.day, h_out), 1000)
        services.complete(vr, c.drv, c.drv.user, {"actual_back": back, "odometer_in": odo_in, "incident": V.NONE})
        return vr

    def test_after_hours_against_the_shift(self):
        schedule(self.c, self.c.drv, self.day, 8, 17)
        late = self._trip(15, at(self.day, 18))
        self.assertTrue(late.after_hours)
        self.assertIn("shift ended", late.after_hours_note)
        self.assertTrue(Notification.objects.filter(recipient=self.c.hradmin, message__contains="after hours").exists())
        ontime = self._trip(9, at(self.day, 16))
        self.assertFalse(ontime.after_hours)

    def test_after_hours_without_a_schedule_and_overnight(self):
        self.assertTrue(self._trip(14, at(self.day, 17, 30)).after_hours)
        self.assertFalse(self._trip(9, at(self.day, 16, 59)).after_hours)
        overnight = self._trip(9, at(self.day + timedelta(days=1), 7))
        self.assertEqual(overnight.after_hours_note, "overnight trip")

    def test_a_trip_never_creates_ot_or_cto(self):
        from cto.models import CTOClaim as CTOCreditEntry

        before = (OR.objects.count(), CTOCreditEntry.objects.count())
        self._trip(15, at(self.day + timedelta(days=1), 2))
        self.assertEqual((OR.objects.count(), CTOCreditEntry.objects.count()), before)

    def test_odometer_and_times_are_checked(self):
        c = self.c
        vr = standalone(c, c.labhead, self.day)
        services.approve(vr, c.ao, c.ao.user)
        services.assign(vr, c.disp, c.disp.user, c.van, c.drv)
        services.depart(vr, c.drv, c.drv.user, at(self.day, 9), 1000)
        for bad in ({"actual_back": at(self.day, 11), "odometer_in": 999},
                    {"actual_back": at(self.day, 8), "odometer_in": 1010},
                    {"actual_back": at(self.day, 11), "odometer_in": 1010, "incident": V.CRASH}):
            with self.assertRaises(ValidationError):
                services.complete(vr, c.drv, c.drv.user, {"incident": V.NONE, **bad})

    def test_incident_tells_ao_and_gsu_head(self):
        c = self.c
        vr = standalone(c, c.labhead, self.day)
        services.approve(vr, c.ao, c.ao.user)
        services.assign(vr, c.disp, c.disp.user, c.van, c.drv)
        services.depart(vr, c.drv, c.drv.user, at(self.day, 9), 1000)
        services.complete(vr, c.drv, c.drv.user, {"actual_back": at(self.day, 11), "odometer_in": 1010,
                                                  "incident": V.CRASH, "incident_text": "Scratched a made-up post"})
        for who in (c.ao, c.gsuhead):
            self.assertTrue(Notification.objects.filter(recipient=who, message__startswith="Incident").exists())


@override_settings(VEHICLES_START_DATE=None)
class ViewTests(TestCase):
    def setUp(self):
        self.c = VCast()

    def login(self, emp):
        self.client.force_login(emp.user)

    def test_pages_open_for_their_roles(self):
        c = self.c
        day = timezone.localdate() + timedelta(days=2)
        vr = linked(c, errand(c.labstaff, day), day)
        for who, names in ((c.labstaff, ["vehicles:mine", "vehicles:new", "vehicles:approvals"]),
                           (c.disp, ["vehicles:board", "vehicles:trips", "vehicles:settings"]),
                           (c.hradmin, ["vehicles:trips", "vehicles:settings"]),
                           (c.ao, ["vehicles:board", "vehicles:trips"])):
            self.login(who)
            for n in names:
                self.assertEqual(self.client.get(reverse(n)).status_code, 200, (who, n))
        self.login(c.disp)
        page = self.client.get(reverse("vehicles:detail", args=[vr.pk]))
        self.assertContains(page, "Assign a vehicle and a driver")
        self.login(c.tech)
        self.assertEqual(self.client.get(reverse("vehicles:detail", args=[vr.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("vehicles:trips")).status_code, 403)
        self.assertEqual(self.client.get(reverse("vehicles:settings")).status_code, 403)

    def test_file_standalone_and_linked_from_the_form(self):
        c = self.c
        self.login(c.labstaff)
        day = timezone.localdate() + timedelta(days=4)
        fmt = lambda h: f"{day:%Y-%m-%d}T{h:02d}:00"  # noqa: E731
        office = f"s{c.lab.pk}"
        r = self.client.post(reverse("vehicles:new"), {"parent": "", "office": office, "purpose": "Supplies",
                                                       "pickup": "BDH", "destination": "Depot",
                                                       "depart_at": fmt(8), "return_by": fmt(10)})
        vr = V.objects.get()
        self.assertRedirects(r, reverse("vehicles:detail", args=[vr.pk]))
        self.assertEqual(vr.status, V.FILED)
        e = errand(c.labstaff, day)
        self.client.post(reverse("vehicles:new"), {"parent": f"r{e.pk}", "office": office, "pickup": "BDH",
                                                   "depart_at": fmt(8), "return_by": fmt(12)})
        self.assertEqual(V.objects.get(official_request=e).status, V.APPROVED)
        r = self.client.post(reverse("vehicles:new"), {"parent": f"r{e.pk}", "office": office, "pickup": "BDH",
                                                       "depart_at": f"{day + timedelta(days=3):%Y-%m-%d}T08:00",
                                                       "return_by": f"{day + timedelta(days=3):%Y-%m-%d}T10:00"})
        self.assertContains(r, "covers")  # outside the errand's dates

    def test_settings_changes_are_logged_and_in_the_audit_log(self):
        c = self.c
        self.login(c.hradmin)
        self.client.post(reverse("vehicles:settings"), {"what": "vehicle", "v-name": "Van 2", "v-plate_no": "TEST 003",
                                                        "v-kind": "SERVICE", "v-active": "on"})
        van2 = Vehicle.objects.get(plate_no="TEST 003")
        self.client.post(reverse("vehicles:settings"), {"what": "downtime", "d-vehicle": van2.pk,
                                                        "d-start_date": "2027-05-01", "d-reason": "Change oil"})
        self.client.post(reverse("vehicles:settings"), {"what": "driver", "r-employee": c.tech.pk})
        self.assertTrue(Driver.objects.filter(employee=c.tech, active=True).exists())
        self.assertEqual(SettingChange.objects.count(), 3)
        from auditlog.aggregation import audit_rows

        self.assertEqual(len([r for r in audit_rows(module="Vehicles")]), 3)

    def test_trip_list_after_hours_filter(self):
        c = self.c
        day = timezone.localdate().replace(day=1)
        vr = standalone(c, c.labhead, day)
        V.objects.filter(pk=vr.pk).update(status=V.COMPLETED, after_hours=True, after_hours_note="overnight trip")
        self.login(c.hradmin)
        page = self.client.get(reverse("vehicles:trips") + f"?month={day:%Y-%m}&after_hours=1")
        self.assertContains(page, vr.reference)
        self.assertContains(page, "overnight trip")


class StartDateTests(TestCase):
    @override_settings(VEHICLES_START_DATE=date(2099, 1, 1))
    def test_hidden_until_the_start_date_except_setup(self):
        c = VCast()
        self.client.force_login(c.disp.user)
        self.assertContains(self.client.get(reverse("vehicles:new")), "not yet in use")
        self.assertEqual(self.client.get(reverse("vehicles:settings")).status_code, 200)
        home = self.client.get(reverse("vehicles:settings"))
        self.assertNotContains(home, reverse("vehicles:board"))
