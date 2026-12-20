"""Job Order on formkit, one column (Part B, owner exception 2026-12-13): the page posts the same fields and saves
exactly what the old page saved. Made-up data only."""

from django.test import TestCase, override_settings
from django.urls import reverse

from formkit.testing import same_save

from .models import JobOrder as J
from .models import JobOrderAction
from .test_views import _IN_USE, file_post
from .testutil import Cast, service


def setUpModule():
    _IN_USE.enable()


def tearDownModule():
    _IN_USE.disable()


def made():
    return {"job": J.objects.all(), "log": JobOrderAction.objects.all()}


class JobOrderFormkitTests(TestCase):
    def setUp(self):
        self.c = Cast()
        self.repair = service("Electrical", "REPAIR")

    def test_new_job_saves_what_the_old_page_saved(self):
        self.client.force_login(self.c.labstaff.user)
        same_save(self, self.client, reverse("joborders:new"), file_post(self.c, self.c.labstaff, self.repair),
                  made, "joborder", skip=("job", "*_at"))

    def test_emergency_saves_the_same(self):
        self.client.force_login(self.c.labstaff.user)
        data = file_post(self.c, self.c.labstaff, self.repair, priority="EMERGENCY", call_received_at="2026-12-10T09:15")
        same_save(self, self.client, reverse("joborders:new"), data, made, "joborder", skip=("job", "*_at"))

    @override_settings(FORMKIT_FORMS=("joborder",))
    def test_offers_a_draft_with_the_file_note(self):
        self.client.force_login(self.c.labstaff.user)
        page = self.client.get(reverse("joborders:new")).content.decode()
        self.assertIn('id="fk-draft-config"', page)
        self.assertIn("Save draft", page)

    def test_layout_duplicate_and_errors(self):
        self.client.force_login(self.c.labstaff.user)
        page = self.client.get(reverse("joborders:new")).content.decode()
        for text in ("formkitSingle", "Type of Service", "Details of Work", 'id="jo-form"', "GSU / ICTU", 'id="jo-due"'):
            self.assertIn(text, page)
        self.client.post(reverse("joborders:new"), file_post(self.c, self.c.labstaff, self.repair))
        r = self.client.post(reverse("joborders:new"), file_post(self.c, self.c.labstaff, self.repair))
        self.assertContains(r, "already has an open job order")
        r = self.client.post(reverse("joborders:new"), file_post(self.c, self.c.labstaff, self.repair, details=""))
        self.assertContains(r, "correction. Nothing was submitted.")
        self.assertEqual(J.objects.count(), 1)


class PMLineFormkitTests(TestCase):
    """Preventive maintenance line (one column; key "pm_line")."""

    def test_new_page_saves_what_the_old_page_saved(self):
        from datetime import timedelta

        from django.utils import timezone

        from .models import PMLineAction, PMScheduleLine as L
        c = Cast()
        svc = service("Preventive", "MAINTENANCE")
        self.client.force_login(c.gsuhead.user)
        data = {"what": "Aircon, laboratory", "location": "Laboratory", "office": f"s{c.lab.pk}",
                "service_type": svc.pk, "frequency": L.QUARTERLY,
                "next_date": (timezone.localdate() + timedelta(days=30)).isoformat()}
        same_save(self, self.client, reverse("joborders:pm_new"), data,
                  lambda: {"line": L.objects.all(), "log": PMLineAction.objects.all()}, "pm_line",
                  skip=("line", "created_by", "acted_by", "*_at"))
