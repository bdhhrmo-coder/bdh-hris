"""Vehicles step veh-2: the ambulance trip log (Nov 29 D1a-D1d). Made-up data only; no patient details exist."""

from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from notifications.models import Notification

from . import access, services
from .models import Vehicle, VehicleRequest as V
from .tests import VCast, at


def amb_data(c, unit, day, available=True, back=True, **kw):
    d = dict(unit=unit, received_at=at(day, 10), destination="Made-up Provincial Hospital",
             medical_purpose=V.TRANSFER, purpose="", available=available)
    if available:
        d.update(vehicle=c.amb, driver=c.drv, actual_out=at(day, 10, 15), odometer_out=1000)
        if back:
            d.update(actual_back=at(day, 13), odometer_in=1060, fuel_litres=None, fuel_ref="", incident=V.NONE,
                     incident_text="", incident_ref="")
    else:
        d.update(unavailable_handling=V.MDRRMO)
    d.update(kw)
    return d


class ACast(VCast):
    def __init__(self):
        super().__init__()
        self.amb = Vehicle.objects.create(name="Ambulance 1", plate_no="TEST AMB1", kind=Vehicle.AMBULANCE)


@override_settings(VEHICLES_START_DATE=None)
class AmbulanceLogTests(TestCase):
    def setUp(self):
        self.c = ACast()
        self.day = timezone.localdate() - timedelta(days=1)

    def test_who_records_and_for_which_unit(self):
        c = self.c
        self.assertEqual(list(access.ambulance_units(c.nurse)), [c.er])  # own unit only
        self.assertTrue(access.ambulance_units(c.disp).filter(pk=c.er.pk).exists())  # Dispatcher: any unit
        self.assertTrue(access.ambulance_units(c.drv).filter(pk=c.er.pk).exists())  # a driver: any unit
        self.assertFalse(access.may_record_ambulance(c.labstaff))  # no unit, not a driver
        other = c.er.section.units.exclude(pk=c.er.pk).first()
        with self.assertRaises(PermissionDenied):
            services.record_ambulance(c.nurse, c.nurse.user, amb_data(c, other, self.day))

    def test_completed_trip_no_approval_then_ao_notes(self):
        c = self.c
        vr, warnings = services.record_ambulance(c.nurse, c.nurse.user, amb_data(c, c.er, self.day))
        self.assertEqual(warnings, [])
        self.assertEqual((vr.status, vr.kind, vr.km, vr.response_minutes), (V.COMPLETED, Vehicle.AMBULANCE, 60, 15))
        self.assertTrue(vr.reference.startswith("VR-"))
        self.assertEqual(services.ambulance_to_note(c.ao), [vr])
        self.assertEqual(services.ambulance_to_note(c.coh), [])  # the AO notes
        self.assertEqual(services.note_ambulance([vr], c.nurse, c.nurse.user), 0)
        self.assertEqual(services.note_ambulance([vr], c.ao, c.ao.user), 1)
        vr.refresh_from_db()
        self.assertIsNotNone(vr.ao_noted_at)
        self.assertEqual(services.ambulance_to_note(c.ao), [])
        self.assertEqual([a.action for a in vr.actions.all()], ["record_ambulance", "complete", "ao_note"])

    def test_still_out_then_recorder_records_return(self):
        c = self.c
        vr, _ = services.record_ambulance(c.nurse, c.nurse.user, amb_data(c, c.er, self.day, back=False))
        self.assertEqual(vr.status, V.OUT)
        self.assertEqual(services.ambulance_to_note(c.ao), [])  # noted only when back
        self.assertTrue(access.may_record_trip(c.nurse, vr))
        self.assertFalse(access.may_record_trip(c.labstaff, vr))
        services.complete(vr, c.nurse, c.nurse.user, {"actual_back": at(self.day, 12), "odometer_in": 1040,
                                                       "incident": V.NONE})
        self.assertEqual(vr.status, V.COMPLETED)

    def test_not_available(self):
        c = self.c
        vr, _ = services.record_ambulance(c.disp, c.disp.user, amb_data(c, c.er, self.day, available=False))
        self.assertEqual((vr.status, vr.unavailable_handling, vr.vehicle_id), (V.NOT_SERVED, V.MDRRMO, None))
        self.assertEqual(services.ambulance_to_note(c.ao), [vr])
        with self.assertRaises(ValidationError):
            services.record_ambulance(c.disp, c.disp.user, amb_data(c, c.er, self.day, available=False,
                                                                    unavailable_handling=""))

    def test_checks(self):
        c = self.c
        bad = [
            dict(vehicle=c.van),  # not an ambulance
            dict(driver=c.labstaff),  # not on the Driver list
            dict(actual_out=at(self.day, 9)),  # before the request was received
            dict(medical_purpose=V.OTHER_MEDICAL),  # "Other" needs a note
            dict(odometer_in=900),  # lower than the odometer out
        ]
        for extra in bad:
            with self.assertRaises(ValidationError, msg=extra):
                services.record_ambulance(c.nurse, c.nurse.user, amb_data(c, c.er, self.day, **extra))
        self.assertFalse(V.objects.exists())

    def test_incident_tells_ao_and_gsu_head(self):
        c = self.c
        services.record_ambulance(c.nurse, c.nurse.user, amb_data(
            c, c.er, self.day, incident=V.CRASH, incident_text="Made-up minor scrape", incident_ref="IR-1"))
        self.assertTrue(Notification.objects.filter(recipient=c.ao, message__contains="Incident").exists())

    def test_no_patient_field(self):
        names = {f.name for f in V._meta.get_fields()}
        self.assertFalse({n for n in names if "patient" in n or "diagnos" in n or "age" == n})

    def test_pages(self):
        c = self.c
        self.client.force_login(c.nurse.user)
        r = self.client.get(reverse("vehicles:ambulance_new"))
        self.assertContains(r, "No patient name or details")
        post = {"unit": c.er.pk, "received_at": at(self.day, 10).astimezone(timezone.get_current_timezone())
                .strftime("%Y-%m-%dT%H:%M"), "destination": "Made-up Hospital", "medical_purpose": V.TRANSFER,
                "available": "yes", "vehicle": c.amb.pk, "driver": c.drv.pk,
                "actual_out": timezone.localtime(at(self.day, 10, 20)).strftime("%Y-%m-%dT%H:%M"),
                "odometer_out": 500, "incident": "NONE"}
        r = self.client.post(reverse("vehicles:ambulance_new"), post)
        vr = V.objects.get()
        self.assertRedirects(r, reverse("vehicles:detail", args=[vr.pk]))
        self.assertEqual(vr.status, V.OUT)
        self.assertContains(self.client.get(reverse("vehicles:ambulance")), vr.reference)
        self.assertEqual(self.client.get(reverse("vehicles:mine")).context["rows"].count(), 0)  # not a request
        # The AO notes all shown.
        services.complete(vr, c.nurse, c.nurse.user, {"actual_back": at(self.day, 11), "odometer_in": 520,
                                                       "incident": V.NONE})
        self.client.force_login(c.ao.user)
        r = self.client.get(reverse("vehicles:ambulance"))
        self.assertContains(r, "Note all shown (1)")
        self.client.post(reverse("vehicles:ambulance_note"), {"all": "1", "ids": [vr.pk]})
        vr.refresh_from_db()
        self.assertIsNotNone(vr.ao_noted_at)
        # Lab staff: no unit, not a driver, not on the trip list.
        self.client.force_login(c.labstaff.user)
        self.assertEqual(self.client.get(reverse("vehicles:ambulance")).status_code, 403)
        self.assertEqual(self.client.get(reverse("vehicles:detail", args=[vr.pk])).status_code, 404)

    def test_count_for_ao(self):
        c = self.c
        from homepage.kpis import waiting_for_me

        services.record_ambulance(c.nurse, c.nurse.user, amb_data(c, c.er, self.day))
        items = {u: n for _, n, u in waiting_for_me(c.ao, c.ao.user)}
        self.assertEqual(items.get("vehicles:ambulance"), 1)
