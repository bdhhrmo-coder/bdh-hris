"""Page footer (owner 2026-12-09): copyright left, HRMS version and developer right; on every page, the
login page and the public help pages; never in print. Made-up names only."""

from django.test import TestCase, override_settings
from django.urls import reverse

from leave.tests import make_employee

FOOTER = {"copyright_before": "© 2026", "organization": "Bataraza District Hospital",
          "copyright_after": ". All rights reserved.", "developer": "Sample Developer"}


@override_settings(HRMS_FOOTER=FOOTER, HRIS_VERSION="9.8.7")
class SiteFooterTests(TestCase):
    def test_footer_on_logged_in_pages(self):
        e = make_employee("footer1", "FT-0001")
        self.client.force_login(e.user)
        for name in ("homepage:home", "settings_page", "help_support"):
            r = self.client.get(reverse(name))
            self.assertContains(r, 'class="site-footer"', msg_prefix=name)
            self.assertContains(r, '© 2026 <strong class="sf-org">Bataraza District Hospital</strong>. All rights reserved.')
            self.assertContains(r, "Kaagapay v9.8.7")
            self.assertContains(r, "Developed by</span> <span class=\"sf-dev\">Sample Developer")

    def test_footer_on_login_and_help_pages(self):
        for url in (reverse("login"), reverse("help_it_support")):
            r = self.client.get(url)
            self.assertContains(r, "site-footer-login")
            self.assertContains(r, "Kaagapay v9.8.7")

    def test_default_version_and_hidden_in_print(self):
        import re
        from django.conf import settings
        from pathlib import Path

        self.assertTrue(settings.HRIS_VERSION)
        # the fixed rule (DEPLOYMENT.md 9a): MAJOR.MINOR.PATCH, numbers only
        source = (Path(settings.BASE_DIR) / "bdh_hris" / "settings.py").read_text()
        default = re.search(r'HRIS_VERSION = os.environ.get\("BDH_HRIS_VERSION"\) or "([^"]+)"', source).group(1)
        self.assertRegex(default, r"^\d+\.\d+\.\d+$")
        css = (Path(settings.BASE_DIR) / "static" / "css" / "app.css").read_text()
        self.assertIn("@media print { .site-footer { display: none !important; } }", css)
