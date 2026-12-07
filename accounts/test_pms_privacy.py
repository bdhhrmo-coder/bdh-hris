"""PMS Privacy Notice on screen (owner decisions 2026-12-07: 1 = B text page with the approval history, 2 = A the
COH's approval date, Dec 4, 2026, is the effective date). Placeholder contacts and names only; the real ones live in
the server .env."""

from pathlib import Path

from django.conf import settings
from django.test import TestCase, override_settings
from django.urls import reverse

CONTACTS = {"dpo_name": "Test Officer", "dpo_email": "dpo@example.test", "dpo_phone": "0900 000 0000",
            "ictu_email": "", "hr_email": "", "hr_phone": ""}


@override_settings(HELP_CONTACTS=CONTACTS)
class PmsPrivacyNoticeTests(TestCase):
    def test_public_page_with_contacts_effective_date_and_history(self):
        html = self.client.get(reverse("help_privacy_pms")).content.decode()
        for text in ("Performance Management System", "Sec. 12(c)", "Contest this result",
                     'href="mailto:dpo@example.test"', 'href="tel:09000000000"',
                     "Effective date:</strong> December 4, 2026",
                     "Prepared", "HRMO Designate", "December 2, 2026",
                     "Accepted", "Test Officer, Data Protection Officer", "December 3, 2026",
                     "Approved", "Chief of Hospital", "Until the DPO sets the periods above"):
            self.assertIn(text, html)
        self.assertNotIn("[to be confirmed]", html)

    @override_settings(HELP_CONTACTS={})
    def test_blank_contacts_say_to_be_confirmed(self):
        self.assertContains(self.client.get(reverse("help_privacy_pms")), "[to be confirmed]")

    def test_linked_from_the_help_pages(self):
        self.assertContains(self.client.get(reverse("help_it_support")), reverse("help_privacy_pms"))
        self.assertContains(self.client.get(reverse("help_it_support")), 'href="tel:09000000000"')

    def test_no_real_contact_or_name_in_the_files(self):
        base = Path(settings.BASE_DIR)
        for rel in ("templates/registration/_pms_privacy_body.html", "templates/registration/help_privacy_pms.html"):
            text = (base / rel).read_text()
            self.assertNotRegex(text, r"[\w.+-]+@[\w-]+\.[\w.]+", rel)
            self.assertNotRegex(text, r"\b09\d{2}[- ]?\d{3}[- ]?\d{4}\b", rel)
