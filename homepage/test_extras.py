"""Homepage Stage 2 extras (owner plan 2026-12-06): the My Requests table (decision H5: no Reference column) and the
HR Services card. Made-up people only."""

from datetime import timedelta

from django.test import TestCase
from django.urls import reverse

from accounts.models import RoleAssignment as R
from attendance.models import AttendanceCorrectionRequest
from exchange.models import DutyExchangeRequest
from official_requests.models import OfficialRequest
from orgstructure.models import Section

from .my_requests import my_recent_requests
from .tests import TODAY, cto, emp, leave


class MyRequestsTests(TestCase):
    def setUp(self):
        self.lab = Section.objects.get(name="Laboratory Section")
        self.sup = emp("x2sup", self.lab, R.SUPERVISOR)
        self.me = emp("x2me", self.lab)
        self.other = emp("x2other", self.lab)

    def block(self, who):
        self.client.force_login(who.user)
        return self.client.get(reverse("homepage:my_requests_block"))

    def test_own_requests_only_with_the_office_never_a_person(self):
        leave(self.me, "VL", "SUBMITTED")
        leave(self.other, "SL", "SUBMITTED")
        r = self.block(self.me)
        self.assertEqual(len(r.context["rows"]), 1)
        self.assertEqual(r.context["rows"][0]["status"], "Waiting: Section Head")   # Laboratory: the section's Supervisor
        self.assertNotContains(r, "X2Sup")                              # never the endorser's name
        self.assertNotContains(r, "X2Other")
        self.assertNotContains(r, "Reference")                          # decision H5
        self.assertNotContains(r, "Now with")                           # fix-r3 item 2: one Status column

    def test_stage_follows_the_chain(self):
        for status in ("ENDORSED_BY_SUPERVISOR", "PROCESSED_BY_HR", "RECOMMENDED_BY_AO", "RETURNED", "APPROVED",
                       "REJECTED"):
            cto(self.me, status)
        got = sorted(r["status"] for r in my_recent_requests(self.me, self.me.user, limit=10))
        self.assertEqual(got, sorted(["Waiting: HR", "Waiting: AO", "Waiting: COH", "Returned to employee",
                                      "Approved", "Disapproved"]))

    def test_regular_leave_waits_at_the_capitol(self):
        a = leave(self.me, "VL", "FOR_CAPITOL_APPROVAL")
        a.route = a.ROUTE_REGULAR
        a.save()
        self.assertEqual(my_recent_requests(self.me, self.me.user)[0]["status"], "For Capitol approval")

    def test_section_head_first_step_is_the_ao_and_ao_goes_to_the_coh(self):
        emp("x2ao", role=R.ADMINISTRATIVE_OFFICER)
        cto(self.sup, "SUBMITTED")
        self.assertEqual(my_recent_requests(self.sup, self.sup.user)[0]["status"], "Waiting: AO")
        ao = emp("x2ao2", role=R.ADMINISTRATIVE_OFFICER)
        cto(ao, "PROCESSED_BY_HR")
        self.assertEqual(my_recent_requests(ao, ao.user)[0]["status"], "Waiting: COH")

    def test_formal_correction_goes_to_its_validator(self):
        AttendanceCorrectionRequest.objects.create(correction_type="FORMAL", employee=self.me, validator="ICTU",
                                                   filed_by=self.me.user)
        self.assertEqual(my_recent_requests(self.me, self.me.user)[0]["status"], "Waiting: ICTU")

    def test_exchange_partner_sees_their_consent_step(self):
        DutyExchangeRequest.objects.create(employee_a=self.me, date_a=TODAY + timedelta(days=9),
                                           employee_b=self.other, date_b=TODAY + timedelta(days=11))
        self.assertEqual(my_recent_requests(self.me, self.me.user)[0]["status"], "Waiting: partner's consent")
        self.assertEqual(my_recent_requests(self.other, self.other.user)[0]["status"], "Waiting: your consent")

    def test_local_errand_goes_to_the_ao_after_endorsement(self):
        OfficialRequest.objects.create(request_type=OfficialRequest.TRAVEL, employee=self.me, start_date=TODAY,
                                       end_date=TODAY, destination="Municipal Hall", purpose="Papers",
                                       status=OfficialRequest.ENDORSED_BY_SUPERVISOR)
        self.assertEqual(my_recent_requests(self.me, self.me.user)[0]["status"], "Waiting: AO")

    def test_newest_first_and_limited(self):
        for _ in range(8):
            leave(self.me, "VL", "APPROVED")
        self.assertEqual(len(self.block(self.me).context["rows"]), 6)

    def test_home_loads_it_after_the_page_and_no_employee_record_is_refused(self):
        self.client.force_login(self.me.user)
        self.assertContains(self.client.get(reverse("homepage:home")), reverse("homepage:my_requests_block"))
        from django.contrib.auth.models import User

        self.client.force_login(User.objects.create_user("x2noemp", password="x"))
        self.assertEqual(self.client.get(reverse("homepage:my_requests_block")).status_code, 403)
        self.assertEqual(self.block(self.me).status_code, 200)

    def test_empty(self):
        self.assertContains(self.block(self.me), "You have not filed any requests yet.")


class HrServicesTests(TestCase):
    def test_rows_link_to_existing_pages(self):
        self.client.force_login(emp("x2svc").user)
        html = self.client.get(reverse("homepage:home")).content.decode()
        start = html.index('id="h-hrservices"')
        card = html[start:html.index("</aside>", start)]
        for name in ("announcements:list", "activities:calendar", "help_support", "employees:my_profile_edit_request"):
            self.assertIn(reverse(name), card)
        # HR Documents (owner plan 2026-12-06): the two former "Coming soon" rows open its two tabs.
        for row, tab in (("HR Policies and Manuals", "policies"), ("HR Forms and Templates", "forms")):
            start = card.index(row)
            line = card[card.rindex("<li", 0, start):card.index("</li>", start)]
            self.assertIn(reverse("hrdocs:library") + f"?tab={tab}", line)
        self.assertNotIn("Coming soon", card)

    def test_no_template_comment_leaks_onto_the_page(self):
        self.client.force_login(emp("x2leak").user)
        html = self.client.get(reverse("homepage:home")).content.decode()
        self.assertNotIn("#}", html)
        self.assertNotIn("{#", html)


class MonthListsTests(TestCase):
    """fix-r3 item 5 (owner decision 2026-12-07, Option A): Previous / Next month on "On leave" and "On CTO"."""

    def setUp(self):
        self.lab = Section.objects.get(name="Laboratory Section")
        self.pharm = Section.objects.get(name="Pharmacy Section")
        self.sup = emp("mlsup", self.lab, R.SUPERVISOR)
        self.staff = emp("mlstaff", self.lab)
        self.other = emp("mlother", self.pharm)
        self.first = TODAY.replace(day=1)
        self.last_month = (self.first - timedelta(days=1)).replace(day=1)

    def get(self, who, month=None):
        self.client.force_login(who.user)
        url = reverse("homepage:month_lists")
        return self.client.get(url + (f"?month={month:%Y-%m}" if month else ""))

    def test_previous_month_same_scope_approved_only_no_leave_type(self):
        leave(self.staff, "SL", "APPROVED", self.last_month, self.last_month)
        leave(self.staff, "VL", "SUBMITTED", self.last_month, self.last_month)      # not approved: not listed
        leave(self.other, "VL", "APPROVED", self.last_month, self.last_month)       # other section: not listed
        cto(self.staff, "APPROVED", self.last_month, self.last_month)
        r = self.get(self.sup, self.last_month)
        self.assertEqual([x["employee"] for x in r.context["month_leave"]], [self.staff])
        self.assertEqual(r.context["month_leave"][0]["what"], ["Leave"])            # no leave type for a Supervisor
        self.assertEqual([x["employee"] for x in r.context["month_cto"]], [self.staff])
        self.assertContains(r, f"On leave in {self.last_month:%B %Y}")
        self.assertContains(r, "Back to this month")
        self.assertNotContains(r, "Sick Leave")

    def test_this_month_by_default_with_links_either_way(self):
        r = self.get(self.sup)
        self.assertTrue(r.context["is_this_month"])
        self.assertContains(r, "On leave this month")
        self.assertContains(r, f"?month={self.last_month:%Y-%m}")
        self.assertContains(r, f"?month={(self.first + timedelta(days=32)).replace(day=1):%Y-%m}")
        self.assertEqual(self.get(self.sup, None).status_code, 200)
        self.client.force_login(self.sup.user)
        self.assertEqual(self.client.get(reverse("homepage:month_lists") + "?month=nonsense").status_code, 200)

    def test_ordinary_employee_is_refused(self):
        self.assertEqual(self.get(self.staff, self.last_month).status_code, 403)

    def test_role_block_holds_the_navigation(self):
        self.client.force_login(self.sup.user)
        r = self.client.get(reverse("homepage:role_tab", args=["supervisor"]))
        self.assertContains(r, reverse("homepage:month_lists"))
        self.assertContains(r, 'class="home-month"')
