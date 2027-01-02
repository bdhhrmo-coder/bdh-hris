"""Round 2 item 3 (K-06, owner 2026-12-03): the Performance group in the sidebar, for every role.

Rule: a group shows when the person can open at least one page in it, and the "Go to a page" list holds
exactly the pages of the menu. Performance pages depend only on the role and on the Performance start date
(settings.PERFORMANCE_START_DATE; blank in .env = in use), never on data such as an open rating period.
Made-up data only. Set BDH_HRIS_PRINT_MATRIX=1 to print the role x page matrix."""

import os
from datetime import date, timedelta

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import RoleAssignment as R
from employees.models import Employee
from orgstructure.models import Section, Unit

PM_PAGES = {  # menu label -> url name
    "My Rating Tasks": "performance:tasks", "My Performance Results": "performance:my_results",
    "Development Plans": "performance:plans", "Performance Deductions": "performance:incidents",
    "Performance Monitoring": "performance:monitoring", "Performance Setup": "performance:setup",
    "Performance Reviews and Contests": "performance:reviews", "Performance Report": "performance:report",
}
ALL_STAFF = ["My Rating Tasks", "My Performance Results", "Development Plans", "Performance Deductions"]

# What each role should see when Performance is in use (CLAUDE.md 13C, menu of 2026-11-25).
EXPECTED = {
    "Employee": ALL_STAFF,
    "Supervisor": ALL_STAFF + ["Performance Reviews and Contests"],
    "Unit Head": ALL_STAFF + ["Performance Reviews and Contests"],
    "Chief Nurse": ALL_STAFF + ["Performance Reviews and Contests"],
    "HR Processor": ALL_STAFF + ["Performance Monitoring", "Performance Setup", "Performance Reviews and Contests",
                                 "Performance Report"],
    "HR Administrator": ALL_STAFF + ["Performance Monitoring", "Performance Setup",
                                     "Performance Reviews and Contests", "Performance Report"],
    "AO": ALL_STAFF + ["Performance Reviews and Contests", "Performance Report"],
    "COH": ALL_STAFF + ["Performance Reviews and Contests", "Performance Report"],
    "System Administrator": ALL_STAFF,  # through their own employee record only
    "OIC (unit)": ALL_STAFF + ["Performance Reviews and Contests"],
}
BEFORE_START = {"HR Processor": ["Performance Setup"], "HR Administrator": ["Performance Setup"]}


class PerformanceMenuMatrixTests(TestCase):
    def setUp(self):
        self.nursing = Section.objects.get(name="Nursing Service Section")
        self.lab = Section.objects.get(name="Laboratory Section")
        self.er = Unit.objects.filter(section=self.nursing).first()
        self.people = {}
        for label, role, kw in [
            ("Employee", None, {}),
            ("Supervisor", R.SUPERVISOR, {"section": self.lab}),
            ("Unit Head", R.SUPERVISOR, {"unit": self.er}),
            ("Chief Nurse", R.SUPERVISOR, {"section": self.nursing}),
            ("HR Processor", R.HR_PROCESSOR, {}),
            ("HR Administrator", R.HR_ADMINISTRATOR, {}),
            ("AO", R.ADMINISTRATIVE_OFFICER, {}),
            ("COH", R.CHIEF_OF_HOSPITAL, {}),
            ("System Administrator", R.SYSTEM_ADMINISTRATOR, {}),
            ("OIC (unit)", None, {}),
        ]:
            slug = "r2" + label.lower().replace(" ", "").replace("(", "").replace(")", "")
            user = User.objects.create_user(slug, password="x")
            e = Employee.objects.create(user=user, employee_id=slug.upper(), surname="Made", first_name=label,
                                        date_hired=date(2024, 1, 1), employment_status="REGULAR")
            e.sections.add(self.nursing if label in ("Employee", "OIC (unit)") else self.lab)
            if role:
                R.objects.create(employee=e, role=role, **kw)
            self.people[label] = e
        today = date.today()
        self.people["Employee"].units.add(self.er)
        unit2 = Unit.objects.filter(section=self.nursing).exclude(pk=self.er.pk).first()
        absent = Employee.objects.create(employee_id="R2ABSENT", surname="Made", first_name="Absent head",
                                         date_hired=date(2024, 1, 1), employment_status="REGULAR")
        R.objects.create(employee=absent, role=R.SUPERVISOR, unit=unit2)
        self.people["OIC (unit)"].units.add(unit2)
        R.objects.create(employee=self.people["OIC (unit)"], role=R.SUPERVISOR, unit=unit2, is_oic=True,
                         delegated_by=absent, start_date=today - timedelta(days=1),
                         end_date=today + timedelta(days=5))

    def _menu(self, e):
        self.client.force_login(e.user)
        resp = self.client.get("/hris/home/")
        groups = resp.context["nav_groups"]
        labels = [i["label"] for g in groups for i in g["items"]]
        pm = [lbl for lbl in labels if lbl in PM_PAGES]
        jump = sorted(p["url"] for p in resp.context["nav_pages"])
        menu_urls = sorted(i["url"] for g in groups for i in g["items"])
        return groups, pm, jump, menu_urls

    def test_matrix_in_use(self):
        rows = []
        with override_settings(PERFORMANCE_START_DATE=None):
            for label, e in self.people.items():
                groups, pm, jump, menu_urls = self._menu(e)
                self.assertEqual(sorted(pm), sorted(EXPECTED[label]), label)
                self.assertIn("Performance", [g["label"] for g in groups], label)
                self.assertEqual(jump, menu_urls, f"{label}: Go to a page differs from the menu")
                opens = [lbl for lbl, name in PM_PAGES.items() if self.client.get(reverse(name)).status_code == 200]
                for lbl in pm:  # every page in the menu opens
                    self.assertIn(lbl, opens, f"{label}: {lbl} is in the menu but does not open")
                rows.append((label, pm, opens))
        if os.environ.get("BDH_HRIS_PRINT_MATRIX"):
            for label, pm, opens in rows:
                print(f"\n{label}\n  menu : {pm}\n  opens: {opens}")

    def test_before_start_date(self):
        with override_settings(PERFORMANCE_START_DATE=date.today() + timedelta(days=30)):
            for label, e in self.people.items():
                groups, pm, jump, menu_urls = self._menu(e)
                self.assertEqual(pm, BEFORE_START.get(label, []), label)
                self.assertEqual("Performance" in [g["label"] for g in groups], label in BEFORE_START, label)
                self.assertEqual(jump, menu_urls, label)


class ReviewsPageAccessTests(PerformanceMenuMatrixTests):
    """Round 2, Decision 3A (2026-12-06): Performance Reviews and Contests opens only for the roles whose menu
    shows it."""

    def test_matrix_in_use(self):  # covered by the parent class
        pass

    def test_before_start_date(self):
        pass

    def test_reviews_page_follows_the_menu(self):
        with override_settings(PERFORMANCE_START_DATE=None):
            for label, e in self.people.items():
                self.client.force_login(e.user)
                code = self.client.get(reverse("performance:reviews")).status_code
                expected = 200 if "Performance Reviews and Contests" in EXPECTED[label] else 403
                self.assertEqual(code, expected, label)
