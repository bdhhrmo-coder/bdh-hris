"""Out-on-Pass on formkit (Part B, owner approval 2026-12-13): the one-column page posts the same fields and
saves exactly what the old page saved. Made-up data only."""

from datetime import timedelta

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import RoleAssignment as RA
from formkit.testing import same_save
from orgstructure.models import Section

from .models import OutOnPass as P
from .models import OutOnPassAction
from .test_views import MEDIA, emp, setUpModule, tearDownModule  # noqa: F401  (module switch)


@override_settings(MEDIA_ROOT=MEDIA)
class OutOnPassFormkitTests(TestCase):
    def setUp(self):
        lab = Section.objects.get(name="Laboratory Section")
        self.head = emp("labhead", lab, roles=[RA.SUPERVISOR])
        self.staff = emp("staff", lab)
        self.day = timezone.localdate() + timedelta(days=3)
        self.client.force_login(self.staff.user)

    def data(self, back="11:00"):
        return {"kind": P.ORDINARY, "pass_date": self.day.isoformat(), "time_out": "10:00", "time_in": back,
                "reason_type": P.REASON_GOVT_BANK, "reason": "Bank"}

    def test_new_page_saves_what_the_old_page_saved(self):
        same_save(self, self.client, reverse("outonpass:new"), self.data(),
                  lambda: {"pass": P.objects.all(), "log": OutOnPassAction.objects.all()}, "outonpass",
                  skip=("*_at", "out_on_pass"))

    @override_settings(FORMKIT_FORMS=("outonpass",))
    def test_layout_and_rule_violation(self):
        url = reverse("outonpass:new")
        self.assertContains(self.client.get(url), "formkitSingle")
        r = self.client.post(url, self.data(back="12:30"))  # longer than 2 hours: refused with the reason
        self.assertEqual(r.status_code, 200)
        self.assertFalse(P.objects.exists())
