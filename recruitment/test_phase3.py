"""Recruitment Phase 3 (CLAUDE.md §29B): screening (F03 Parts B and C) and the F01 Hold status.
Made-up data only."""

from datetime import timedelta

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from auditlog.aggregation import audit_rows

from . import applications as AP
from . import postings as PQ
from . import requests as Q
from . import screening as SC
from .models import Application as A, RecruitmentRequest as RR, Screening as S
from .test_phase2 import PERSON, approved_notice, cosp_request, notice_data
from .tests import RCast

ALL_YES = {"education": "Y", "training": "Y", "experience": "Y", "eligibility": "Y",
           "no_case": "Y", "no_relation": "Y", "on_time": "Y"}


def complete(c, app):
    return AP.set_checklist(c.hrp, c.hrp.user, app, {k: A.DOC_COMPLETE for k, _ in app.posting.checklist_items()})


class ScreeningTests(TestCase):
    def setUp(self):
        self.c = RCast()
        self.p = approved_notice(self.c)
        self.app = AP.receive(self.c.hrp, self.c.hrp.user, self.p, timezone.localdate(), "EMAIL",
                              applicant_data=PERSON)

    def test_suggestion_follows_documents_and_answers(self):
        c, app = self.c, self.app
        self.assertEqual(SC.suggested(app, ALL_YES), S.INCOMPLETE)  # documents not yet checked
        app = complete(c, app)
        self.assertEqual(SC.suggested(app, ALL_YES), S.QUALIFIED)
        self.assertEqual(SC.suggested(app, dict(ALL_YES, experience="N")), S.NOT_QUALIFIED)
        self.assertEqual(SC.suggested(app, dict(ALL_YES, no_relation="N")), S.NOT_QUALIFIED)

    def test_qualified_needs_complete_documents_and_all_answers(self):
        c, app = self.c, self.app
        with self.assertRaises(ValidationError):  # documents incomplete
            SC.save(c.sec, c.sec.user, app, dict(ALL_YES, result=S.QUALIFIED, override="Looks fine"))
        app = complete(c, app)
        with self.assertRaises(ValidationError):  # a factor left blank
            SC.save(c.sec, c.sec.user, app, dict(ALL_YES, training="", result=S.QUALIFIED))
        s = SC.save(c.sec, c.sec.user, app, dict(ALL_YES, result=S.QUALIFIED, education_note="BS Biology"))
        self.assertEqual(s.result, S.QUALIFIED)
        self.assertEqual(s.override, "")
        self.assertTrue(app.actions.filter(action="screen").exists())
        texts = dict((k, t) for k, _, t in AP.notices(app))
        self.assertIn("passed the preliminary evaluation", texts["result"])

    def test_not_qualified_needs_reason_and_overrides_need_a_remark(self):
        c, app = self.c, complete(self.c, self.app)
        no = dict(ALL_YES, experience="N")
        with self.assertRaises(ValidationError):  # no reason
            SC.save(c.hrp, c.hrp.user, app, dict(no, result=S.NOT_QUALIFIED))
        s = SC.save(c.hrp, c.hrp.user, app, dict(no, result=S.NOT_QUALIFIED, reason="Lacks 1 year of experience."))
        self.assertIn("Lacks 1 year", dict((k, t) for k, _, t in AP.notices(app))["result"])
        with self.assertRaises(ValidationError):  # Qualified despite a No, without a remark
            SC.save(c.hrp, c.hrp.user, app, dict(no, result=S.QUALIFIED))
        s = SC.save(c.hrp, c.hrp.user, app, dict(no, result=S.QUALIFIED, override="Service record arrived late."))
        self.assertEqual(s.result, S.QUALIFIED)
        self.assertEqual(s.reason, "")
        self.assertTrue(app.actions.filter(action="rescreen").exists())

    def test_posting_period_answer_against_the_dates(self):
        c = self.c
        late = AP.receive(c.hrp, c.hrp.user, self.p, self.p.posted_on - timedelta(days=1), "MAIL",
                          applicant_data=dict(PERSON, surname="Cruz", email="cruz@example.com", mobile="0917 000 0009"))
        late = complete(c, late)
        self.assertEqual(SC.initial(late)["on_time"], S.NO)
        with self.assertRaises(ValidationError):  # Yes while the dates say late: remark needed
            SC.save(c.hrp, c.hrp.user, late, dict(ALL_YES, result=S.QUALIFIED))
        s = SC.save(c.hrp, c.hrp.user, late, dict(ALL_YES, result=S.QUALIFIED, override="Date stamp error; "
                                                   "received on the first day."))
        self.assertTrue(s.override)

    def test_who_screens(self):
        c, app = self.c, complete(self.c, self.app)
        for who in (c.ao, c.coh, c.labhead):
            self.assertFalse(SC.may_screen(who, app))
            with self.assertRaises(ValidationError):
                SC.save(who, who.user, app, dict(ALL_YES, result=S.QUALIFIED))
        AP.withdraw(c.hrp, c.hrp.user, app, "Letter of withdrawal")
        app.refresh_from_db()
        self.assertFalse(SC.may_screen(c.hrp, app))

    def test_pages_counts_print_and_audit(self):
        c, app = self.c, complete(self.c, self.app)
        self.client.force_login(c.sec.user)
        page = self.client.get(reverse("recruitment:application", args=[app.pk]))
        self.assertContains(page, "Preliminary evaluation")
        self.assertContains(page, self.p.qs_education.splitlines()[0] if self.p.qs_education else "Education")
        resp = self.client.post(reverse("recruitment:application_act", args=[app.pk]),
                                dict(ALL_YES, what="screen", result=S.NOT_QUALIFIED))  # no reason: refused
        self.assertFalse(S.objects.filter(application=app).exists())
        page = self.client.get(reverse("recruitment:application", args=[app.pk]))
        self.assertContains(page, 'value="NOT_QUALIFIED"')  # answers kept after a refusal
        self.client.post(reverse("recruitment:application_act", args=[app.pk]),
                         dict(ALL_YES, what="screen", result=S.QUALIFIED))
        self.assertEqual(app.__class__.objects.get(pk=app.pk).screening.result, S.QUALIFIED)
        detail = self.client.get(reverse("recruitment:posting", args=[self.p.pk]))
        self.assertContains(detail, "<strong>1</strong> qualified")
        pr = self.client.get(reverse("recruitment:screening_print", args=[app.pk]))
        self.assertContains(pr, "BDH-ADM-HR-01F03")
        self.assertContains(pr, "QUALIFIED")
        self.client.force_login(c.labhead.user)  # section heads see no applicant data
        self.assertEqual(self.client.get(reverse("recruitment:screening_print", args=[app.pk])).status_code, 403)
        rows = [r for r in audit_rows() if r["action"] == "Application: Screened (F03)"]
        self.assertTrue(rows)
        self.assertFalse(any(PERSON["surname"] in str(r) for r in rows))


class HoldTests(TestCase):
    def setUp(self):
        self.c = RCast()

    def test_hold_and_release(self):
        c = self.c
        r = cosp_request(c, filed=False)
        self.assertTrue(Q.may_hold(c.hradmin, c.hradmin.user, r))
        self.assertFalse(Q.may_hold(c.labhead, c.labhead.user, r))  # HR only
        with self.assertRaises(ValidationError):
            Q.hold(c.hradmin, c.hradmin.user, r, "")
        Q.hold(c.hradmin, c.hradmin.user, r, "Funds under review.")
        r.refresh_from_db()
        self.assertEqual((r.status, r.held_from), (RR.ON_HOLD, RR.APPROVED))
        self.assertFalse(Q.may_mark_filed(c.hrp, c.hrp.user, r))
        self.assertEqual(Q.waiting_count(c.hrp, c.hrp.user), 0)
        self.assertEqual(Q.stage_text(r), "On hold (HR)")
        self.assertTrue(Q.may_cancel(c.labhead, r))  # the filer can still cancel
        with self.assertRaises(ValidationError):
            Q.release(c.hrp, c.hrp.user, r, "")
        Q.release(c.hrp, c.hrp.user, r, "Funds confirmed.")
        r.refresh_from_db()
        self.assertEqual((r.status, r.held_from), (RR.APPROVED, ""))
        Q.mark_filed(c.hrp, c.hrp.user, r)

    def test_hold_blocks_the_notice_and_is_refused_once_posted(self):
        c = self.c
        r = cosp_request(c)
        Q.hold(c.hrp, c.hrp.user, r, "Wait for the new budget.")
        r.refresh_from_db()
        self.assertFalse(PQ.request_ready(r))
        with self.assertRaises(ValidationError):
            PQ.create(c.hrp, c.hrp.user, r, notice_data(r))
        Q.release(c.hradmin, c.hradmin.user, r, "Budget released.")
        r.refresh_from_db()
        self.assertEqual(r.status, RR.FILED)
        PQ.create(c.hrp, c.hrp.user, r, notice_data(r))
        self.assertFalse(Q.may_hold(c.hradmin, c.hradmin.user, r))  # a notice exists

    def test_not_before_coh_approval_and_page(self):
        c = self.c
        data = cosp_request.__globals__["F01"]
        r = Q.file_request(c.labhead, c.labhead.user, RR.COSP, dict(
            data, area=Q.area_key(c.lab), position_title="Laboratory Aide", workers_needed="1",
            duration_months="6", funding=RR.FUND_PGP, duties="Runs", nature=RR.NATURE_ADDITIONAL,
            justification="Short."))
        self.assertFalse(Q.may_hold(c.hradmin, c.hradmin.user, r))  # still in the chain
        Q.act(c.ao, c.ao.user, r, "recommend")
        Q.act(c.coh, c.coh.user, r, "approve")
        self.client.force_login(c.hradmin.user)
        url = reverse("recruitment:request", args=[r.pk])
        self.assertContains(self.client.get(url), "Put on hold")
        self.client.post(reverse("recruitment:request_act", args=[r.pk]), {"what": "hold", "remark": "Pending memo."})
        r.refresh_from_db()
        self.assertEqual(r.status, RR.ON_HOLD)
        page = self.client.get(url)
        self.assertContains(page, "Pending memo.")
        self.assertContains(page, "Take off hold")
