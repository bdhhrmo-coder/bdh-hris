"""Recruitment Phase 4 part 2 (CLAUDE.md §29D): consent and reference check (F17), deliberation (F13), ranking
(F15 / F06) and selection (F07). Made-up data only."""

from datetime import timedelta

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from auditlog.aggregation import audit_rows

from . import applications as AP
from . import assessment as AS
from . import selection as SL
from .models import Application as A, Deliberation as D, ReferenceCheck as RC, Selection as SEL
from .test_phase2 import PERSON, approved_notice
from .test_phase4 import OTHER, qualified
from .tests import RCast

TODAY = timezone.localdate()
T = TODAY.isoformat()
REF = {"reference_name": "Made-up Reference", "relationship": "Former supervisor", "contact_date": T,
       "contact_time": "00:00", "q1": "Confirmed.", "q8": "Yes.", "result": "FAVORABLE"}


class Base(TestCase):
    def setUp(self):
        self.c = RCast()
        self.p = approved_notice(self.c)
        self.a1 = qualified(self.c, self.p, PERSON)
        self.a2 = qualified(self.c, self.p, OTHER)
        c = self.c
        self.chair = AS.add_member(c.hrp, c.hrp.user, self.p, {"name": "Made-up Chair", "role": "CHAIR"})
        self.m1 = AS.add_member(c.hrp, c.hrp.user, self.p, {"name": "Made-up Member One", "role": "MEMBER"})
        self.m2 = AS.add_member(c.hrp, c.hrp.user, self.p, {"name": "Made-up Member Two", "role": "MEMBER"})
        for m in (self.chair, self.m1, self.m2):
            AS.declare(c.hrp, c.hrp.user, m, {"declared_on": T, "has_relationship": "0"})

    def deliberate(self, present=(True, True, False), quorum=True, **kw):
        data = {"held_on": T, "start": "09:00", "venue": "Conference Room", "cut_off": "70.00",
                "at_par": "within 1.00 point", "resolution_no": "01", "resolution_on": T,
                "presiding": str(self.chair.pk), "quorum": "1" if quorum else ""}
        for m, on in zip((self.chair, self.m1, self.m2), present):
            if on:
                data[f"present_{m.pk}"] = "1"
            else:
                data[f"reason_{m.pk}"] = "On leave"
        data.update(kw)
        return SL.save_deliberation(self.c.sec, self.c.sec.user, self.p, data)

    def rank(self, app, rank, total):
        SL.save_rank_line(self.c.sec, self.c.sec.user, self.p,
                          {"application": str(app.pk), "rank": str(rank), "total": total})

    def submitted(self):
        self.deliberate()
        self.rank(self.a1, 1, "88.50")
        self.rank(self.a2, 2, "85.25")
        SL.submit_ranking(self.c.sec, self.c.sec.user, self.p)
        self.p.refresh_from_db()


class ReferenceCheckTests(Base):
    def test_consent_first_then_locked_void_and_resolve(self):
        c, app = self.c, self.a1
        with self.assertRaises(ValidationError):  # F17: do not proceed without consent
            SL.add_reference_check(c.hrp, c.hrp.user, app, REF)
        SL.record_consent(c.hrp, c.hrp.user, app, {"consent_on": T, "consent_record": "F10 in the folder"})
        app.refresh_from_db()
        rc = SL.add_reference_check(c.hrp, c.hrp.user, app, dict(REF, result="CONCERNS", concern="Made-up concern"))
        self.assertEqual(SL.reference_status(app), "concerns")
        with self.assertRaises(ValidationError):
            SL.resolve_concerns(c.hrp, c.hrp.user, rc, "")
        SL.resolve_concerns(c.hrp, c.hrp.user, rc, "HRMPSB found it minor on its deliberation")
        self.assertEqual(SL.reference_status(app), "favorable")
        SL.void_reference_check(c.hrp, c.hrp.user, rc, "Wrong applicant")
        self.assertEqual(SL.reference_status(app), "none")
        SL.withdraw_consent(c.hrp, c.hrp.user, app, {"withdrawn_on": T})
        app.refresh_from_db()
        with self.assertRaises(ValidationError):
            SL.add_reference_check(c.hrp, c.hrp.user, app, REF)
        self.assertEqual(RC.objects.count(), 1)  # nothing deleted

    def test_no_reference_names_in_audit_log(self):
        c = self.c
        SL.record_consent(c.hrp, c.hrp.user, self.a1, {"consent_on": T, "consent_record": "F10"})
        SL.add_reference_check(c.hrp, c.hrp.user, self.a1, REF)
        text = " ".join(f"{r['action']} {r['detail']}" for r in audit_rows())
        self.assertIn("Reference check recorded (F17)", text)
        self.assertNotIn("Made-up Reference", text)


class DeliberationTests(Base):
    def test_no_quorum_blocks_submission(self):
        d = self.deliberate(present=(True, False, False), quorum=False)
        self.rank(self.a1, 1, "88.50")
        self.assertTrue(any("quorum" in e.lower() for e in SL.submit_errors(self.p, d)))
        with self.assertRaises(ValidationError):
            SL.submit_ranking(self.c.sec, self.c.sec.user, self.p)
        self.assertEqual(SL.quorum_count(self.p, d), (1, 3))

    def test_quorum_ticked_without_majority_warns(self):
        d = self.deliberate(present=(True, False, False), quorum=True)
        self.assertTrue(any("only 1 of 3" in w for w in SL.deliberation_warnings(self.p, d)))

    def test_ranking_rules_and_lock(self):
        c = self.c
        self.deliberate()
        with self.assertRaises(ValidationError):
            self.rank(self.a1, 6, "80")
        with self.assertRaises(ValidationError):
            self.rank(self.a1, 1, "101")
        self.rank(self.a1, 1, "80.00")
        self.rank(self.a2, 1, "81.00")
        w = SL.ranking_warnings(SL.deliberation(self.p))
        self.assertTrue(any("Same rank" in x for x in w))
        SL.submit_ranking(c.sec, c.sec.user, self.p)
        with self.assertRaises(ValidationError):  # locked once submitted
            self.rank(self.a1, 2, "80.00")
        # the COH may return it while no selection exists
        with self.assertRaises(ValidationError):
            SL.return_ranking(c.coh, c.coh.user, self.p, "")
        SL.return_ranking(c.coh, c.coh.user, self.p, "Check the totals")
        self.assertEqual(SL.deliberation(self.p).status, D.DRAFT)


class SelectionTests(Base):
    def data(self, app, **kw):
        d = {"application": str(app.pk), "nature": "COSP", "effective_on": (TODAY + timedelta(days=10)).isoformat()}
        d.update(kw)
        return d

    def test_cosp_route_and_not_top_needs_justification(self):
        c = self.c
        self.p.vacancies = 1
        self.p.save(update_fields=["vacancies"])
        self.submitted()
        with self.assertRaises(ValidationError):  # rank 2 without a basis and justification
            SL.prepare(c.hrp, c.hrp.user, self.p, self.data(self.a2))
        with self.assertRaises(ValidationError):
            SL.prepare(c.hrp, c.hrp.user, self.p, self.data(self.a2, basis="DEEP"))
        s = SL.prepare(c.hrp, c.hrp.user, self.p, self.data(self.a2, basis="DEEP", justification="Made-up reason"))
        self.assertEqual(s.basis, SEL.BASIS_DEEP)
        with self.assertRaises(ValidationError):  # one vacancy, already taken
            SL.prepare(c.hrp, c.hrp.user, self.p, self.data(self.a1))
        self.assertFalse(SL.may_approve(c.coh, c.coh.user, s))  # AO first
        self.assertEqual(SL.waiting_count(c.ao, c.ao.user), 1)
        SL.decide(c.ao, c.ao.user, s, "recommend")
        with self.assertRaises(ValidationError):
            SL.decide(c.coh, c.coh.user, s, "return", "")
        SL.decide(c.coh, c.coh.user, s, "return", "Made-up remark")
        s.refresh_from_db()
        self.assertEqual(s.status, SEL.RETURNED)
        SL.edit(c.hrp, c.hrp.user, s, self.data(self.a1))  # switch to the top-ranked one, sent again
        s.refresh_from_db()
        self.assertEqual((s.status, s.basis, s.application_id), (SEL.PREPARED, SEL.BASIS_TOP, self.a1.pk))
        SL.decide(c.ao, c.ao.user, s, "recommend")
        SL.decide(c.coh, c.coh.user, s, "approve")
        s.refresh_from_db()
        self.assertEqual(s.status, SEL.APPROVED)
        with self.assertRaises(ValidationError):  # COSP: no Capitol step
            SL.record_capitol(c.hrp, c.hrp.user, s, "forward", {"on": T})
        keys = [k for k, _, _ in AP.notices(self.a1)]
        self.assertIn("selection", keys)
        self.assertIn("not selected", dict((k, t) for k, _, t in AP.notices(A.objects.get(pk=self.a2.pk)))["selection"])
        stamps = SL.stamps(s)
        self.assertIn("recommended", stamps)
        self.assertIn("approved", stamps)

    def test_prepare_needs_submitted_ranking(self):
        c = self.c
        self.deliberate()
        self.rank(self.a1, 1, "88.50")
        with self.assertRaises(ValidationError):
            SL.prepare(c.hrp, c.hrp.user, self.p, self.data(self.a1))

    def test_checklist_reflects_records(self):
        c = self.c
        self.submitted()
        s = SL.prepare(c.hrp, c.hrp.user, self.p, self.data(self.a1, pre_employment="1"))
        checks = {label: ok for label, ok, _ in SL.checklist(s)}
        self.assertTrue(checks["Applicant meets the Qualification Standards (F03)"])
        self.assertFalse(checks["Reference check completed with favorable result, or concerns resolved (F17)"])
        self.assertTrue(checks["Pre-employment requirements complete (F51, ticked by HR)"])

    def test_pages(self):
        c = self.c
        self.submitted()
        s = SL.prepare(c.hrp, c.hrp.user, self.p, self.data(self.a1))
        self.client.force_login(c.hrp.user)
        for url in (reverse("recruitment:selection", args=[self.p.pk]),
                    reverse("recruitment:references", args=[self.a1.pk]),
                    reverse("recruitment:selection_print", args=[s.pk]),
                    reverse("recruitment:selections")) + tuple(
                reverse("recruitment:deliberation_print", args=[self.p.pk, f]) for f in ("f13", "f15", "f06")):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.client.force_login(c.ao.user)
        r = self.client.get(reverse("recruitment:selections"))
        self.assertContains(r, self.p.vacancy_id)
        self.client.force_login(c.labhead.user)
        self.assertEqual(self.client.get(reverse("recruitment:selection", args=[self.p.pk])).status_code, 403)

    def test_two_vacancies_second_is_top_available(self):
        c = self.c  # the notice has 2 vacancies: after rank 1 is taken, rank 2 is the best still available
        self.submitted()
        SL.prepare(c.hrp, c.hrp.user, self.p, self.data(self.a1))
        s2 = SL.prepare(c.hrp, c.hrp.user, self.p, self.data(self.a2))
        self.assertEqual(s2.basis, SEL.BASIS_TOP)
