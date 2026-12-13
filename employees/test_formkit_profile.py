"""My Profile change request with formkit fields (Part B, owner approval 2026-12-13): same fields posted, same
pending requests saved. Made-up data only."""

from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import RoleAssignment
from formkit.testing import same_save

from .models import EmployeeProfileEditRequest
from .tests import make_employee


class ProfileFormkitTests(TestCase):
    def setUp(self):
        self.nurse = make_employee("fknurse", "EMP-FK1", role=RoleAssignment.EMPLOYEE, email="old@example.com")
        self.client.login(username="fknurse", password="testpass123")
        self.url = reverse("employees:my_profile_edit_request")

    def test_saves_what_the_old_page_saved(self):
        data = {"telephone_mobile": "09170000000", "email": "old@example.com", "residential_address": "Purok 1, Sample",
                "permanent_address": "", "civil_status": ""}
        saved = same_save(self, self.client, self.url, data,
                          lambda: {"requests": EmployeeProfileEditRequest.objects.all()}, "profile",
                          skip=("requested_at",))
        self.assertEqual(len(saved["requests"]), 2)

    @override_settings(FORMKIT_FORMS=("profile",))
    def test_page_keeps_its_other_cards(self):
        page = self.client.get(self.url).content.decode()
        for text in ("formkitSingle", "Request a change", "Monthly salary on record", "Recent requests", "formkit.js"):
            self.assertIn(text, page)
        r = self.client.post(self.url, {"email": "not-an-email"})
        self.assertContains(r, "correction. Nothing was submitted.")
        self.assertContains(r, 'href="#id_email"')
