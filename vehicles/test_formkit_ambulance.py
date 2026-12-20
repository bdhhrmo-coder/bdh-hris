"""Record Ambulance Trip on formkit (Part B, one column, owner exception 2026-12-13): the new page posts the same
fields and saves exactly what the old page saved. Made-up data only; no patient field exists."""

from datetime import timedelta

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from formkit.testing import same_save

from .models import VehicleRequest as V
from .models import VehicleRequestAction
from .test_ambulance import ACast
from .tests import at


def made():
    return {"trip": V.objects.all(), "log": VehicleRequestAction.objects.all()}


def local(dt):
    return timezone.localtime(dt).strftime("%Y-%m-%dT%H:%M")


@override_settings(VEHICLES_START_DATE=None)
class AmbulanceFormkitTests(TestCase):
    def setUp(self):
        self.c = ACast()
        self.day = timezone.localdate() - timedelta(days=1)
        self.client.force_login(self.c.nurse.user)

    def base(self):
        return {"unit": self.c.er.pk, "received_at": local(at(self.day, 10)), "destination": "Made-up Hospital",
                "medical_purpose": V.TRANSFER, "purpose": ""}

    def test_went_and_not_available_save_what_the_old_page_saved(self):
        url = reverse("vehicles:ambulance_new")
        went = dict(self.base(), available="yes", vehicle=self.c.amb.pk, driver=self.c.drv.pk,
                    actual_out=local(at(self.day, 10, 20)), odometer_out=500, actual_back=local(at(self.day, 12)),
                    odometer_in=540, incident="NONE")
        same_save(self, self.client, url, went, made, "ambulance", skip=("request", "*_at", "reference"))
        missed = dict(self.base(), available="no", unavailable_handling=V.MDRRMO, incident="NONE")
        same_save(self, self.client, url, missed, made, "ambulance", skip=("request", "*_at", "reference"))

    @override_settings(FORMKIT_FORMS=("ambulance",))
    def test_layout_and_errors(self):
        url = reverse("vehicles:ambulance_new")
        page = self.client.get(url).content.decode()
        for text in ("formkitSingle", "No patient information", "The request", "AO notes it", "vehSetNow"):
            self.assertIn(text, page)
        r = self.client.post(url, dict(self.base(), available="yes", incident="NONE"))
        self.assertContains(r, "correction. Nothing was submitted.")
        self.assertFalse(V.objects.exists())
