"""Vehicles step veh-3: report, calendar entries, trip slip. Made-up data only."""

from datetime import timedelta
from io import BytesIO
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from activities import feeds

from . import report, services
from .models import VehicleDowntime, VehicleRequest as V
from .test_ambulance import ACast, amb_data
from .tests import at, errand, linked, standalone


@override_settings(VEHICLES_START_DATE=None)
class ReportTests(TestCase):
    def setUp(self):
        self.c = c = ACast()
        today = timezone.localdate()
        self.day = today - timedelta(days=1) if today.day > 1 else today
        self.month = self.day.month
        self.a = self._service(9, 1060)
        self.b = self._service(13, 1020, incident=V.CRASH)
        cancelled = standalone(c, c.labhead, self.day, h=15)
        services.cancel(cancelled, c.labhead, c.labhead.user, "No longer needed")
        services.record_ambulance(c.nurse, c.nurse.user, amb_data(c, c.er, self.day))
        services.record_ambulance(c.nurse, c.nurse.user, amb_data(c, c.er, self.day, available=False))

    def _service(self, h, odo_in, incident=V.NONE):
        c = self.c
        vr = standalone(c, c.labhead, self.day, h=h, hours=2)
        services.approve(vr, c.ao, c.ao.user)
        services.assign(vr, c.disp, c.disp.user, c.van, c.drv, override_reason="Test")
        services.depart(vr, c.drv, c.drv.user, at(self.day, h), 1000)
        data = {"actual_back": at(self.day, h + 2), "odometer_in": odo_in, "incident": incident}
        if incident != V.NONE:
            data.update(incident_text="Made-up scrape", incident_ref="IR-9")
        services.complete(vr, c.drv, c.drv.user, data)
        return vr

    def _build(self):
        return report.build(report.MONTH, self.day.year, self.month)

    def test_figures(self):
        d = self._build()
        self.assertEqual((d["total"], d["service_total"], d["amb_total"]), (5, 3, 2))
        self.assertEqual((d["done"], d["km"], d["incidents"]), (3, 140, 1))  # 60 + 20 + 60 (ambulance)
        self.assertEqual((d["svc"]["completed"], d["svc"]["stopped"], d["amb_done"], d["amb_na"]), (2, 1, 1, 1))
        self.assertEqual(d["per100"], "33.3")
        self.assertEqual(d["per10k"], "71.4")
        self.assertEqual(d["resp_median"], "15 min")
        self.assertEqual(d["duration_avg"], "2 h")
        van = next(r for r in d["by_vehicle"] if r["name"] == "Van 1")
        self.assertEqual((van["trips"], van["km"], van["days_used"], van["incidents"]), (2, 80, 1, 1))
        self.assertEqual(sum(c for _, c in d["by_office"]), d["service_total"])
        self.assertEqual(sum(c for _, c in d["amb_purpose"]), d["amb_total"])
        self.assertEqual(sum(c for _, c in d["amb_handling"]), d["amb_na"])

    def test_management_figures(self):
        d = self._build()
        self.assertEqual(d["fulfil"], {"completed": 3, "open": 0, "not_served": 1, "stopped": 1})
        self.assertEqual(d["backup"], 1)  # the not-available call was covered by MDRRMO
        self.assertEqual(d["avg_km"], round(140 / 3, 1))
        fl = d["fleet"]
        self.assertEqual(fl["oos"], 0)
        self.assertEqual(fl["uptime"], 100)
        self.assertEqual(fl["in_service"], sum(r["in_service"] for r in d["by_vehicle"]))
        self.assertEqual(fl["days_out"], sum(r["days_used"] for r in d["by_vehicle"]))
        van = next(r for r in d["by_vehicle"] if r["name"] == "Van 1")
        self.assertEqual(van["avg_km"], 40.0)
        pick = next(r for r in d["by_vehicle"] if r["name"] == "Pick-up 1")
        self.assertEqual((pick["trips"], pick["avg_km"], pick["use"]), (0, None, 0))

    def test_open_trip_counts_as_open_not_completed(self):
        c = self.c
        vr = standalone(c, c.labhead, self.day, h=16)
        services.approve(vr, c.ao, c.ao.user)
        services.assign(vr, c.disp, c.disp.user, c.pickup, c.drv2)
        services.depart(vr, c.drv2, c.drv2.user, at(self.day, 16), 500)
        d = self._build()
        self.assertEqual((d["fulfil"]["open"], d["fulfil"]["completed"], d["km"]), (1, 3, 140))
        self.assertEqual(sum(d["fulfil"].values()), d["total"])

    def test_total_matches_the_trip_list(self):
        self.client.force_login(self.c.ao.user)
        r = self.client.get(reverse("vehicles:trips"), {"month": f"{self.day:%Y-%m}"})
        self.assertEqual(len(r.context["rows"]), self._build()["total"])

    def test_uptime_counts_out_of_service_days(self):
        c = self.c
        VehicleDowntime.objects.create(vehicle=c.pickup, start_date=self.day, end_date=self.day, reason="Tyres",
                                       created_by=c.hradmin.user)
        d = self._build()
        pick = next(r for r in d["by_vehicle"] if r["name"] == "Pick-up 1")
        self.assertEqual(pick["in_service"], pick["counted"] - 1)
        self.assertLess(pick["uptime"], 100)

    def test_whole_period_out_of_service(self):
        c = self.c
        start = self.day.replace(day=1)
        VehicleDowntime.objects.create(vehicle=c.pickup, start_date=start - timedelta(days=5), end_date=None,
                                       reason="Engine", created_by=c.hradmin.user)
        d = self._build()
        pick = next(r for r in d["by_vehicle"] if r["name"] == "Pick-up 1")
        self.assertEqual((pick["in_service"], pick["uptime"], pick["use"]), (0, 0, None))  # no division by zero
        self.assertEqual(d["fleet"]["oos"], pick["counted"])
        self.assertLess(d["fleet"]["uptime"], 100)

    def test_who_sees_it(self):
        url = reverse("vehicles:report")
        self.client.force_login(self.c.labstaff.user)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.c.ao.user)
        r = self.client.get(url, {"kind": "month", "year": self.day.year, "n": self.month})
        self.assertContains(r, "Vehicle Report")
        self.assertContains(r, "Ambulance trips by purpose")
        self.assertNotContains(r, self.c.drv.surname)  # no driver names

    def test_excel_has_report_and_trip_sheets_without_names(self):
        resp = report.export(self._build(), "xlsx")
        wb = load_workbook(BytesIO(resp.content))
        self.assertEqual(wb.sheetnames, ["Report", "Trips"])
        self.assertEqual(wb["Trips"].cell(row=8, column=1).value, "Total trips")
        self.assertEqual(wb["Trips"].cell(row=8, column=2).value, 5)
        text = " ".join(str(c.value) for ws in wb for row in ws.iter_rows() for c in row if c.value is not None)
        for person in (self.c.drv, self.c.labhead, self.c.nurse):
            self.assertNotIn(person.surname, text)
        self.assertIn("Vehicle_Report", resp["Content-Disposition"])

    def test_pdf_converter_down(self):
        self.client.force_login(self.c.ao.user)
        with mock.patch("leave.pdf_convert.workbook_to_pdf", side_effect=RuntimeError("down")):
            r = self.client.get(reverse("vehicles:report"), {"format": "pdf"}, follow=True)
        self.assertContains(r, "The Excel file still works")

    def test_quarter_and_year(self):
        q = report.build(report.QUARTER, self.day.year, (self.month - 1) // 3 + 1)
        y = report.build(report.YEAR, self.day.year, 1)
        self.assertEqual(q["total"], 5)
        self.assertEqual(y["total"], 5)


@override_settings(VEHICLES_START_DATE=None)
class EmptyReportTests(TestCase):
    def test_no_trips_no_km_no_days(self):
        c = ACast()
        future = timezone.localdate().year + 1
        d = report.build(report.MONTH, future, 1)  # a month not yet reached: no days counted
        self.assertEqual((d["total"], d["done"], d["km"], d["days_counted"]), (0, 0, 0, 0))
        self.assertEqual((d["per100"], d["per10k"], d["avg_km"], d["after_share"]), ("-", "-", None, None))
        self.assertEqual((d["fleet"]["uptime"], d["fleet"]["use"]), (None, None))
        report.export(d, "xlsx")  # builds without dividing by zero
        self.client.force_login(c.ao.user)
        r = self.client.get(reverse("vehicles:report"), {"kind": "month", "year": future, "n": 1})
        self.assertContains(r, "No trips in this period")

    def test_htmx_refresh_keeps_exports_on_the_chosen_period(self):
        c = ACast()
        self.client.force_login(c.ao.user)
        y = timezone.localdate().year
        r = self.client.get(reverse("vehicles:report"), {"kind": "quarter", "year": y, "n": 2},
                            HTTP_HX_REQUEST="true")
        self.assertContains(r, 'id="veh-report"')
        self.assertContains(r, f"?kind=quarter&year={y}&n=2&format=xlsx")
        self.assertNotContains(r, "page-watermark")


@override_settings(VEHICLES_START_DATE=None)
class SlipAndCalendarTests(TestCase):
    def setUp(self):
        self.c = ACast()
        self.day = timezone.localdate() + timedelta(days=4)

    def test_slip_once_assigned_for_those_who_may_open_the_trip(self):
        c = self.c
        vr = standalone(c, c.labhead, self.day)
        url = reverse("vehicles:slip", args=[vr.pk])
        self.client.force_login(c.labhead.user)
        self.assertEqual(self.client.get(url).status_code, 404)  # not yet approved
        services.approve(vr, c.ao, c.ao.user)
        services.assign(vr, c.disp, c.disp.user, c.van, c.drv)
        r = self.client.get(url)  # fix-r5 item 7: the slip is now the F06 PDF (more in test_f06)
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertIn(vr.reference, r["Content-Disposition"])
        self.assertContains(self.client.get(reverse("vehicles:detail", args=[vr.pk])), "Print trip slip")
        self.client.force_login(c.nurse.user)  # not on the trip, not a supervisor of the requester
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_calendar_names_the_vehicle_and_shows_standalone_trips_to_trip_list_people_only(self):
        c = self.c
        trip = errand(c.labstaff, self.day)
        vr = linked(c, trip, self.day)
        services.assign(vr, c.disp, c.disp.user, c.van, c.drv)
        own = feeds.trips(c.labstaff, self.day, self.day)
        self.assertEqual(len(own), 1)
        self.assertIn("(Van 1)", own[0]["title"])

        alone = standalone(c, c.labhead, self.day, h=13)
        services.approve(alone, c.ao, c.ao.user)
        services.assign(alone, c.disp, c.disp.user, c.pickup, c.drv2)
        titles = [e["title"] for e in feeds.trips(c.ao, self.day, self.day)]
        self.assertIn("Vehicle trip: Made-up warehouse", titles)
        self.assertNotIn("Vehicle trip: Made-up warehouse", [e["title"] for e in feeds.trips(c.labstaff, self.day,
                                                                                             self.day)])

    def test_ambulance_trips_never_on_the_calendar(self):
        c = self.c
        past = timezone.localdate() - timedelta(days=1)
        services.record_ambulance(c.nurse, c.nurse.user, amb_data(c, c.er, past))
        self.assertFalse([e for e in feeds.trips(c.ao, past, past) if "Vehicle trip" in e["title"]])
