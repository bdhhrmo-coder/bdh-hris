"""fix-r5 item 4 (owner decisions 4-1 = B, 4-2 = A, 2026-12-17): My Per Diem card and page.
Made-up people and figures only."""

from django.urls import reverse

from accounts.models import RoleAssignment as R  # noqa: F401
from leave.tests import make_employee
from official_requests.models import OfficialRequest as OR

from . import rules
from .tests import Base


class MyPerDiemTests(Base):
    def _menu_urls(self, emp):
        self.client.force_login(emp.user)
        resp = self.client.get(reverse("menu_group", args=["mine"]))
        return resp

    def test_card_only_for_people_with_a_record_or_an_approved_trip(self):
        other = make_employee("pdother", "PD-9")
        resp = self._menu_urls(other)  # no per diem at all: no card
        if resp.status_code == 200:
            self.assertNotContains(resp, reverse("perdiem:mine"))
        resp = self._menu_urls(self.staff)  # an approved per diem trip, not yet released: card shows
        self.assertContains(resp, reverse("perdiem:mine"))
        self.assertContains(resp, "Your per diem and liquidation for approved travel.")
        home = self.client.get(reverse("homepage:home"))
        self.assertIn(reverse("perdiem:mine"), [p["url"] for p in home.context["nav_pages"]])  # Go to a page

    def test_not_yet_released_row_shows_no_amount(self):
        self.client.force_login(self.staff.user)
        resp = self.client.get(reverse("perdiem:mine"))
        self.assertContains(resp, f"OB-{self.trip.pk:06d}")
        self.assertContains(resp, rules.NOT_RELEASED)
        self.assertContains(resp, "Feb 12, 2027")  # due: 5 working days after the trip
        self.assertNotContains(resp, "1500")

    def test_released_row_amount_status_and_latest_remark(self):
        rec = self.release()
        rules.add_remark(self.hr, rec, "Refund of 200.00, OR no. 7781 (made-up)", self.hr.user)
        self.client.force_login(self.staff.user)
        resp = self.client.get(reverse("perdiem:mine"))
        self.assertContains(resp, "1500.00")
        self.assertContains(resp, "Refund of 200.00, OR no. 7781 (made-up)")
        self.assertContains(resp, f"OB-{self.trip.pk:06d}")

    def test_only_own_rows(self):
        other = make_employee("pdother2", "PD-10")
        self.make_trip(other)
        self.release()
        self.client.force_login(other.user)
        resp = self.client.get(reverse("perdiem:mine"))
        self.assertNotContains(resp, "1500.00")
        self.assertNotContains(resp, f"OB-{self.trip.pk:06d}")

    def test_not_shown_before_the_coh_recommends(self):
        pending = make_employee("pdpend", "PD-11")
        self.make_trip(pending, status=OR.SUBMITTED)
        resp = self._menu_urls(pending)
        if resp.status_code == 200:
            self.assertNotContains(resp, reverse("perdiem:mine"))
