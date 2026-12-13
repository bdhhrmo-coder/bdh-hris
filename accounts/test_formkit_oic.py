"""OIC designation forms on formkit (Part B, owner approval 2026-12-13): the embedded card posts the same
fields and saves exactly what the old form saved. Made-up data only."""

import tempfile
from datetime import timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import RoleAssignment as R
from formkit.testing import same_save
from orgstructure.models import Section

from .test_oic import person

SKIP = ("*_at", "instruction")


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class OICFormkitTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        lab = Section.objects.get(name="Laboratory Section")
        self.head = person("fkhead", R.SUPERVISOR, lab)
        self.cand = person("fkcand", R.SUPERVISOR, Section.objects.get(name="Pharmacy Section"))
        self.hradmin = person("fkhradm", R.HR_ADMINISTRATOR)
        self.scope = R.objects.get(employee=self.head, role=R.SUPERVISOR)

    def base(self):
        return {"scope": self.scope.pk, "oic": self.cand.pk, "start_date": self.today,
                "end_date": self.today + timedelta(days=2)}

    def test_approver_page_saves_the_same(self):
        self.client.force_login(self.head.user)
        same_save(self, self.client, reverse("oic_home"), self.base(),
                  lambda: {"oic": R.objects.filter(is_oic=True)}, "oic", skip=SKIP)

    def test_hr_page_saves_the_same(self):
        self.client.force_login(self.hradmin.user)

        def data():
            d = self.base()
            d.update(reason="On emergency leave", reference="OO-TEST-001",
                     instruction=SimpleUploadedFile("memo.pdf", b"%PDF-1.4 test", content_type="application/pdf"))
            return d
        same_save(self, self.client, reverse("oic_hr_home"), data,
                  lambda: {"oic": R.objects.filter(is_oic=True)}, "oic", skip=SKIP)

    @override_settings(FORMKIT_FORMS=("oic",))
    def test_errors_show_in_the_card(self):
        self.client.force_login(self.head.user)
        r = self.client.post(reverse("oic_home"), {**self.base(), "oic": ""})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "fk-embedded")
