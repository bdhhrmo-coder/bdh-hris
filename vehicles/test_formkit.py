"""Service vehicle request on formkit (Part B, owner approval 2026-12-13): the one-column page posts the same
fields and saves exactly what the old page saved. Made-up data only."""

from datetime import timedelta

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from formkit.testing import same_save

from .models import VehicleRequest as V
from .tests import VCast, errand


def made():
    from .models import VehicleRequestAction
    return {"request": V.objects.all(), "log": VehicleRequestAction.objects.all()}


@override_settings(VEHICLES_START_DATE=None)
class VehicleFormkitTests(TestCase):
    def setUp(self):
        self.c = VCast()
        self.client.force_login(self.c.labstaff.user)
        self.day = timezone.localdate() + timedelta(days=4)

    def at(self, h):
        return f"{self.day:%Y-%m-%d}T{h:02d}:00"

    def test_standalone_and_linked_save_what_the_old_page_saved(self):
        office = f"s{self.c.lab.pk}"
        same_save(self, self.client, reverse("vehicles:new"),
                  {"parent": "", "office": office, "purpose": "Supplies", "pickup": "BDH", "destination": "Depot",
                   "depart_at": self.at(8), "return_by": self.at(10)}, made, "vehicle", skip=("request", "*_at"))
        e = errand(self.c.labstaff, self.day)
        same_save(self, self.client, reverse("vehicles:new"),
                  {"parent": f"r{e.pk}", "office": office, "pickup": "BDH", "depart_at": self.at(8),
                   "return_by": self.at(12)}, made, "vehicle", skip=("request", "*_at"))

    @override_settings(FORMKIT_FORMS=("vehicle",))
    def test_offers_a_draft_with_the_file_note(self):
        page = self.client.get(reverse("vehicles:new")).content.decode()
        self.assertIn('id="fk-draft-config"', page)
        self.assertIn("Save draft", page)

    def test_layout_and_errors(self):
        page = self.client.get(reverse("vehicles:new")).content.decode()
        for text in ("formkitSingle", "What the trip is for", "When and where", "Dispatcher assigns", "veh-tabs"):
            self.assertIn(text, page)
        r = self.client.post(reverse("vehicles:new"), {"parent": "", "office": f"s{self.c.lab.pk}", "pickup": "BDH"})
        self.assertContains(r, "correction. Nothing was submitted.")
        self.assertFalse(V.objects.exists())


@override_settings(VEHICLES_START_DATE=None)
class VehicleSetupFormkitTests(TestCase):
    """Vehicles and Drivers: the add-a-vehicle and out-of-service forms, embedded (key "vehicle_setup")."""

    def setUp(self):
        self.c = VCast()
        self.client.force_login(self.c.hradmin.user)

    def test_add_forms_save_what_the_old_page_saved(self):
        from .models import SettingChange, Vehicle, VehicleDowntime
        url = reverse("vehicles:settings")
        same_save(self, self.client, url, {"what": "vehicle", "v-name": "Van 9", "v-plate_no": "TEST 909",
                                           "v-kind": "SERVICE", "v-active": "on"},
                  lambda: {"v": Vehicle.objects.filter(plate_no="TEST 909"),
                           "log": SettingChange.objects.all()}, "vehicle_setup", skip=("changed_at", "changed_by"))
        van = Vehicle.objects.get(plate_no="TEST 909")
        same_save(self, self.client, url, {"what": "downtime", "d-vehicle": van.pk, "d-start_date": "2027-05-01",
                                           "d-reason": "Change oil"},
                  lambda: {"d": VehicleDowntime.objects.all()}, "vehicle_setup", skip=("vehicle", "created_by"))

    @override_settings(FORMKIT_FORMS=("vehicle_setup",))
    def test_errors_show_in_the_summary(self):
        r = self.client.post(reverse("vehicles:settings"), {"what": "vehicle", "v-name": "", "v-plate_no": "",
                                                            "v-kind": "SERVICE", "v-active": "on"})
        self.assertContains(r, "correction. Nothing was submitted.")
        self.assertContains(r, "Driver list")  # the page's lists stay
