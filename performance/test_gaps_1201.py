"""Owner decisions of 2026-12-01 on the Performance gaps: 1 A (notices at each
contest and deduction-review step), 2 B (X7 filed by the system for
unfinished tasks; 2a and 2b agreed), 3 B (compute all / release all after a
confirmation list), 6 (no form code), 7 (final = MR filed and denied, or none
filed). All data made up."""

from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone

from employees.models import Holiday
from notifications.models import Notification

from . import deductions as dd, results, rules, x7
from .models import (Contest, CospForm, Deduction, DeductionCriterion, EvaluationPeriod as P, RatingWindow,
                     RaterAssignment as A)
from .test_gaps import ComputedBase
from .test_raters import person
from .availability import disable_after_tests as tearDownModule, enable_for_tests as setUpModule  # noqa: F401 (module switched on for its tests)

TODAY = timezone.localdate()


def got(emp, text):
    return Notification.objects.filter(recipient=emp, message__icontains=text).exists()


class NoticeTests(ComputedBase):
    def released(self):
        p = self.computed()
        results.review(self.cn, self.cn.user, p, True)
        for c in p.raters.get(group=A.SUPERVISOR).comments.all():
            results.screen_comment(self.hra, self.hra.user, c, "release")
        results.release(self.hra, self.hra.user, p)
        p.refresh_from_db()
        return p

    def test_contest_steps_notify_the_next_person(self):
        p = self.released()
        results.file_contest(self.n[0], self.n[0].user, p, "Grounds")
        c = Contest.objects.get(period=p)
        results.contest_step(self.hrp, self.hrp.user, c, "Checked")
        self.assertTrue(got(self.ao, "Contest waiting for your endorsement"))
        self.assertFalse(got(self.coh, "Contest waiting"))
        results.contest_step(self.ao, self.ao.user, c, "Endorsed")
        self.assertTrue(got(self.coh, "Contest waiting for your decision"))
        self.assertFalse(got(self.n[0], "Contest waiting"))

    def deduction(self):
        d = dd.file(self.erh, self.erh.user, self.n[0], DeductionCriterion.objects.get(code="R1"),
                    TODAY - timedelta(days=2), "Missed task", Decimal("0.50"), evidence_ref="log 1")
        dd.validate(self.hrp, self.hrp.user, d, True)
        dd.explain(self.n[0], self.n[0].user, d, "My side")
        dd.decide(self.ao, self.ao.user, d, True)
        d.refresh_from_db()
        return d

    def test_deduction_review_steps_notify_the_next_person(self):
        d = self.deduction()
        Notification.objects.all().delete()
        dd.request_review(self.n[0], self.n[0].user, d, "Please review")
        self.assertTrue(got(self.hrp, "Review requested"))
        self.assertFalse(got(self.erh, "Review requested"))  # the filer is never told to act
        dd.review_step(self.hra, self.hra.user, d, "Reviewed")
        self.assertTrue(got(self.hra, "waiting for your endorsement") or got(self.hra2, "waiting for your endorsement"))
        # the AO approved it, so an HR Administrator endorses
        dd.review_step(self.hra2, self.hra2.user, d, "Endorsed")
        self.assertTrue(got(self.coh, "waiting for your decision"))
        dd.review_step(self.coh, self.coh.user, d, "Stands", stands=True)
        self.assertTrue(got(self.n[0], "the deduction stands"))


class X7Tests(ComputedBase):
    def test_window_close_files_x7_for_a_supervisor_only(self):
        p = self.period(self.n[0])
        self.rater(p, A.SUPERVISOR, self.erh)            # supervisor track, form left open
        self.rater(p, A.PEER, self.n[1])                  # rank-and-file peer, form left open
        done = self.rater(p, A.PEER, self.n[2])
        done.status = A.DECLINED                          # closed: no working contact -> not a task
        done.save()
        filed = rules.close_window(self.hra, self.hra.user, self.window)
        who = {d.employee for d in filed}
        self.assertIn(self.erh, who)
        self.assertNotIn(self.n[1], who)                 # 2b: rank-and-file get no X7
        d = next(d for d in filed if d.employee == self.erh)
        self.assertEqual(d.criterion.code, "X7")
        self.assertEqual(d.status, Deduction.FILED)      # normal route: HR validates next
        self.assertNotIn(self.n[0].full_name, d.description)  # counts only, no names of ratees or raters
        self.assertIn("rating form", d.description)

    def test_cosp_due_date_files_x7_once(self):
        p = self.period(self.n[0], window=False, kind=P.MONTH1)
        p.start_date, p.end_date = TODAY - timedelta(days=40), TODAY - timedelta(days=12)
        p.save()
        self.rater(p, A.SUPERVISOR, self.erh)
        with self.settings(PM_X7_AUTO_FROM=TODAY - timedelta(days=60)):
            first = x7.file_for_cosp_due()
            again = x7.file_for_cosp_due()
        self.assertEqual([d.employee for d in first], [self.erh])
        self.assertIn("COSP Performance Form", first[0].description)
        self.assertEqual(again, [])

    def test_cosp_periods_before_the_start_date_are_not_back_filed(self):
        p = self.period(self.n[0], window=False, kind=P.MONTH1)
        p.start_date, p.end_date = TODAY - timedelta(days=40), TODAY - timedelta(days=12)
        p.save()
        self.rater(p, A.SUPERVISOR, self.erh)
        with self.settings(PM_X7_AUTO_FROM=TODAY):
            self.assertEqual(x7.file_for_cosp_due(), [])


class BulkTests(ComputedBase):
    def test_compute_all_lists_ready_and_skipped_then_computes_the_ticked(self):
        ready = self.period(self.n[0], window=False, kind=P.MONTH1)
        ready.end_date = TODAY - timedelta(days=1)
        ready.absence_days, ready.tardy_days, ready.dtr_verified_by = 0, 0, self.hra2.user
        ready.save()
        CospForm.objects.create(period=ready, supervisor=self.erh, score=Decimal("4.00"), submitted_at=timezone.now())
        from .test_scoring import fill

        fill(self.rater(ready, A.SUPERVISOR, self.erh), [4] * 12)
        waiting = self.period(self.n[1])  # semestral, window still open
        included, skipped = results.bulk_candidates(self.hrp, "compute")
        self.assertIn(ready, included)
        self.assertIn(waiting, [p for p, _ in skipped])
        done, failed = results.bulk_run(self.hrp, self.hrp.user, "compute", [ready.pk])
        self.assertEqual((done, failed), (1, []))
        ready.refresh_from_db()
        self.assertEqual(ready.status, P.UNDER_REVIEW)

    def test_release_all_needs_an_hr_administrator_and_skips_unscreened(self):
        p = self.computed()
        results.review(self.cn, self.cn.user, p, True)
        with self.assertRaises(ValidationError):
            results.bulk_run(self.hrp, self.hrp.user, "release", [p.pk])
        included, skipped = results.bulk_candidates(self.hra, "release")
        self.assertIn(p, [x for x, _ in skipped])  # a comment waits to be screened
        self.client.force_login(self.hrp.user)
        self.assertEqual(self.client.get(reverse("performance:periods_bulk", args=["release"])).status_code, 403)
        self.client.force_login(self.hra.user)
        page = self.client.get(reverse("performance:periods_bulk", args=["release"]))
        self.assertContains(page, "Comments are waiting to be screened")

    def test_own_period_is_never_listed(self):
        mine = self.period(self.hrp, window=False, kind=P.MONTH1)
        included, skipped = results.bulk_candidates(self.hrp, "compute")
        self.assertNotIn(mine, included + [p for p, _ in skipped])


class FinalDecisionTests(ComputedBase):
    def test_r7_needs_the_motion_for_reconsideration_answer(self):
        crit = DeductionCriterion.objects.get(code="R7")
        args = (self.erh, self.erh.user, self.n[0], crit, TODAY - timedelta(days=3), "Final decision",
                Decimal("0.50"))
        with self.assertRaises(ValidationError):
            dd.file(*args, evidence_ref="memo", final_ref="Decision 02")
        with self.assertRaises(ValidationError):
            dd.file(*args, evidence_ref="memo", final_ref="Decision 02", mr_status="PENDING")
        d = dd.file(*args, evidence_ref="memo", final_ref="Decision 02", mr_status="DENIED")
        self.assertEqual(d.get_mr_status_display(), "A Motion for Reconsideration was filed and denied")

    def file_r7(self, who, today, mr_status, received_on=None):
        """Fixed dates (Oct 2026, no holidays unless a test adds one) so the result never depends on the run day."""
        return dd.file(self.erh, self.erh.user, who, DeductionCriterion.objects.get(code="R7"),
                       today - timedelta(days=30), "Final decision", Decimal("0.50"), evidence_ref="memo",
                       final_ref="Decision 03", mr_status=mr_status, received_on=received_on, today=today)

    def test_none_filed_waits_for_the_15_day_period(self):
        """Owner decisions 2026-12-06 (4B) and 2026-12-07 (4 = A): neither an MR nor an appeal within 15 days."""
        wed = date(2026, 10, 21)
        with self.assertRaises(ValidationError):  # no date received
            self.file_r7(self.n[0], wed, "NONE")
        with self.assertRaises(ValidationError):  # in the future
            self.file_r7(self.n[0], wed, "NONE", wed + timedelta(days=1))
        with self.assertRaises(ValidationError) as cm:  # Oct 6 + 15 = Oct 21: still open
            self.file_r7(self.n[0], wed, "NONE", date(2026, 10, 6))
        self.assertIn("Motion for Reconsideration or an appeal until Oct 21, 2026", str(cm.exception))
        d = self.file_r7(self.n[0], wed, "NONE", date(2026, 10, 5))
        self.assertEqual(d.decision_received_on, date(2026, 10, 5))

    def test_last_day_on_a_weekend_or_holiday_moves_to_the_next_working_day(self):
        """BDH-ADM-HR-04 Rev 2 §5.8. Oct 3 + 15 = Sun Oct 18 -> Mon Oct 19; a holiday on Oct 19 -> Tue Oct 20."""
        self.assertEqual(dd.remedy_last_day(date(2026, 10, 3)), date(2026, 10, 19))
        with self.assertRaises(ValidationError):
            self.file_r7(self.n[0], date(2026, 10, 19), "NONE", date(2026, 10, 3))
        Holiday.objects.create(date=date(2026, 10, 19), name="Made-up holiday", created_by=self.hra.user)
        self.assertEqual(dd.remedy_last_day(date(2026, 10, 3)), date(2026, 10, 20))
        with self.assertRaises(ValidationError):
            self.file_r7(self.n[1], date(2026, 10, 20), "NONE", date(2026, 10, 3))
        self.file_r7(self.n[1], date(2026, 10, 21), "NONE", date(2026, 10, 3))

    def test_cosp_mr_denial_is_final_without_a_date(self):
        """Rev 2 §7.9.2: the COH's denial of a COSP employee's MR is final (COSP IRR remedies to be confirmed)."""
        self.assertEqual(self.n[0].employment_status, "COSP")
        d = self.file_r7(self.n[0], date(2026, 10, 21), "DENIED")
        self.assertIsNone(d.decision_received_on)

    def test_regular_mr_denial_waits_for_the_appeal_period(self):
        """Rev 2 §7.8.1, §7.9.1: after a denied MR, a regular employee may still appeal to the CSC within 15 days."""
        reg = person("finreg", section=self.nursing, unit=self.er, status="REGULAR")
        wed = date(2026, 10, 21)
        with self.assertRaises(ValidationError) as cm:
            self.file_r7(reg, wed, "DENIED")
        self.assertIn("resolution denying the MR", str(cm.exception))
        with self.assertRaises(ValidationError):
            self.file_r7(reg, wed, "DENIED", date(2026, 10, 6))
        d = self.file_r7(reg, wed, "DENIED", date(2026, 10, 5))
        self.assertEqual(d.get_mr_status_display(), "A Motion for Reconsideration was filed and denied")

    def test_appeal_decided_with_finality_counts_at_once(self):
        reg = person("finapp", section=self.nursing, unit=self.er, status="REGULAR")
        d = self.file_r7(reg, date(2026, 10, 21), "APPEAL", date(2026, 10, 20))
        self.assertIsNone(d.decision_received_on)  # no waiting period: the appeal was decided with finality

    def test_other_criteria_ignore_it(self):
        d = dd.file(self.erh, self.erh.user, self.n[0], DeductionCriterion.objects.get(code="R1"),
                    TODAY - timedelta(days=3), "t", Decimal("0.50"), evidence_ref="memo", mr_status="DENIED")
        self.assertEqual(d.mr_status, "")
