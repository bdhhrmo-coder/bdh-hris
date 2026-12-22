"""Out-on-Pass against Memorandum No. 010, s. 2026 (Rev 1): the points corrected on 2026-12-22 (CLAUDE.md 34)."""

from datetime import date, datetime, time

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import RoleAssignment as RA

from . import report, routing, rules
from .models import CospContractPeriod, OutOnPass as P, OutOnPassAction
from .test_stage4 import Base, at, emp

_IN_USE = override_settings(OUT_ON_PASS_START_DATE=None)


def setUpModule():
    _IN_USE.enable()


def tearDownModule():
    _IN_USE.disable()


NOW = timezone.make_aware(datetime(2027, 2, 1, 7, 0))


class Memo010Tests(Base):
    def codes(self, e, d, out=time(10), back=time(11), kind=P.ORDINARY, now=NOW):
        return {v.code for v in rules.check_pass(e, kind, d, out, back, now=now)}

    def contract(self, e, start, end):
        CospContractPeriod.objects.create(employee=e, start_date=start, end_date=end, entered_by=self.hradmin.user)

    # 4.2, 4.3
    def test_contract_hours_only_from_first_day_and_until_contract_end(self):
        c = emp("cosp", self.lab, status="COSP")
        self.contract(c, date(2027, 1, 1), date(2027, 3, 31))
        self.contract(c, date(2027, 5, 1), date(2027, 8, 31))
        self.assertEqual(rules.allowance_minutes(c, 2027, on=date(2027, 2, 3)), 180)  # not yet the May contract
        self.assertEqual(rules.allowance_minutes(c, 2027, on=date(2027, 4, 5)), 0)    # contract ended
        self.assertEqual(rules.allowance_minutes(c, 2027, on=date(2027, 5, 1)), 420)  # renewed: keeps the balance
        self.assertEqual(self.codes(c, date(2027, 2, 3)), set())
        self.assertIn("balance", self.codes(c, date(2027, 4, 5)))
        self.assertEqual(self.codes(c, date(2027, 5, 3)), set())

    # 5.1.5 with 9.2: every other rule still applies to an emergency pass
    def test_unit_limit_counts_completed_passes_for_an_emergency(self):
        d = date(2027, 1, 29)
        for n in ("x1", "x2"):
            p = self.make(emp(n, self.lab), d=d, charged=60)
            P.objects.filter(pk=p.pk).update(tapped_out_at=at(10, d=d), tapped_in_at=at(10, 30, d=d))
        self.assertIn("unit_limit", self.codes(self.staff, d, time(10, 15), time(11), P.EMERGENCY))
        self.assertEqual(self.codes(self.staff, d, time(10, 30), time(11), P.EMERGENCY), set())  # both were back

    # 14.1, 14.2
    @override_settings(OUT_ON_PASS_START_DATE=date(2027, 1, 11))
    def test_passes_before_takeover_stay_on_the_tracker(self):
        self.assertIn("before_start", self.codes(self.staff, date(2027, 1, 10), kind=P.EMERGENCY))
        self.assertEqual(self.codes(self.staff, date(2027, 1, 11), kind=P.EMERGENCY), set())

    # 9.4
    def test_hr_who_only_recorded_a_gate_time_cannot_see_the_proof(self):
        p = self.make(self.staff, kind=P.THIRD, charged=60)
        for who, action in ((self.head, "endorse"), (self.coh, "approve"), (self.hradmin, "hr_close"),
                            (self.hradmin, "complete")):
            OutOnPassAction.objects.create(out_on_pass=p, action=action, resulting_status=P.COMPLETED,
                                           acted_by=who.user)
        self.assertFalse(routing.may_view_proof(self.hradmin, p))
        for who in (self.staff, self.head, self.coh):
            self.assertTrue(routing.may_view_proof(who, p), who)

    # Owner decision 2026-12-22: an OIC for the COH may also decide special passes
    def test_oic_for_the_coh_may_decide_a_special_pass(self):
        today = timezone.localdate()
        p = self.make(self.staff, kind=P.THIRD, status=P.ENDORSED)
        self.assertFalse(routing.can_act(self.ao, p))
        RA.objects.create(employee=self.ao, role=RA.CHIEF_OF_HOSPITAL, is_oic=True, delegated_by=self.coh,
                          start_date=today, end_date=today)
        self.assertTrue(routing.can_act(self.ao, p))

    # 9.1, 11.1
    def test_time_not_covered(self):
        both = self.make(self.staff, charged=150, excess=25, over=30)
        exc = self.make(self.head, kind=P.EXCEPTION, charged=150, excess=25)
        gone = self.make(self.staff, d=date(2027, 2, 4), kind=P.EMERGENCY, status=P.REJECTED, back=time(11, 30))
        self.assertEqual([p.uncovered_minutes for p in (both, exc, gone)], [30, 0, 90])
        r = report.monthly(2027, 2)
        self.assertEqual({p.pk for p in r["not_covered"]}, {both.pk, exc.pk, gone.pk})
        self.assertEqual(r["totals"]["passes"], 2)  # a pass not approved is not counted as a pass
        self.client.force_login(self.hradmin.user)
        page = self.client.get(reverse("outonpass:report") + "?month=2027-02")
        self.assertContains(page, "not undertime")
        self.assertContains(page, "Emergency pass not approved")
        self.client.force_login(self.staff.user)
        self.assertContains(self.client.get(reverse("outonpass:detail", args=[gone.pk])), "Time not covered")

    # 12.3
    def test_year_end_balances_of_all_staff(self):
        self.make(self.staff, charged=47)
        rows = {r[0]: r for r in report.balances_table(2027)[2]}
        self.assertEqual(rows[self.staff.full_name][3:], ["12 h 00 min", "0 h 47 min", "0 h 00 min", "11 h 13 min"])
        self.assertIn(self.head.full_name, rows)
        url = reverse("outonpass:report")
        self.client.force_login(self.coh.user)
        self.assertEqual(self.client.get(url + "?balances=pdf&year=2027")["Content-Type"], "application/pdf")
        self.assertIn("spreadsheetml", self.client.get(url + "?balances=xlsx&year=2027")["Content-Type"])
        self.client.force_login(self.staff.user)
        self.assertEqual(self.client.get(url + "?balances=pdf&year=2027").status_code, 403)
