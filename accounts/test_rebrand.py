"""Rebrand to Kaagapay (owner work order 2026-12-09, rebrand-1). Made-up people only.

1. No rendered user-facing page or generated file shows "HRMS" or "HRIS" (allow-list: the login page's
   "Formerly BDH HRMS" line, and the signed PMS privacy notice, which stays word for word until it is revised).
2. The name comes from the settings: change them and the pages and printouts follow."""

import re
from datetime import date
from io import BytesIO

from django.test import Client, TestCase, override_settings
from django.urls import URLPattern, URLResolver, get_resolver, reverse

from accounts.models import RoleAssignment as RA
from leave.tests import make_employee

OLD = re.compile(r"\bHRMS\b|\bHRIS\b|Human Resources? Management System|Human Resource Information System")
ALLOWED = ("Formerly BDH HRMS",)
# Pages left out of the scan on purpose: the signed PMS privacy notice (word for word until revised; owner
# decision pending) and pages that only redirect or need POST.
SKIP_NAMES = {"logout", "set_theme", "help_privacy_pms"}


def strip_allowed(text):
    for ok in ALLOWED:
        text = text.replace(ok, "")
    return text


def visible_html(content):
    html = content.decode("utf-8", "ignore")
    html = re.sub(r"<!--.*?-->", "", html, flags=re.S)
    html = re.sub(r"<script.*?</script>", "", html, flags=re.S)  # scripts carry URL paths (/hris/...)
    html = re.sub(r"<style.*?</style>", "", html, flags=re.S)  # CSS comments are not shown
    html = re.sub(r'(href|src|action|hx-get|hx-post|data-[\w-]+)="[^"]*"', "", html)
    return strip_allowed(html)


def no_arg_names(resolver=None, prefix=""):
    resolver = resolver or get_resolver()
    for p in resolver.url_patterns:
        if isinstance(p, URLResolver):
            ns = f"{prefix}{p.namespace}:" if p.namespace else prefix
            yield from no_arg_names(p, ns)
        elif isinstance(p, URLPattern) and p.name and not p.pattern.converters and "(?P<" not in str(p.pattern):
            yield prefix + p.name


def workbook_text(data):
    import openpyxl

    wb = openpyxl.load_workbook(BytesIO(data))
    return " ".join(str(c.value) for ws in wb for row in ws.iter_rows() for c in row if c.value is not None)


class NoOldNameTests(TestCase):
    def setUp(self):
        self.admin = make_employee("rbadmin", "RB-0001", role=RA.HR_ADMINISTRATOR)
        for role in (RA.HR_PROCESSOR, RA.ADMINISTRATIVE_OFFICER, RA.SYSTEM_ADMINISTRATOR):
            RA.objects.create(employee=self.admin, role=role)
        self.staff = make_employee("rbstaff", "RB-0002")

    def assertClean(self, text, where):
        found = OLD.findall(strip_allowed(text))
        self.assertFalse(found, f"{where} still shows {sorted(set(found))}")
        self.assertNotIn("{#", text, f"{where} shows a template comment as text")

    def test_login_and_public_pages(self):
        c = Client()
        for name in ("login", "help_it_support"):
            r = c.get(reverse(name))
            self.assertEqual(r.status_code, 200)
            self.assertClean(visible_html(r.content), name)

    def test_every_page_without_parameters(self):
        """Every GET page that needs no id, opened by an HR Administrator / HR Processor / AO and by an
        ordinary employee; only HTML pages that open (200) are read."""
        seen = 0
        for who in (self.admin, self.staff):
            c = Client()
            c.force_login(who.user)
            for name in sorted(set(no_arg_names())):
                if name.split(":")[-1] in SKIP_NAMES or name.startswith("admin:"):
                    continue
                try:
                    url = reverse(name)
                except Exception:
                    continue
                r = c.get(url)
                if r.status_code != 200 or "text/html" not in r.get("Content-Type", ""):
                    continue
                seen += 1
                self.assertClean(visible_html(r.content), f"{name} ({who.user.username})")
        self.assertGreater(seen, 40)

    def test_system_administration_header(self):
        self.admin.user.is_staff = self.admin.user.is_superuser = True
        self.admin.user.save()
        c = Client()
        c.force_login(self.admin.user)
        r = c.get(reverse("admin:index"))
        self.assertContains(r, "Kaagapay - System Administration")
        self.assertClean(visible_html(r.content), "admin:index")

    def test_generated_files(self):
        from dataimport.template import build_template
        from official_requests import travel_order
        from printouts.sheet import FormBuilder

        f = FormBuilder("SAMPLE FORM", "BDH-XXX-00F00")
        f.footer("REF-1")
        text = " ".join(str(c.value) for row in f.finish().active.iter_rows() for c in row if c.value)
        self.assertIn("processed electronically through Kaagapay: BDH Integrated Administrative System", text)
        self.assertClean(text, "01F04 forms footer")

        doc = travel_order.build_document(dict(
            people=[("JUAN A. SAMPLE", "NURSE II")], period="Dec 14, 2026", destination="Sample City",
            purpose="Made-up", transport="Government Vehicle", expenses="PER_DIEM", coh_own=False,
            date=date(2026, 12, 9), reference="OB-000001"))
        footer = " ".join(p.text for s in doc.sections for p in s.footer.paragraphs)
        self.assertIn("Kaagapay: BDH Integrated Administrative System | OB-000001 | printed", footer)
        self.assertClean(footer, "Travel Order footer")

        buf = BytesIO()
        build_template().save(buf)
        self.assertClean(workbook_text(buf.getvalue()), "Data Import template")

    def test_reports_and_downloads(self):
        c = Client()
        c.force_login(self.admin.user)
        r = c.get(reverse("attendance:approved_corrections"), {"format": "xlsx"})
        self.assertEqual(r.status_code, 200)
        self.assertIn('filename="Kaagapay_Approved_Attendance_Corrections_', r["Content-Disposition"])


@override_settings(SYSTEM_SHORT_NAME="Samplename", SYSTEM_DESCRIPTOR="Sample Descriptor Line",
                   SYSTEM_NAME="Samplename: Sample Descriptor Line", SHOW_FORMER_NAME=False, HRIS_VERSION="9.9.9")
class NameFromSettingsTests(TestCase):
    def test_login_page_follows_the_settings(self):
        r = Client().get(reverse("login"))
        self.assertContains(r, "<title>Sign in | Samplename: Sample Descriptor Line</title>", html=False)
        self.assertContains(r, '<h1 class="lp-name">SAMPLENAME</h1>')
        self.assertContains(r, '<p class="lp-descriptor">Sample Descriptor Line</p>')
        self.assertContains(r, "<strong>SAMPLENAME:</strong> Sample Descriptor Line")
        self.assertContains(r, "Version 9.9.9")
        self.assertNotContains(r, "Formerly")
        self.assertNotContains(r, "Kaagapay")
        self.assertNotContains(r, "KAAGAPAY")

    def test_pages_and_a_printout_follow_the_settings(self):
        from printouts.sheet import FormBuilder

        e = make_employee("rbname", "RB-0003")
        c = Client()
        c.force_login(e.user)
        r = c.get(reverse("homepage:home"))
        self.assertContains(r, "| Samplename</title>")
        self.assertContains(r, 'class="brand-text">Samplename<small>Sample Descriptor Line</small>')
        self.assertContains(r, "Samplename v9.9.9")
        f = FormBuilder("SAMPLE FORM", "BDH-XXX-00F00")
        f.footer("REF-1")
        text = " ".join(str(c.value) for row in f.finish().active.iter_rows() for c in row if c.value)
        self.assertIn("processed electronically through Samplename: Sample Descriptor Line", text)


class FormerNameLineTests(TestCase):
    """D2 (owner 2026-12-09): shown up to and including Dec 31, 2026; gone from Jan 1, 2027 by itself."""

    def login_on(self, day):
        from datetime import date
        from unittest import mock

        with mock.patch("django.utils.timezone.localdate", return_value=date.fromisoformat(day)):
            return Client().get(reverse("login"))

    def test_shown_on_dec_31_2026_and_gone_on_jan_1_2027(self):
        self.assertContains(self.login_on("2026-12-31"), '<p class="lp-former">Formerly BDH HRMS</p>')
        self.assertNotContains(self.login_on("2027-01-01"), "Formerly")

    def test_switch_and_date_setting(self):
        with override_settings(SHOW_FORMER_NAME=False):
            self.assertNotContains(self.login_on("2026-12-15"), "Formerly")
        with override_settings(SHOW_FORMER_NAME_UNTIL="2027-01-15"):
            self.assertContains(self.login_on("2027-01-10"), "Formerly BDH HRMS")


class RememberMeTests(TestCase):
    """Remember me never keeps a person signed in longer than the session timeout (SESSION_COOKIE_AGE)."""

    def setUp(self):
        self.e = make_employee("rbremember", "RB-0009")

    def test_unticked_ends_with_the_browser(self):
        c = Client()
        c.post(reverse("login"), {"username": "rbremember", "password": "testpass123"})
        self.assertTrue(c.session.get_expire_at_browser_close())

    def test_ticked_is_capped_by_the_timeout(self):
        with override_settings(SESSION_COOKIE_AGE=8 * 3600):
            c = Client()
            c.post(reverse("login"), {"username": "rbremember", "password": "testpass123", "remember_me": "on"})
            self.assertEqual(c.session.get_expiry_age(), 8 * 3600)

    def test_wrong_password_fails(self):
        r = Client().post(reverse("login"), {"username": "rbremember", "password": "not-the-password"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Invalid Employee ID / username or password.")
