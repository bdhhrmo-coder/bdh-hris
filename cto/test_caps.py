"""CTO caps, Office Order No. 113, s. 2026 (cto/caps.py, CLAUDE.md §35). Made-up people only."""

from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from auditlog.aggregation import audit_rows
from notifications.models import Notification

from . import caps, routing
from .claims import approve_claim, preview_with_caps
from .models import (
    HOLIDAY,
    REST_DAY,
    WEEKDAY,
    CTOBalanceNotice,
    CTOClaim,
    CTOClaimLine,
    CTOCreditAllocation,
    CTOUsageApplication,
    CTOUsageApplicationAction,
    RoutedRecord,
)
from .opening import add_opening_line
from .tests import Org, make_employee, on

START = date(2027, 1, 1)
FEB = date(2027, 2, 10)
D = Decimal


@override_settings(CTO_CAPS_EFFECTIVE_DATE=START, CTO_OPENING_BALANCE_DATE=date(2027, 1, 8))
class Base(TestCase):
    def setUp(self):
        self.org = Org()
        self.emp = self.org.lab_staff

    def opening(self, days, employee=None):
        return add_opening_line(self.org.hr_admin, employee or self.emp, D(days), date(2026, 10, 5), "Paper card",
                                self.org.hr_admin.user, date(2026, 12, 20))

    def claim(self, *lines, employee=None, exception=False):
        """A pending claim waiting at its first step; lines = (work_date, hours, day_type)."""
        from .claims import _preview

        c = CTOClaim.objects.create(employee=employee or self.emp, duty_type=CTOClaim.DUTY_MEDICAL_TRANSPORT,
                                    filed_by=(self.org.hr_admin if exception else (employee or self.emp)).user,
                                    exception_reason="Record found late" if exception else "")
        for work_date, hours, day_type in lines:
            line = CTOClaimLine(claim=c, work_date=work_date, hours_worked=D(hours), day_type=day_type)
            _preview(line, c.employee)
            line.save()
        c.route = ",".join(routing.claim_route(c))
        c.current_step = c.route_steps()[0]
        c.status = RoutedRecord.PENDING
        c.save()
        return c

    def step(self, c, day):
        with on(day):
            actor = sorted(routing.step_actors(c, c.current_step), key=lambda e: e.pk)[0]
            approve_claim(c, actor, actor.user)
        c.refresh_from_db()

    def approve(self, c, day=FEB):
        while c.status == RoutedRecord.PENDING:
            self.step(c, day)
        return list(c.lines.all())

    def use(self, line, days, status, day=date(2027, 2, 5)):
        app = CTOUsageApplication.objects.create(employee=line.claim.employee, start_date=day, end_date=day,
                                                 number_of_days=D(days), status=status)
        CTOCreditAllocation.objects.create(line=line, usage_application=app, days=D(days))
        if status == CTOUsageApplication.APPROVED:
            a = CTOUsageApplicationAction.objects.create(application=app, action="approve", resulting_status=status,
                                                         acted_by=self.org.coh.user)
            CTOUsageApplicationAction.objects.filter(pk=a.pk).update(
                acted_at=timezone.make_aware(timezone.datetime(day.year, day.month, day.day, 9)))
        return app


class MonthlyCapTests(Base):
    def test_exactly_40_is_credited_in_full(self):
        lines = self.approve(self.claim((date(2027, 1, 4), 20, WEEKDAY), (date(2027, 1, 5), 20, WEEKDAY)))
        self.assertEqual([ln.credited_hours for ln in lines], [20, 20])
        self.assertEqual(sum(ln.over_monthly_hours for ln in lines), 0)

    def test_cap_counts_hours_after_the_multiplier(self):
        # 24 h x 1.5 = 36, then 8 h x 1.5 = 12: only 4 of the 12 fit.
        lines = self.approve(self.claim((date(2027, 1, 3), 24, REST_DAY), (date(2027, 1, 10), 8, HOLIDAY)))
        self.assertEqual([ln.credited_hours for ln in lines], [36, 4])
        self.assertEqual(lines[1].over_monthly_hours, 8)
        self.assertEqual(lines[1].credited_days, D("0.50"))

    def test_counts_earlier_claims_whatever_their_approval_month(self):
        self.approve(self.claim((date(2027, 1, 3), 20, REST_DAY)), date(2027, 1, 20))
        late = self.approve(self.claim((date(2027, 1, 12), 16, WEEKDAY)), date(2027, 5, 3))
        self.assertEqual((late[0].credited_hours, late[0].over_monthly_hours), (10, 6))

    def test_each_month_has_its_own_room(self):
        lines = self.approve(self.claim((date(2027, 1, 30), 24, REST_DAY), (date(2027, 1, 31), 24, REST_DAY),
                                        (date(2027, 2, 1), 10, WEEKDAY)))
        self.assertEqual([ln.credited_hours for ln in lines], [36, 4, 10])

    def test_used_credit_still_counts_for_the_month(self):
        first = self.approve(self.claim((date(2027, 1, 3), 24, REST_DAY)))[0]
        self.use(first, "2", CTOUsageApplication.APPROVED)
        second = self.approve(self.claim((date(2027, 1, 4), 10, WEEKDAY)))[0]
        self.assertEqual(second.credited_hours, 4)

    def test_work_before_2027_has_no_monthly_cap(self):
        lines = self.approve(self.claim((date(2026, 12, 6), 24, REST_DAY), (date(2026, 12, 13), 24, REST_DAY)))
        self.assertEqual(sum(ln.credited_hours for ln in lines), 72)

    def test_exception_claim_has_no_exemption(self):
        lines = self.approve(self.claim((date(2027, 1, 3), 24, REST_DAY), (date(2027, 1, 10), 24, REST_DAY),
                                        exception=True))
        self.assertEqual(sum(ln.credited_hours for ln in lines), 40)

    def test_fully_cut_line_keeps_the_service_rendered(self):
        self.approve(self.claim((date(2027, 1, 4), 24, WEEKDAY), (date(2027, 1, 5), 16, WEEKDAY)))
        line = self.approve(self.claim((date(2027, 1, 6), 8, WEEKDAY)))[0]
        self.assertEqual((line.credited_hours, line.credited_days, line.hours_worked), (0, 0, 8))
        self.assertEqual(line.over_monthly_hours, 8)
        self.assertEqual(caps.unused_hours(self.emp), 40)

    def test_12_hour_shift(self):
        nurse = make_employee("cap12", "CAP-12", shift_hours=12, section=self.org.lab)
        line = self.approve(self.claim((date(2027, 1, 3), 10, WEEKDAY), employee=nurse))[0]
        self.assertEqual(line.credited_days, D("0.83"))
        self.assertEqual(caps.unused_hours(nurse), 10)  # its own hours, not 0.83 x 12


class BalanceCapTests(Base):
    def test_credited_only_up_to_120(self):
        self.opening("14")  # 112 h
        line = self.approve(self.claim((date(2027, 1, 4), 16, WEEKDAY)))[0]
        self.assertEqual((line.credited_hours, line.over_balance_hours, line.over_monthly_hours), (8, 8, 0))
        self.assertEqual(caps.unused_hours(self.emp), 120)

    def test_above_120_keeps_old_credit_and_earns_nothing_until_at_the_cap(self):
        opening = self.opening("17")  # 136 h
        line = self.approve(self.claim((date(2027, 1, 4), 8, WEEKDAY)))[0]
        self.assertEqual((line.credited_hours, line.over_balance_hours), (0, 8))
        self.assertEqual(caps.unused_hours(self.emp), 136)
        self.use(opening, "3", CTOUsageApplication.APPROVED)  # 112 h
        line = self.approve(self.claim((date(2027, 2, 4), 8, WEEKDAY)))[0]
        self.assertEqual(line.credited_hours, 8)

    def test_pending_use_stays_in_the_balance_approved_use_leaves_it(self):
        opening = self.opening("15")
        app = self.use(opening, "2", CTOUsageApplication.PROCESSED_BY_HR)
        self.assertEqual(caps.unused_hours(self.emp), 120)
        app.status = CTOUsageApplication.APPROVED
        app.save()
        self.assertEqual(caps.unused_hours(self.emp), 104)

    def test_2026_work_credited_in_2027_meets_the_balance_cap_only(self):
        self.opening("14")
        line = self.approve(self.claim((date(2026, 12, 6), 24, REST_DAY)))[0]
        self.assertEqual((line.credited_hours, line.over_balance_hours, line.over_monthly_hours), (8, 28, 0))

    def test_no_cap_before_the_effective_date(self):
        self.opening("14")
        line = self.approve(self.claim((date(2026, 12, 6), 24, REST_DAY)), date(2026, 12, 29))[0]
        self.assertEqual(line.credited_hours, 36)

    def test_both_caps_on_one_claim(self):
        self.opening("12")  # 96 h: 24 h of room
        lines = self.approve(self.claim((date(2027, 1, 3), 24, REST_DAY), (date(2027, 1, 10), 8, WEEKDAY)))
        self.assertEqual([ln.credited_hours for ln in lines], [24, 0])
        self.assertEqual([ln.over_balance_hours for ln in lines], [12, 0 + 8])
        self.assertEqual(sum(ln.over_monthly_hours for ln in lines), 0)

    def test_carry_over_waiting_counts_closed_credit_does_not(self):
        opening = self.opening("5")
        for state, hours in ((CTOClaimLine.CARRY_PENDING, 40), (CTOClaimLine.FORFEITED, 0),
                             (CTOClaimLine.LAPSED, 0), (CTOClaimLine.VOIDED, 0)):
            opening.state = state
            opening.save()
            self.assertEqual(caps.unused_hours(self.emp), hours, state)


class RecordTests(Base):
    def test_log_notice_and_page(self):
        self.opening("14")
        c = self.claim((date(2027, 1, 4), 16, WEEKDAY))
        self.step(c, FEB)  # Supervisor: no caps note yet
        self.assertFalse(c.actions.filter(action="caps_check").exists())
        self.client.force_login(self.org.ao.user)
        with on(FEB):
            page = self.client.get(c.get_absolute_url())
        self.assertContains(page, "8 of 16 hours would be credited")
        self.assertContains(page, "above the balance cap of 120 h")
        self.approve(c)
        notes = [a.notes for a in c.actions.filter(action="caps_check")]
        self.assertEqual(len(notes), 2)  # HR step and COH approval
        self.assertIn("16 h computed, 8 h to credit, 8 h not credited: 8 h above the balance cap of 120 h", notes[0])
        self.assertTrue(Notification.objects.filter(recipient=self.emp, message__contains="Not credited: 8 h").exists())
        with on(FEB):
            self.assertContains(self.client.get(c.get_absolute_url()), "8 of 16 hours credited")
        self.assertTrue(any(r["action"] == "CTO caps checked" for r in audit_rows()))

    def test_second_pending_claim_sees_the_room_left(self):
        a = self.claim((date(2027, 1, 3), 24, REST_DAY))
        b = self.claim((date(2027, 1, 4), 10, WEEKDAY))
        self.assertEqual(preview_with_caps(b, FEB)[0].credited_hours, 10)
        self.approve(a)
        self.assertEqual(preview_with_caps(b, FEB)[0].credited_hours, 4)

    def test_hr_is_told_when_the_balance_reaches_80(self):
        self.opening("9")  # 72 h
        self.approve(self.claim((date(2027, 1, 4), 8, WEEKDAY)))
        flags = Notification.objects.filter(message__contains="warning level")
        self.assertEqual({n.recipient_id for n in flags}, {self.org.hr.pk, self.org.hr_admin.pk})
        self.approve(self.claim((date(2027, 1, 5), 8, WEEKDAY)))  # already above: not told again
        self.assertEqual(flags.count(), 2)


class WatchTests(Base):
    def open(self, who, query="", day=FEB):
        self.client.force_login(who.user)
        with on(day):
            return self.client.get(reverse("cto:balance_watch") + query)

    def test_who_sees_whom(self):
        self.opening("10")
        self.opening("11", self.org.nurse)
        for who in (self.org.hr, self.org.hr_admin, self.org.ao, self.org.coh):
            self.assertEqual({r["employee"] for r in self.open(who).context["rows"]}, {self.emp, self.org.nurse})
        self.assertEqual([r["employee"] for r in self.open(self.org.lab_sup).context["rows"]], [self.emp])
        self.assertEqual([r["employee"] for r in self.open(self.org.chief_nurse).context["rows"]], [self.org.nurse])
        self.assertEqual(self.open(self.org.lab_staff2).status_code, 403)

    def test_levels_and_below_80_left_out(self):
        self.opening("9.99")
        self.opening("10", self.org.lab_staff2)
        self.opening("15", self.org.nurse)
        self.opening("15.5", self.org.er_head)
        rows = self.open(self.org.hr).context["rows"]
        self.assertEqual([(r["employee"], r["level"], r["listed"]) for r in rows], [
            (self.org.er_head, "over", True), (self.org.nurse, "full", False),
            (self.org.lab_staff2, "warning", False)])

    def test_start_balance_is_the_january_1_figure(self):
        opening = self.opening("17")
        self.use(opening, "1", CTOUsageApplication.APPROVED, date(2026, 12, 22))
        self.use(opening, "4", CTOUsageApplication.APPROVED, date(2027, 1, 12))
        self.approve(self.claim((date(2026, 12, 6), 8, WEEKDAY)))
        row = self.open(self.org.hr).context["rows"][0]
        self.assertEqual((row["start"], row["listed"], row["hours"]), (128, True, 104))

    def test_hr_sends_the_notice(self):
        self.opening("17")
        self.open(self.org.hr)
        with on(FEB):
            self.client.post(reverse("cto:balance_watch"), {"employee": self.emp.pk})
            self.client.post(reverse("cto:balance_watch"), {"employee": self.emp.pk})  # same day: refused
        n = CTOBalanceNotice.objects.get()
        self.assertEqual((n.kind, n.balance_hours, n.plan_due_on), ("REDUCTION", 136, date(2027, 2, 24)))
        for who in (self.emp, self.org.lab_sup):
            self.assertTrue(Notification.objects.filter(recipient=who, message__contains="16 h above").exists())
        self.assertTrue(any(r["action"] == "CTO balance notice sent" for r in audit_rows()))

    def test_who_may_send_and_when(self):
        self.opening("10")
        self.opening("10", self.org.hr)
        for actor, employee, day in ((self.org.ao, self.emp, FEB), (self.org.lab_sup, self.emp, FEB),
                                     (self.org.hr, self.org.hr, FEB), (self.org.hr, self.emp, date(2026, 12, 30)),
                                     (self.org.hr, self.org.lab_staff2, FEB)):
            with self.assertRaises(ValidationError):
                caps.send_notice(actor, employee, day)
        self.assertEqual(caps.send_notice(self.org.hr, self.emp, FEB).kind, "WARNING")

    def test_excel_and_menu(self):
        self.opening("10")
        self.assertIn("spreadsheet", self.open(self.org.hr, "?format=xlsx")["Content-Type"])
        url = reverse("cto:balance_watch")
        for who, key in ((self.org.hr, "admin"), (self.org.lab_sup, "approvals"), (self.org.coh, "approvals")):
            self.client.force_login(who.user)
            self.assertContains(self.client.get(reverse("menu_group", args=[key])), url)

    def test_my_cto_card(self):
        self.opening("15")
        self.client.force_login(self.emp.user)
        with on(FEB):
            self.assertContains(self.client.get(reverse("cto:my_cto")), "No new CTO is credited until you use some")
        with on(date(2026, 12, 29)):
            self.assertNotContains(self.client.get(reverse("cto:my_cto")), "CTO caps")
