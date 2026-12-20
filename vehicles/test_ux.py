"""Vehicles UI refresh (2026-12-12): display only. Tabs, assignment hints, the return inside the Ambulance Log,
the AO's "Note selected", the request form's route preview. Made-up data; no patient details exist."""

from datetime import timedelta

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import services
from .models import VehicleDowntime, VehicleRequest as V
from .test_ambulance import ACast, amb_data
from .tests import errand, linked


@override_settings(VEHICLES_START_DATE=None)
class UxTests(TestCase):
    def setUp(self):
        self.c = ACast()
        self.yday = timezone.localdate() - timedelta(days=1)

    def test_tabs_follow_the_menu(self):
        c = self.c
        self.client.force_login(c.nurse.user)
        page = self.client.get(reverse("vehicles:ambulance")).content.decode()
        self.assertIn('class="veh-tabs"', page)
        self.assertIn("Record trip", page)
        self.assertNotIn(reverse("vehicles:board"), page.split('class="veh-tabs"')[1].split("</nav>")[0])
        self.client.force_login(c.disp.user)
        page = self.client.get(reverse("vehicles:board")).content.decode()
        tabs = page.split('class="veh-tabs"')[1].split("</nav>")[0]
        self.assertIn("Vehicle Dispatch", tabs)
        self.assertIn(reverse("vehicles:trips"), tabs)
        self.assertIn("Out of service", page)  # filter pill

    def test_assignment_options_show_what_matters(self):
        c = self.c
        day = timezone.localdate() + timedelta(days=4)
        vr = linked(c, errand(c.labstaff, day), day, h=8, hours=4)
        other = linked(c, errand(c.nurse, day), day, h=10, hours=2)
        services.assign(other, c.disp, c.disp.user, c.pickup, c.drv2)
        VehicleDowntime.objects.create(vehicle=c.van, start_date=day, end_date=None, reason="Brakes",
                                       created_by=c.hradmin.user)
        vehicles, drivers = services.assignment_options(vr)
        by = {o["obj"].pk: o for o in vehicles}
        self.assertEqual(by[c.van.pk]["down"].reason, "Brakes")
        self.assertIn(other.reference, by[c.pickup.pk]["clash"])
        self.assertEqual(by[c.amb.pk]["clash"], "")
        dby = {o["obj"].pk: o for o in drivers}
        self.assertIn(other.reference, dby[c.drv2.pk]["clash"])
        self.assertEqual(dby[c.drv.pk]["schedule"], "no approved schedule")  # warning only
        self.client.force_login(c.disp.user)
        page = self.client.get(reverse("vehicles:detail", args=[vr.pk])).content.decode()
        self.assertIn("out of service: Brakes", page)
        self.assertIn('data-clash="1"', page)
        self.assertIn("Confirm: not served", page)

    def test_return_from_the_log_comes_back_to_the_log(self):
        c = self.c
        vr, _ = services.record_ambulance(c.nurse, c.nurse.user, amb_data(c, c.er, self.yday, back=False))
        self.client.force_login(c.nurse.user)
        page = self.client.get(reverse("vehicles:ambulance"))
        self.assertContains(page, "On the trip now")
        self.assertContains(page, "Record return")
        r = self.client.post(reverse("vehicles:act", args=[vr.pk]), {
            "action": "complete", "next": reverse("vehicles:ambulance"),
            "actual_back": timezone.localtime(vr.actual_out + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M"),
            "odometer_in": 1030, "incident": V.NONE})
        self.assertRedirects(r, reverse("vehicles:ambulance"), fetch_redirect_response=False)
        vr.refresh_from_db()
        self.assertEqual((vr.status, vr.km), (V.COMPLETED, 30))
        r = self.client.post(reverse("vehicles:act", args=[vr.pk]), {"action": "complete",
                                                                       "next": "//elsewhere.example/"})
        self.assertRedirects(r, reverse("vehicles:detail", args=[vr.pk]), fetch_redirect_response=False)

    def test_ao_notes_only_the_selected(self):
        c = self.c
        a, _ = services.record_ambulance(c.nurse, c.nurse.user, amb_data(c, c.er, self.yday))
        b, _ = services.record_ambulance(c.nurse, c.nurse.user, amb_data(c, c.er, self.yday, available=False))
        self.client.force_login(c.ao.user)
        self.assertContains(self.client.get(reverse("vehicles:ambulance")), "Note selected")
        self.client.post(reverse("vehicles:ambulance_note"), {"all": "1", "ids": [b.pk]})
        a.refresh_from_db()
        b.refresh_from_db()
        self.assertIsNone(a.ao_noted_at)
        self.assertIsNotNone(b.ao_noted_at)

    def test_request_form_route_preview_and_no_patient_fields(self):
        c = self.c
        self.client.force_login(c.labstaff.user)
        page = self.client.get(reverse("vehicles:new")).content.decode()
        self.assertIn("Approval path:", page)
        self.assertIn("Cargo or what is carried", page)
        self.client.force_login(c.nurse.user)
        page = self.client.get(reverse("vehicles:ambulance_new")).content.decode().lower()
        self.assertIn("destination facility or barangay", page)
        for word in ('name="patient', 'name="age', 'name="diagnosis', 'name="condition', 'name="address'):
            self.assertNotIn(word, page)
