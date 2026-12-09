"""Who prints a Travel Order (owner decisions 2026-12-09, fix-r4 item 3): the employee on a single
request and HR (HR Processor, HR Administrator); a group request HR only. Made-up people only."""

from datetime import date
from unittest.mock import patch

from django.test import Client, TestCase
from django.urls import reverse

from accounts.models import RoleAssignment as RA

from . import batch as batch_rules
from .models import OfficialRequest as R, OfficialRequestBatch as B
from .tests import OB_POST, make_employee

SEEN = {}


def fake_pdf(document, label):
    SEEN["footer"] = "\n".join(p.text for s in document.sections for p in s.footer.paragraphs)
    return b"%PDF-1.4"


class TravelOrderPrintTests(TestCase):
    def setUp(self):
        self.employee = make_employee("toemp", "TO-EMP")
        self.other = make_employee("toother", "TO-OTH")
        self.supervisor = make_employee("tosup", "TO-SUP", role=RA.SUPERVISOR)
        self.hrp = make_employee("tohrp", "TO-HRP", role=RA.HR_PROCESSOR)
        self.hra = make_employee("tohra", "TO-HRA", role=RA.HR_ADMINISTRATOR)
        self.ao = make_employee("toao", "TO-AO", role=RA.ADMINISTRATIVE_OFFICER)
        self.coh = make_employee("tocoh", "TO-COH", role=RA.CHIEF_OF_HOSPITAL)
        self.client = Client()

    def _act(self, who, req, action):
        self.client.force_login(who.user)
        self.client.post(reverse("official_requests:request_action", args=[req.pk]), {"action": action, "notes": ""})
        req.refresh_from_db()

    def _forwarded(self):
        self.client.force_login(self.employee.user)
        self.client.post(reverse("official_requests:request_apply"), OB_POST)
        req = R.objects.get(employee=self.employee)
        for who, action in ((self.supervisor, "endorse"), (self.hrp, "process"), (self.ao, "recommend"),
                            (self.coh, "forward")):
            self._act(who, req, action)
        self.assertEqual(req.status, R.FORWARDED_TO_CAPITOL)
        return req

    def _get(self, who, url):
        self.client.force_login(who.user)
        with patch("official_requests.travel_order.docx_to_pdf", side_effect=fake_pdf):
            return self.client.get(url)

    def test_single_request_employee_and_hr_print_nobody_else(self):
        req = self._forwarded()
        url = reverse("official_requests:print_travel_order", args=[req.pk])
        for who in (self.employee, self.hrp, self.hra):
            self.assertEqual(self._get(who, url).status_code, 200, who)
        for who in (self.supervisor, self.ao, self.coh):
            r = self._get(who, url)
            self.assertEqual(r.status_code, 403, who)
        self.assertIn(f"Kaagapay: BDH Integrated Administrative System | OB-{req.pk:06d} | printed", SEEN["footer"])
        self.assertIn("Note: All travel of personnel", SEEN["footer"])  # the template's own note is kept

    def test_print_link_shown_only_to_hr_in_the_queue(self):
        req = self._forwarded()
        link = reverse("official_requests:print_travel_order", args=[req.pk])
        self.client.force_login(self.hrp.user)
        self.assertContains(self.client.get(reverse("official_requests:request_queue")), link)
        for who in (self.ao, self.coh):
            self.client.force_login(who.user)
            self.assertNotContains(self.client.get(reverse("official_requests:request_queue")), link)

    def test_not_printable_before_the_coh_recommends(self):
        self.client.force_login(self.employee.user)
        self.client.post(reverse("official_requests:request_apply"), OB_POST)
        req = R.objects.get(employee=self.employee)
        url = reverse("official_requests:print_travel_order", args=[req.pk])
        self.assertEqual(self._get(self.employee, url).status_code, 302)
        self.assertEqual(self._get(self.hrp, url).status_code, 302)

    def test_group_request_hr_only(self):
        entries = [{"employee": e, "date": date(2026, 12, 9)} for e in (self.employee, self.other)]
        b = batch_rules.create_batch(self.supervisor.user, B.FILER_SUPERVISOR, "OFFICIAL_BUSINESS", "Seminar",
                                     "Puerto Princesa City", entries, expenses="PER_DIEM",
                                     transport="Government Vehicle")
        B.objects.filter(pk=b.pk).update(status=R.FORWARDED_TO_CAPITOL)
        url = reverse("official_requests:print_batch_travel_order", args=[b.pk])
        for who in (self.hrp, self.hra):
            self.assertEqual(self._get(who, url).status_code, 200, who)
        self.assertIn(f"Kaagapay: BDH Integrated Administrative System | OB-GROUP-{b.pk:06d} | printed", SEEN["footer"])
        for who in (self.supervisor, self.employee, self.other, self.ao, self.coh):
            self.assertEqual(self._get(who, url).status_code, 403, who)
        line = b.lines.filter(employee=self.employee).first()
        single = reverse("official_requests:print_travel_order", args=[line.pk])
        self.client.force_login(self.employee.user)
        self.assertEqual(self.client.get(single, follow=True).status_code, 403)  # the line redirects to the group
        page = self.client.get(reverse("official_requests:my_requests"))
        self.assertNotContains(page, url)
        self.client.force_login(self.hrp.user)
        self.assertContains(self.client.get(reverse("official_requests:batch_detail", args=[b.pk])), url)
        self.client.force_login(self.supervisor.user)
        self.assertNotContains(self.client.get(reverse("official_requests:batch_detail", args=[b.pk])), url)
