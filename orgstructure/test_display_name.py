"""Part 1a (owner decision 2026-11-29): the system shows as "BDH HRMS" and the
HR section as "HR". Display only: stored names, routing and the Data Import
are unchanged. Made-up data only."""

from pathlib import Path

from django.conf import settings
from django.test import TestCase, override_settings
from django.urls import reverse

from orgstructure.models import Section, Unit

HR_NAME = "Human Resources Management Section"


class SectionLabelTests(TestCase):
    def test_hr_section_has_code_and_shows_as_hr(self):
        hr = Section.objects.get(name=HR_NAME)
        self.assertEqual(hr.code, "HRM")            # set by migration 0003
        self.assertEqual(hr.name, HR_NAME)          # stored name unchanged
        self.assertEqual(hr.display_name, "HR")
        self.assertEqual(str(hr), "HR")

    def test_other_sections_unchanged(self):
        lab = Section.objects.get(name="Laboratory Section")
        self.assertEqual(str(lab), "Laboratory Section")
        er = Unit.objects.get(section__name="Nursing Service Section", name="ER")
        self.assertEqual(str(er), "Nursing Service Section — ER")

    @override_settings(SECTION_DISPLAY_LABELS={})
    def test_label_comes_from_settings(self):
        self.assertEqual(str(Section.objects.get(name=HR_NAME)), HR_NAME)

    def test_lookup_by_stored_name_still_works(self):
        # The Data Import and the Performance seed find sections by stored name.
        self.assertTrue(Section.objects.filter(name=HR_NAME).exists())
        self.assertFalse(Section.objects.filter(name="HR").exists())


class RenameTests(TestCase):
    def test_login_page_shows_hrms(self):
        page = self.client.get(reverse("login"))
        self.assertContains(page, "Kaagapay")  # rebrand-1 (2026-12-09)
        self.assertContains(page, "BDH Integrated Administrative System")
        self.assertNotContains(page, "HRIS")

    def test_no_template_says_hris(self):
        base = Path(settings.BASE_DIR)
        offenders = [str(p.relative_to(base)) for p in base.rglob("*.html")
                     if ".git" not in p.parts and "staticfiles" not in p.parts and "HRIS" in p.read_text()]
        self.assertEqual(offenders, [])

    def test_admin_header_says_hrms(self):
        from django.contrib import admin
        self.assertIn("Kaagapay", admin.site.site_header)
