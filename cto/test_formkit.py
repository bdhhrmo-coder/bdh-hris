"""CTO application on formkit (Part B, owner approval 2026-12-13): the one-column page posts the same
fields and saves exactly what the old page saved. Made-up data only."""

from datetime import date

from django.test import Client, TestCase, override_settings
from django.urls import reverse

from accounts.models import RoleAssignment
from formkit.testing import same_save

from .claims import credit_lines
from .models import CTOCreditAllocation, CTOUsageApplication, CTOUsageApplicationAction
from .tests import Org, approve_all, approved_ot, filed_claim, on


class CTOApplyFormkitTests(TestCase):
    def setUp(self):
        self.org = Org()
        self.emp = self.org.lab_staff
        RoleAssignment.objects.create(employee=self.org.lab_sup, role=RoleAssignment.SUPERVISOR)
        ot = approved_ot(self.org, self.emp, date(2026, 8, 3), hours="16", today=date(2026, 8, 3))
        claim = filed_claim(self.org, self.emp, [(ot, "16", None, None)], date(2026, 8, 3))
        with on(date(2026, 8, 10)):
            approve_all(claim, on_approved=credit_lines)
        self.client = Client()
        self.client.force_login(self.emp.user)

    def test_new_page_saves_what_the_old_page_saved(self):
        data = {"start_date": "2026-11-10", "end_date": "2026-11-11", "number_of_days": "1.5", "reason": "Family matter"}
        with on(date(2026, 11, 2)):
            saved = same_save(self, self.client, reverse("cto:cto_apply"), data, lambda: {
                "application": CTOUsageApplication.objects.all(),
                "held credit": CTOCreditAllocation.objects.all(),
                "log": CTOUsageApplicationAction.objects.all(),
            }, "cto", skip=("application", "usage_application", "acted_at"))
        self.assertEqual(len(saved["application"]), 1)

    @override_settings(FORMKIT_FORMS=("cto",))
    def test_layout_and_errors(self):
        with on(date(2026, 11, 2)):
            page = self.client.get(reverse("cto:cto_apply")).content.decode()
            self.assertIn("formkitSingle", page)
            self.assertIn("Available CTO balance", page)
            self.assertIn("COH approves", page)
            self.assertNotIn("fk-nav", page)          # one column: no section list, no completion figure
            r = self.client.post(reverse("cto:cto_apply"), {"start_date": "2026-11-11", "end_date": "2026-11-10",
                                                             "number_of_days": "0.3", "reason": ""})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "correction. Nothing was submitted.")
        self.assertContains(r, "End date cannot be before the start date.")
        self.assertContains(r, 'href="#id_end_date"')
        self.assertFalse(CTOUsageApplication.objects.exists())

    @override_settings(FORMKIT_FORMS=())
    def test_switch_off_keeps_the_old_page(self):
        with on(date(2026, 11, 2)):
            page = self.client.get(reverse("cto:cto_apply")).content.decode()
        self.assertNotIn("formkitSingle", page)
        self.assertIn("Apply for CTO", page)


class CTOClaimStartFormkitTests(TestCase):
    """The claim start pages (key "cto_claim") create the same DRAFT claim as before."""

    def setUp(self):
        from .models import CTOClaim
        self.CTOClaim = CTOClaim
        self.org = Org()
        self.client = Client()

    def test_new_claim_saves_what_the_old_page_saved(self):
        self.client.force_login(self.org.lab_staff.user)
        same_save(self, self.client, reverse("cto:claim_new"), {"duty_type": self.CTOClaim.DUTY_REGULAR},
                  lambda: {"claim": self.CTOClaim.objects.filter(is_opening=False)}, "cto_claim", skip=("filed_at",))

    def test_exception_claim_saves_what_the_old_page_saved(self):
        self.client.force_login(self.org.hr_admin.user)
        data = {"employee": self.org.lab_staff.pk, "duty_type": self.CTOClaim.DUTY_REGULAR,
                "exception_reason": "Paper OT form approved before go-live"}
        same_save(self, self.client, reverse("cto:exception_claim_new"), data,
                  lambda: {"claim": self.CTOClaim.objects.filter(is_opening=False)}, "cto_claim", skip=("filed_at",))

    @override_settings(FORMKIT_FORMS=("cto_claim",))
    def test_exception_layout_and_errors(self):
        self.client.force_login(self.org.hr_admin.user)
        r = self.client.post(reverse("cto:exception_claim_new"), {"duty_type": self.CTOClaim.DUTY_REGULAR})
        self.assertContains(r, "formkitSingle")
        self.assertContains(r, "Correction of a rejected carry-over (optional)")
        self.assertContains(r, 'href="#id_employee"')
        self.assertFalse(self.CTOClaim.objects.filter(is_opening=False).exists())
