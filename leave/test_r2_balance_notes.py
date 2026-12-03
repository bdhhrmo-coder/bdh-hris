"""Round 2 item 1 (FL-1, owner 2026-12-03): the Forced Leave and expiry notes show the same on the Home cards
and on Apply for leave > My balances. Made-up data only."""

from datetime import date

from django.test import TestCase
from django.urls import reverse

from .balance_cards import balance_cards
from .balance_panels import leave_panels
from .tests import make_employee

DAY = date(2026, 12, 3)


def _card(cards, code):
    return next(c for c in cards if c["key"] == code)


def _panel(panels, name):
    return next(p for p in panels if p["name"] == name)


class BalanceNotesTests(TestCase):
    def setUp(self):
        self.reg = make_employee("r2reg", "R2-1", date_hired=date(2018, 1, 1))  # well over 10 VL days
        self.new = make_employee("r2new", "R2-2", date_hired=date(2026, 6, 1))  # under 10 VL days
        self.cosp = make_employee("r2cosp", "R2-3", date_hired=date(2025, 1, 1), employment_status="COSP")

    def test_forced_line_at_zero_on_both(self):
        text = "Forced Leave: 0 of 5 days taken this year"
        self.assertIn(text, _card(balance_cards(self.reg, DAY), "VL")["note"])
        self.assertIn(text, _panel(leave_panels(self.reg, DAY), "Vacation Leave")["sub"])

    def test_forced_line_only_with_ten_vl_days_and_never_for_cosp(self):
        self.assertNotIn("Forced Leave", _card(balance_cards(self.new, DAY), "VL")["note"])
        self.assertNotIn("Forced Leave", _panel(leave_panels(self.new, DAY), "Vacation Leave")["sub"])
        for p in leave_panels(self.cosp, DAY):
            self.assertNotIn("Forced Leave", p["sub"])

    def test_expiry_from_the_year_rule(self):
        for code, name in [("SPL", "Special Privilege Leave"), ("WELLNESS", "Wellness Leave"),
                           ("EMERGENCY", "Emergency Leave")]:
            self.assertIn("Expires Dec 31", _card(balance_cards(self.reg, DAY), code)["note"], code)
            self.assertIn("Expires Dec 31", _panel(leave_panels(self.reg, DAY), name)["sub"], code)
        self.assertNotIn("Expires", _panel(leave_panels(self.reg, DAY), "Vacation Leave")["sub"])

    def test_apply_page_shows_both(self):
        self.client.force_login(self.reg.user)
        html = self.client.get(reverse("leave:leave_apply")).content.decode()
        self.assertIn("Forced Leave: 0 of 5 days taken this year", html)
        self.assertGreaterEqual(html.count("Expires Dec 31"), 3)  # SPL, Wellness, Emergency
