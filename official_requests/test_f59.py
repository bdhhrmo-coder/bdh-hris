"""F59 printout for a Local Official Errand (owner request 2026-11-03)."""

from unittest.mock import patch

from django.test import Client, TestCase
from django.urls import reverse

from accounts.models import RoleAssignment

from .models import OfficialRequest
from .tests import make_employee


def _text(document):
    return "\n".join(p.text for p in document.paragraphs) + "\n" + "\n".join(
        c.text for t in document.tables for row in t.rows for c in row.cells)


class F59Tests(TestCase):
    def setUp(self):
        self.employee = make_employee("f59emp", "EMP-F59")
        self.employee.position = "Administrative Aide IV"
        self.employee.save()
        self.supervisor = make_employee("f59sup", "EMP-F59S", role=RoleAssignment.SUPERVISOR)
        self.ao = make_employee("f59ao", "EMP-F59A", role=RoleAssignment.ADMINISTRATIVE_OFFICER)
        self.client = Client()
        self.client.force_login(self.employee.user)
        self.client.post(reverse("official_requests:request_apply"), {
            "request_type": OfficialRequest.TRAVEL, "start_date": "2026-11-05", "end_date": "2026-11-05",
            "time_from": "09:00", "time_to": "11:30", "destination": "Municipal Hall, Bataraza",
            "vehicle": "Service Vehicle", "purpose": "Submit payroll documents"})
        self.req = OfficialRequest.objects.get()
        self.url = reverse("official_requests:print_f59", args=[self.req.pk])

    def act(self, who, action):
        self.client.force_login(who.user)
        self.client.post(reverse("official_requests:request_action", args=[self.req.pk]), {"action": action})
        self.req.refresh_from_db()

    def test_vehicle_is_kept_for_the_errand(self):
        self.assertEqual(self.req.transportation_allowed, "Service Vehicle")

    def test_prints_only_once_approved_and_is_filled_from_the_request(self):
        self.client.force_login(self.employee.user)
        self.assertEqual(self.client.get(self.url).status_code, 302)   # not approved yet
        self.act(self.supervisor, "endorse")
        self.act(self.ao, "approve")
        self.assertEqual(self.req.status, OfficialRequest.APPROVED)
        seen = {}

        def fake(document, label):
            seen["doc"] = document
            return b"%PDF-1.4"
        self.client.force_login(self.employee.user)
        with patch("official_requests.f59.docx_to_pdf", side_effect=fake):
            r = self.client.get(self.url)
        self.assertEqual(r.status_code, 200)
        text = _text(seen["doc"])
        for expected in ("BDH-ADM-AO-01F59", "Rev: 1", "Mode of Transport:", "Travel Order No.", "Municipal Hall, Bataraza", "9:00 AM", "11:30 AM",
                         "Submit payroll documents", "Administrative Aide IV", "Nov 5, 2026",
                         "DIGITALLY FILED", "DIGITALLY NOTED", "DIGITALLY APPROVED",
                         self.supervisor.full_name.upper(), self.ao.full_name.upper()):
            self.assertIn(expected, text)
        xml = seen["doc"].element.xml
        # Rev 1: Hospital service vehicle and Expenses "None" ticked on both copies;
        # Own / private, Public transport, Air and Per Diem left blank.
        self.assertEqual(xml.count("\u2612"), 4)
        self.assertEqual(xml.count("\u2610"), 8)
        self.assertNotIn("TRANSPORTATION REQUEST", text)   # Rev 0 title gone
        self.assertEqual(len(seen["doc"].tables), 2)     # both copies kept

    def test_other_types_do_not_print_f59(self):
        self.req.request_type = OfficialRequest.OFFICIAL_BUSINESS
        self.req.save()
        self.client.force_login(self.employee.user)
        self.assertEqual(self.client.get(self.url).status_code, 403)


class F59ModeTests(TestCase):
    def test_modes_tick_the_matching_box(self):
        from docx import Document

        from . import f59
        from .vehicles import AIR, AMBULANCE, PUBLIC_TRANSPORT

        for value, label in ((AIR, "Air"), (PUBLIC_TRANSPORT, "Public transport"),
                             (AMBULANCE, "Hospital service vehicle")):
            doc = Document(str(f59.BASE))
            cell = f59._cells(doc.tables[0].rows[5])[1]
            f59._tick(cell, f59.MODE_LABELS[value])
            runs = cell._tc.xpath(".//w:r")
            ticked = [("".join(n.xpath("./w:t/text()"))).strip() for b, n in zip(runs, runs[1:])
                      if "".join(b.xpath("./w:t/text()")) == "\u2612"]
            self.assertEqual(len(ticked), 1)
            self.assertTrue(ticked[0].startswith(label), (value, ticked))

    def test_old_ambulance_errand_keeps_its_value_on_edit(self):
        from .vehicles import AMBULANCE, VEHICLE_CHOICES, with_current

        self.assertNotIn(AMBULANCE, dict(VEHICLE_CHOICES))
        self.assertIn(AMBULANCE, dict(with_current(AMBULANCE)))
