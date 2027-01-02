"""fix-r5 item 7: Vehicle Request and Dispatch Slip BDH-ADM-GS-01F06 Rev 0 (decisions 7-1 = A, 7-2 = A,
7-3 = B). Made-up data only."""

import re
from datetime import timedelta

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from official_requests.models import OfficialRequest as OR, OfficialRequestAction as ORA
from printouts.stamps import actor_name

from . import f06, services
from .models import VehicleRequest as V
from .test_ambulance import ACast, amb_data
from .tests import at, errand, linked, standalone


def text_of(vr):
    """All the text of the filled form (cells and paragraphs), one string."""
    doc = f06.build_document(vr)
    parts = [p.text for p in doc.paragraphs]
    for t in doc.tables:
        for row in t.rows:
            for cell in row.cells:
                parts.extend(p.text for p in cell.paragraphs)
    return "\n".join(parts)


def part_b(vr):
    cells = f06._cells(f06.build_document(vr).tables[0].rows[8])
    return [c.paragraphs[2].text.strip() for c in cells]


@override_settings(VEHICLES_START_DATE=None)
class F06Tests(TestCase):
    def setUp(self):
        self.c = ACast()
        self.day = timezone.localdate() - timedelta(days=1)

    def _done_standalone(self):
        c = self.c
        vr = standalone(c, c.labstaff, self.day, h=9, hours=2)
        services.endorse(vr, c.labhead, c.labhead.user)
        services.approve(vr, c.ao, c.ao.user)
        services.assign(vr, c.disp, c.disp.user, c.van, c.drv)
        services.depart(vr, c.drv, c.drv.user, at(self.day, 9), 1000)
        services.complete(vr, c.drv, c.drv.user, {"actual_back": at(self.day, 11), "odometer_in": 1042,
                                                   "incident": V.NONE, "fuel_litres": 8.5, "fuel_ref": "FS-1"})
        return vr

    def test_standalone_ticks_boxes_and_prints_the_purpose_as_the_no_traveller_reason(self):
        vr = self._done_standalone()
        t = text_of(vr)
        self.assertIn("☒ Service vehicle", t)
        self.assertIn("☐ Ambulance (medical transport)", t)
        self.assertIn("☒ No traveller", t)
        self.assertIn("Reason: Pick up made-up supplies", t)  # 7-2 = A
        self.assertIn("Made-up warehouse", t)
        self.assertIn("Van 1 / TEST 001", t)
        self.assertIn("1,000", t)
        self.assertIn("1,042", t)
        self.assertIn("8.5 L (slip FS-1)", t)
        self.assertIn("☒ None", t)
        self.assertIn(vr.reference, t)

    def test_part_b_names_and_dates_and_blank_for_steps_not_reached(self):
        c = self.c
        vr = standalone(c, c.labstaff, self.day + timedelta(days=5))
        requested, noted, approved = part_b(vr)
        self.assertIn(actor_name(c.labstaff.user), requested)
        self.assertEqual((noted, approved), ("", ""))  # not reached: nothing printed
        services.endorse(vr, c.labhead, c.labhead.user)
        self.assertIn(actor_name(c.labhead.user), part_b(vr)[1])
        self.assertEqual(part_b(vr)[2], "")
        services.approve(vr, c.ao, c.ao.user)
        requested, noted, approved = part_b(vr)
        self.assertIn(actor_name(c.ao.user), approved)
        self.assertIn(str(timezone.localdate().year), approved)

    def test_linked_errand_prints_the_errands_steps(self):  # 7-1 = A
        c = self.c
        trip = errand(c.labstaff, self.day)
        ORA.objects.create(request=trip, action="submit", resulting_status=OR.SUBMITTED, acted_by=c.labstaff.user)
        ORA.objects.create(request=trip, action="endorse", resulting_status=OR.ENDORSED_BY_SUPERVISOR,
                           acted_by=c.labhead.user)
        ORA.objects.create(request=trip, action="approve", resulting_status=OR.APPROVED, acted_by=c.ao.user)
        vr = linked(c, trip, self.day)
        requested, noted, approved = part_b(vr)
        self.assertIn(actor_name(c.labstaff.user), requested)
        self.assertIn(actor_name(c.labhead.user), noted)
        self.assertIn(actor_name(c.ao.user), approved)
        self.assertNotIn("Endorsed the Travel Order", approved)
        t = text_of(vr)
        self.assertNotIn("☒ No traveller", t)
        self.assertIn(f"Travel Authorization No. (service vehicle): {f06.data_for(vr)['ta_no']}", t)

    def test_linked_travel_order_ao_step_reads_endorsed_the_travel_order(self):  # 7-1 = A
        c = self.c
        trip = errand(c.labstaff, self.day, status=OR.RECOMMENDED_BY_AO, kind=OR.OFFICIAL_BUSINESS)
        ORA.objects.create(request=trip, action="submit", resulting_status=OR.SUBMITTED, acted_by=c.labstaff.user)
        ORA.objects.create(request=trip, action="recommend", resulting_status=OR.RECOMMENDED_BY_AO,
                           acted_by=c.ao.user)
        vr = linked(c, trip, self.day)
        approved = part_b(vr)[2]
        self.assertTrue(approved.startswith("Endorsed the Travel Order: "))
        self.assertIn(actor_name(c.ao.user), approved)

    def test_ambulance_ticks_unit_and_purpose_and_holds_no_patient_field(self):
        c = self.c
        vr, _ = services.record_ambulance(c.nurse, c.nurse.user, amb_data(c, c.er, self.day))
        t = text_of(vr)
        self.assertIn("☒ Ambulance (medical transport)", t)
        self.assertIn("☒ ER", t)
        self.assertIn("☒ Patient transfer / referral", t)
        self.assertIn("☐ Service vehicle", t)
        self.assertNotIn("Patient name", t)
        self.assertNotIn("patient's name", t.lower())
        self.assertEqual(part_b(vr)[2], "")  # the AO has not noted it yet

    def test_not_available_ambulance_ticks_how_it_was_handled(self):
        c = self.c
        vr, _ = services.record_ambulance(c.nurse, c.nurse.user, amb_data(c, c.er, self.day, available=False))
        self.assertIn("☒ MDRRMO", text_of(vr))

    def test_effective_date_from_the_setting(self):
        vr = self._done_standalone()
        self.assertIn("01/2027", text_of(vr))  # default: January 2027 (owner 2026-12-17)
        with override_settings(F06_EFFECTIVE=""):
            self.assertIn("__/2027", text_of(vr))
        with override_settings(F06_EFFECTIVE="01/2027"):
            t = text_of(vr)
            self.assertIn("01/2027", t)
            self.assertNotIn("__/2027", t)

    def test_printable_from_approval_onward_for_those_who_may_open_the_trip(self):  # 7-3 = B
        c = self.c
        vr = standalone(c, c.labhead, self.day + timedelta(days=5))
        url = reverse("vehicles:slip", args=[vr.pk])
        self.client.force_login(c.labhead.user)
        self.assertEqual(self.client.get(url).status_code, 404)  # filed, not approved
        self.assertNotContains(self.client.get(reverse("vehicles:detail", args=[vr.pk])), "Print trip slip")
        services.approve(vr, c.ao, c.ao.user)
        self.assertContains(self.client.get(reverse("vehicles:detail", args=[vr.pk])), "Print trip slip")
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertIn("01F06", r["Content-Disposition"])
        self.assertTrue(r.content.startswith(b"%PDF"))
        self.client.force_login(c.nurse.user)  # not on the trip, not a supervisor of the requester
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_cancelled_or_returned_never_prints(self):
        c = self.c
        vr = standalone(c, c.labhead, self.day + timedelta(days=5))
        services.cancel(vr, c.labhead, c.labhead.user, "No longer needed")
        self.assertFalse(f06.printable(vr))

    def test_one_a4_page(self):
        vr = self._done_standalone()
        pdf = f06.render_pdf(vr)
        self.assertEqual(len(re.findall(rb"/Type\s*/Page(?!s)", pdf)), 1)
