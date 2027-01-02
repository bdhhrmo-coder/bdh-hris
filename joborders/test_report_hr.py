"""fix-r5 item 2 (owner decisions 2-1 = A, 2-2 = A, 2026-12-17): the HR Administrator gets the Job Order
report, all offices, with the sensitive IT services left out of every row, count and chart; the report is
also a card under Reports for everyone who may open it. Made-up people and data only."""

from io import BytesIO

import openpyxl
from django.test import TestCase, override_settings
from django.urls import reverse

from . import access, report
from .test_report import ReportTests


@override_settings(JOB_ORDER_START_DATE=None)
class HrAdminReportTests(TestCase):
    setUp = ReportTests.setUp

    def test_scope_all_offices_without_sensitive_it(self):
        c = self.c
        scope = access.report_scope(c.hradmin)
        self.assertEqual(scope, {"all_offices": True})
        d = report.build(report.MONTH, 2026, 12, scope, viewer=c.hradmin)
        ao = report.build(report.MONTH, 2026, 12, "all", viewer=c.ao)
        self.assertEqual(d["total"], ao["total"] - 1)  # the password reset is not counted
        self.assertEqual(d["scope_text"], "All offices")
        self.assertNotIn(self.it.reference, [j.reference for j in d["filed"]])
        services = " ".join(name for name, _ in d["by_service"])
        self.assertNotIn("Password", services)
        self.assertNotIn("User Account", services)
        for key in ("by_office", "by_type", "by_service", "by_priority"):
            self.assertEqual(sum(row[1] for row in d[key]), d["total"], key)

    def test_page_excel_and_menu(self):
        c = self.c
        self.client.force_login(c.hradmin.user)
        url = reverse("joborders:report") + "?kind=month&year=2026&n=12"
        page = self.client.get(url)
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, "Password")
        self.assertNotContains(page, self.it.reference)
        xl = self.client.get(url + "&format=xlsx")
        wb = openpyxl.load_workbook(BytesIO(xl.content))
        text = " ".join(str(v) for ws in wb for row in ws.iter_rows(values_only=True) for v in row if v)
        self.assertNotIn("Password", text)
        self.assertNotIn(self.it.reference, text)
        for key in ("services", "reports"):
            cards = self.client.get(reverse("menu_group", args=[key]))
            self.assertContains(cards, reverse("joborders:report"))

    def test_others_unchanged(self):
        c = self.c
        self.assertEqual(access.report_scope(c.ao), "all")
        self.assertIsNone(access.report_scope(c.nurse))
        self.client.force_login(c.nurse.user)
        self.assertEqual(self.client.get(reverse("joborders:report")).status_code, 403)
        resp = self.client.get(reverse("menu_group", args=["reports"]))
        if resp.status_code == 200:
            self.assertNotContains(resp, reverse("joborders:report"))
