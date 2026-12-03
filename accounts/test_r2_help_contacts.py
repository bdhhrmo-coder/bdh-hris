"""Round 2 item 2 (2026-12-03): the IT Support and Privacy Notice page shows the contacts from the server .env
(settings.HELP_CONTACTS). Placeholder values only; the real ones live in .env, never in the code."""

from django.test import TestCase, override_settings

CONTACTS = {"dpo_name": "", "dpo_email": "", "ictu_email": "ictu@example.test", "hr_email": "hr@example.test",
            "hr_phone": "0900 000 0000"}


@override_settings(HELP_CONTACTS=CONTACTS)
class HelpContactTests(TestCase):
    def test_contacts_from_settings(self):
        html = self.client.get("/hris/help/it-support/").content.decode()
        self.assertIn("mailto:ictu@example.test", html)
        self.assertIn("mailto:hr@example.test", html)
        self.assertIn(">0900 000 0000</a>", html)  # shown as typed
        self.assertIn('href="tel:09000000000"', html)
        ictu = html[html.index("ICTU (IT Support)</strong>"):html.index("Human Resource Management Unit (")]
        self.assertNotIn("Phone", ictu)  # ICTU has an email only

    def test_privacy_link_opens_the_same_page(self):
        self.assertContains(self.client.get("/hris/help/privacy/"), "mailto:hr@example.test")
