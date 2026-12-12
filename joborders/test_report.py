"""Job Order report (owner decisions 2026-12-09): one set of figures for screen, PDF and Excel; month,
quarter and year; scope narrowed to what the reader may open; no names. Made-up people and data only."""

from datetime import date, datetime
from io import BytesIO
from unittest import mock

import openpyxl
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from . import access, report, services
from .models import PriorityTarget as P
from .testutil import Cast, service

MANILA = timezone.get_fixed_timezone(480)
CLOCK = [datetime(2026, 12, 1, 8, 0, tzinfo=MANILA)]


def at(d, h, mi=0, month=12):
    CLOCK[0] = datetime(2026, month, d, h, mi, tzinfo=MANILA)


class ReportTests(TestCase):
    def setUp(self):
        self.patch = mock.patch("django.utils.timezone.now", lambda: CLOCK[0])
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.c = c = Cast()
        S = services

        def job(who, svc, pr, unit=None, **kw):
            return S.file_job(who, who.user, dict(section=who.sections.first(), unit=unit, service_type=svc,
                                                   priority=pr, location="Room 1", details="Made-up.", **kw))

        # Laboratory: a GSU repair, closed on time
        at(1, 9)
        j = job(c.labstaff, service("Electrical", "REPAIR"), P.HIGH)
        S.endorse(j, c.labhead, c.labhead.user)
        S.approve(j, c.ao, c.ao.user)
        S.assign(j, c.gsuhead, c.gsuhead.user, c.tech)
        S.start(j, c.tech, c.tech.user)
        at(1, 15)
        S.mark_done(j, c.tech, c.tech.user, "Made-up fix.")
        S.confirm(j, c.labstaff, c.labstaff.user)
        # Laboratory: a sensitive IT job (password reset), done not confirmed
        at(2, 9)
        self.it = j = job(c.labstaff, service("User Account/Password Reset"), P.HIGH)
        S.endorse(j, c.labhead, c.labhead.user)
        S.approve(j, c.ao, c.ao.user)
        S.assign(j, c.ictu, c.ictu.user, c.ictu)
        S.start(j, c.ictu, c.ictu.user)
        S.mark_done(j, c.ictu, c.ictu.user, "Made-up reset.")
        # ER: emergency reclassified by the AO, then approved
        at(3, 10)
        j = job(c.nurse, service("Plumbing", "REPAIR"), P.EMERGENCY, unit=c.er, call_received_at=CLOCK[0])
        S.change_priority(j, c.ao, c.ao.user, P.MEDIUM, "Not an emergency (made-up).")
        S.approve(j, c.ao, c.ao.user)
        # ER: still waiting for the unit head (filed in November, outside a December month report)
        at(20, 9, month=11)
        job(c.nurse, service("General", "INSTALLATION"), P.LOW, unit=c.er)
        at(10, 9)

    def test_totals_reconcile_and_reclassified_counted_once(self):
        d = report.build(report.MONTH, 2026, 12, "all", viewer=self.c.ao)
        self.assertEqual(d["total"], 3)
        for key in ("by_office", "by_type", "by_service", "by_priority"):
            self.assertEqual(sum(row[1] for row in d[key]), d["total"], key)
        self.assertEqual(dict(d["by_priority"])["Emergency, reclassified"], 1)
        self.assertEqual(dict(d["by_priority"])["Emergency"], 0)
        st = d["status"]
        self.assertEqual(st["closed"] + st["done"] + st["open"] + st["stopped"], d["total"])
        self.assertEqual(d["pm"]["text"], "No preventive maintenance scheduled")

    def test_quarter_and_year_include_november(self):
        self.assertEqual(report.build(report.QUARTER, 2026, 4, "all", viewer=self.c.ao)["total"], 4)
        self.assertEqual(report.build(report.YEAR, 2026, 1, "all", viewer=self.c.ao)["total"], 4)
        self.assertEqual(report.period(report.QUARTER, 2026, 4)[2],
                         "Quarterly report, Q4 2026 (October to December)")

    def test_scope_narrowed_to_what_the_reader_may_open(self):
        c = self.c
        gsu = report.build(report.MONTH, 2026, 12, access.report_scope(c.gsuhead), viewer=c.gsuhead)
        self.assertNotIn(self.it.reference, [j.reference for j in gsu["filed"]])  # no IT job for the GSU head
        ictu = report.build(report.MONTH, 2026, 12, access.report_scope(c.ictu), viewer=c.ictu)
        self.assertEqual([j.reference for j in ictu["filed"]], [self.it.reference])
        lab = report.build(report.MONTH, 2026, 12, access.report_scope(c.labhead), viewer=c.labhead)
        self.assertEqual(lab["total"], 2)
        self.assertEqual(lab["scope_text"], "Job orders of Laboratory Section")

    def test_excel_has_report_and_data_sheets_without_names(self):
        self.client.force_login(self.c.ao.user)
        r = self.client.get(reverse("joborders:report"), {"kind": "month", "year": 2026, "n": 12, "format": "xlsx"})
        self.assertEqual(r.status_code, 200)
        wb = openpyxl.load_workbook(BytesIO(r.content))
        self.assertEqual(wb.sheetnames, ["Report", "Job orders"])
        ds = wb["Job orders"]
        self.assertEqual(ds.freeze_panes, "A2")
        self.assertTrue(ds.auto_filter.ref.startswith("A1:"))
        self.assertEqual(len(wb["Report"]._charts), 3)
        text = " ".join(str(c.value) for ws in wb for row in ws.iter_rows() for c in row if c.value)
        for person in (self.c.labstaff, self.c.nurse, self.c.tech, self.c.ictu):
            self.assertNotIn(person.surname, text)
        self.assertIn("Source:", text)
        self.assertIn("Kaagapay: BDH Integrated Administrative System", text)
        self.assertNotIn("HRMS", text)
        self.assertIn("Prepared by", text)
        self.assertIn("does not certify compliance with any law", text)

    def test_pdf_holds_the_report_sheet_only(self):
        seen = {}

        def fake(wb, label):
            seen["sheets"] = wb.sheetnames
            return b"%PDF-1.4"
        self.client.force_login(self.c.ao.user)
        with mock.patch("leave.pdf_convert.workbook_to_pdf", side_effect=fake):
            r = self.client.get(reverse("joborders:report"), {"kind": "year", "year": 2026, "format": "pdf"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(seen["sheets"], ["Report"])
        self.assertIn("2026.pdf", r["Content-Disposition"])

    def test_pdf_converter_down_shows_a_message(self):
        self.client.force_login(self.c.ao.user)
        with mock.patch("leave.pdf_convert.workbook_to_pdf", side_effect=RuntimeError("no converter")):
            r = self.client.get(reverse("joborders:report"), {"format": "pdf"}, follow=True)
        self.assertContains(r, "The PDF could not be made right now")

    def test_screen_page_matches_and_hides_names(self):
        self.client.force_login(self.c.ao.user)
        r = self.client.get(reverse("joborders:report"), {"kind": "month", "year": 2026, "n": 12})
        self.assertContains(r, "Monthly report, December 2026")
        self.assertContains(r, "Are we meeting the time targets?")
        self.assertContains(r, "svg-chart chart-bars-h", count=3)
        self.assertNotContains(r, self.c.labstaff.surname)
        self.assertNotContains(r, self.c.tech.surname)
        self.client.force_login(self.c.labstaff.user)
        self.assertEqual(self.client.get(reverse("joborders:report")).status_code, 403)

    def test_readable_times(self):
        self.assertEqual(report.readable(0.5), "30 min")
        self.assertEqual(report.readable(2.25), "2 h 15 min")
        self.assertEqual(report.readable(26.0), "1 day 2 h")
        self.assertEqual(report.readable(48), "2 days")
