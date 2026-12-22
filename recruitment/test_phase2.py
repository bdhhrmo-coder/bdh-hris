"""Recruitment Phase 2 (CLAUDE.md §29): Notice of Vacancy, applicants and applications. Made-up data only."""

from datetime import date, timedelta

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import RoleAssignment as R
from auditlog.aggregation import audit_rows
from homepage.kpis import waiting_for_me

from . import applications as AP
from . import postings as PQ
from . import requests as Q
from .models import Applicant, Application as A, RecruitmentRequest as RR, VacancyPosting as VP
from .tests import F01, RCast

TODAY = None


def cosp_request(c, filed=True):
    data = dict(F01, area=Q.area_key(c.lab), position_title="Laboratory Aide", workers_needed="2",
                duration_months="6", funding=RR.FUND_PGP, duties="Specimen runs", nature=RR.NATURE_ADDITIONAL,
                justification="Night shift is short.", education_req="High school graduate")
    r = Q.file_request(c.labhead, c.labhead.user, RR.COSP, data)
    Q.act(c.ao, c.ao.user, r, "recommend")
    Q.act(c.coh, c.coh.user, r, "approve")
    if filed:
        Q.mark_filed(c.hrp, c.hrp.user, r)
    r.refresh_from_db()
    return r


def notice_data(r, **kw):
    today = timezone.localdate()
    data = PQ.prefill(r)
    data.update(posted_on=today, closing_date=today + timedelta(days=14), vacancies=2, salary="15,000.00 / month")
    data.update(kw)
    return data


def approved_notice(c, **kw):
    r = cosp_request(c)
    p = PQ.create(c.hrp, c.hrp.user, r, notice_data(r, **kw), submit=True)
    PQ.decide(c.coh, c.coh.user, p, "approve")
    p.refresh_from_db()
    return p


PERSON = {"surname": "Santos", "first_name": "Ana", "middle_name": "Reyes", "birth_date": "1995-05-05",
          "mobile": "0917 000 0001", "email": "ana.sample@example.com", "address": "Sample St."}


class NoticeTests(TestCase):
    def setUp(self):
        self.c = RCast()

    def test_only_a_finished_request_is_posted(self):
        c = self.c
        r = cosp_request(c, filed=False)
        self.assertFalse(PQ.request_ready(r))  # approved but not yet filed by HR
        with self.assertRaises(ValidationError):
            PQ.create(c.hrp, c.hrp.user, r, notice_data(r))
        Q.mark_filed(c.hrp, c.hrp.user, r)
        r.refresh_from_db()
        self.assertEqual(PQ.ready_requests(), [r])
        p = PQ.create(c.hrp, c.hrp.user, r, notice_data(r))
        self.assertEqual(p.vacancy_id, f"VAC-{timezone.localdate().year}-001")
        self.assertEqual(p.status, VP.DRAFT)
        self.assertFalse(PQ.request_ready(r))  # one live notice per request
        with self.assertRaises(ValidationError):
            PQ.create(c.hrp, c.hrp.user, r, notice_data(r))
        with self.assertRaises(ValidationError):  # only HR prepares
            PQ.create(c.labhead, c.labhead.user, r, notice_data(r))

    def test_checks_and_short_period_warning(self):
        c = self.c
        r = cosp_request(c)
        today = timezone.localdate()
        with self.assertRaises(ValidationError):  # more vacancies than approved
            PQ.create(c.hrp, c.hrp.user, r, notice_data(r, vacancies=3))
        with self.assertRaises(ValidationError):  # deadline before the start
            PQ.create(c.hrp, c.hrp.user, r, notice_data(r, closing_date=today - timedelta(days=1)))
        with self.assertRaises(ValidationError):  # no document ticked
            PQ.create(c.hrp, c.hrp.user, r, notice_data(r, documents=[], other_documents=""))
        p = PQ.create(c.hrp, c.hrp.user, r, notice_data(r, closing_date=today + timedelta(days=9)))
        self.assertIn("10 calendar days", PQ.short_warning(p))  # warned, never blocked
        PQ.update(c.hrp, c.hrp.user, p, notice_data(r, closing_date=today + timedelta(days=14)), submit=True)
        p.refresh_from_db()
        self.assertEqual(PQ.short_warning(p), "")
        self.assertEqual(p.status, VP.FOR_APPROVAL)

    def test_coh_approves_or_returns(self):
        c = self.c
        r = cosp_request(c)
        today = timezone.localdate()
        p = PQ.create(c.hrp, c.hrp.user, r, notice_data(r, posted_on=today - timedelta(days=2)), submit=True)
        self.assertFalse(PQ.may_approve(c.ao, c.ao.user, p))
        self.assertEqual(PQ.waiting_count(c.coh, c.coh.user), 1)
        self.assertIn(("Notices of Vacancy", 1, "recruitment:postings"), waiting_for_me(c.coh, c.coh.user))
        with self.assertRaises(ValidationError):
            PQ.decide(c.coh, c.coh.user, p, "return", "")
        PQ.decide(c.coh, c.coh.user, p, "return", "Add the salary.")
        p.refresh_from_db()
        self.assertEqual(p.status, VP.RETURNED)
        self.assertTrue(PQ.may_edit(c.hradmin, p))
        PQ.update(c.hrp, c.hrp.user, p, notice_data(r, posted_on=today - timedelta(days=2)), submit=True)
        PQ.decide(c.coh, c.coh.user, p, "approve")
        p.refresh_from_db()
        self.assertEqual(p.status, VP.APPROVED)
        self.assertEqual(p.posted_on, today)  # approved after the start date: starts on approval
        self.assertTrue(PQ.is_open(p))
        self.assertTrue(PQ.phase(p).startswith("Open until"))
        self.assertTrue(PQ.phase(p, p.closing_date + timedelta(days=1)).startswith("Closed"))
        self.assertTrue(p.actions.filter(action="start_moved").exists())

    def test_coh_never_approves_own_and_hr_admin_cancels(self):
        c = self.c
        R.objects.create(employee=c.coh, role=R.HR_PROCESSOR)
        r = cosp_request(c)
        p = PQ.create(c.coh, c.coh.user, r, notice_data(r), submit=True)
        self.assertFalse(PQ.may_approve(c.coh, c.coh.user, p))
        self.assertFalse(PQ.may_cancel(c.hrp, p))
        with self.assertRaises(ValidationError):
            PQ.cancel(c.hradmin, c.hradmin.user, p, "")
        PQ.cancel(c.hradmin, c.hradmin.user, p, "Post merged with another.")
        p.refresh_from_db()
        self.assertEqual(p.status, VP.CANCELLED)
        self.assertTrue(PQ.request_ready(r))  # may be posted again

    def test_audit_rows(self):
        c = self.c
        approved_notice(c)
        acts = [x["action"] for x in audit_rows() if x["module"] == "Recruitment"]
        self.assertIn("Notice of Vacancy: Approved (COH)", acts)


class ApplicationTests(TestCase):
    def setUp(self):
        self.c = RCast()
        self.p = approved_notice(self.c)

    def receive(self, who=None, **kw):
        who = who or self.c.hrp
        args = {"received_on": timezone.localdate(), "how": "EMAIL", "applicant_data": dict(PERSON)}
        args.update(kw)
        return AP.receive(who, who.user, self.p, **args)

    def test_receive_numbers_and_late_flag(self):
        app = self.receive()
        self.assertEqual(app.control_no, f"{timezone.localdate().year}-0001")
        self.assertFalse(app.late)
        self.assertEqual(app.status, A.RECEIVED)
        late = self.receive(applicant_data=dict(PERSON, first_name="Ben", email="ben@example.com", mobile=""),
                            received_on=self.p.posted_on - timedelta(days=1))
        self.assertTrue(late.late)  # flagged, not refused
        with self.assertRaises(ValidationError):  # future date
            self.receive(received_on=timezone.localdate() + timedelta(days=1))

    def test_duplicate_warning(self):
        first = self.receive()
        other = approved_notice(self.c)
        for change in ({}, {"first_name": "Anna", "birth_date": "1990-01-01", "mobile": ""},
                       {"first_name": "Anna", "birth_date": "1990-01-01", "email": "", "mobile": "+63 917-000-0001"}):
            with self.assertRaises(ValidationError) as cm:
                AP.receive(self.c.hrp, self.c.hrp.user, other, timezone.localdate(), "IN_PERSON",
                           applicant_data=dict(PERSON, **change))
            self.assertEqual(cm.exception.duplicates, [first.applicant])
        again = AP.receive(self.c.hrp, self.c.hrp.user, other, timezone.localdate(), "IN_PERSON",
                           applicant=first.applicant)
        self.assertEqual(Applicant.objects.count(), 1)
        self.assertEqual(again.applicant, first.applicant)
        with self.assertRaises(ValidationError):  # one application per notice
            AP.receive(self.c.hrp, self.c.hrp.user, other, timezone.localdate(), "EMAIL", applicant=first.applicant)
        twin = AP.receive(self.c.hrp, self.c.hrp.user, other, timezone.localdate(), "EMAIL",
                          applicant_data=dict(PERSON, email="twin@example.com", mobile=""), confirm_new=True)
        self.assertNotEqual(twin.applicant, first.applicant)

    def test_checklist_status_and_notices(self):
        app = self.receive()
        keys = [k for k, _ in self.p.checklist_items()]
        values = {k: A.DOC_COMPLETE for k in keys}
        values[keys[1]] = A.DOC_INCOMPLETE
        due = timezone.localdate() + timedelta(days=5)
        app = AP.set_checklist(self.c.hrp, self.c.hrp.user, app, values, due)
        self.assertEqual(app.status, A.INCOMPLETE)
        self.assertEqual(app.complete_by, due)
        text = dict((k, t) for k, _, t in AP.notices(app))
        self.assertIn(app.control_no, text["received"])
        self.assertIn(dict(self.p.checklist_items())[keys[1]], text["incomplete"])
        self.assertIn(due.strftime("%B %d, %Y"), text["incomplete"])
        values[keys[1]] = A.DOC_NA
        app = AP.set_checklist(self.c.hrp, self.c.hrp.user, app, values)
        self.assertEqual(app.status, A.COMPLETE)
        self.assertIsNone(app.complete_by)
        self.assertEqual([k for k, _, _ in AP.notices(app)], ["received"])

    def test_who_encodes_and_own_application(self):
        c = self.c
        with self.assertRaises(ValidationError):  # the AO views, never encodes
            self.receive(who=c.ao)
        self.receive(who=c.sec)  # the HRMPSB secretariat encodes
        self.assertTrue(AP.sees_applicants(c.coh))
        self.assertFalse(AP.sees_applicants(c.labhead))
        with self.assertRaises(ValidationError):  # nobody encodes their own application
            self.receive(applicant_data=dict(PERSON, first_name="Own", email="own@example.com", employee=c.hrp))

    def test_withdraw_needs_reason_and_keep_until(self):
        app = self.receive()
        with self.assertRaises(ValidationError):
            AP.withdraw(self.c.hrp, self.c.hrp.user, app, "")
        AP.withdraw(self.c.hrp, self.c.hrp.user, app, "Letter of withdrawal received.")
        app.refresh_from_db()
        self.assertEqual(app.status, A.WITHDRAWN)
        AP.undo_withdraw(self.c.hrp, self.c.hrp.user, app, "Entered by mistake.")
        app.refresh_from_db()
        self.assertEqual(app.status, A.RECEIVED)
        self.assertEqual(AP.keep_until(app.applicant), self.p.closing_date.replace(year=self.p.closing_date.year + 3))
        acts = [x for x in audit_rows() if x["action"].startswith("Application:")]
        self.assertTrue(acts)
        self.assertFalse(any("Santos" in x["detail"] for x in acts))  # no applicant names in the Audit Log


class Phase2PageTests(TestCase):
    def setUp(self):
        self.c = RCast()

    def test_flow_through_pages(self):
        c = self.c
        r = cosp_request(c)
        self.client.force_login(c.hrp.user)
        self.assertContains(self.client.get(reverse("recruitment:postings")), "Prepare notice")
        page = self.client.get(reverse("recruitment:posting_new") + f"?request={r.pk}")
        self.assertContains(page, "High school graduate")  # education from the request
        today = timezone.localdate()
        data = {"request": r.pk, "position_title": "Laboratory Aide", "vacancies": "2", "qs_education": "HS",
                "how_to_apply": "In person.", "documents": ["letter", "pds"], "posted_on": today.isoformat(),
                "closing_date": (today + timedelta(days=14)).isoformat(), "send": "1"}
        resp = self.client.post(reverse("recruitment:posting_new"), data)
        p = VP.objects.get()
        self.assertRedirects(resp, reverse("recruitment:posting", args=[p.pk]))
        self.assertEqual(p.status, VP.FOR_APPROVAL)
        self.assertEqual(self.client.get(reverse("recruitment:posting_print", args=[p.pk])).status_code, 404)
        self.client.force_login(c.coh.user)
        self.assertContains(self.client.get(reverse("recruitment:posting", args=[p.pk])), "Your step: COH")
        self.client.post(reverse("recruitment:posting_act", args=[p.pk]), {"what": "approve"})
        page = self.client.get(reverse("recruitment:posting_print", args=[p.pk]))
        self.assertContains(page, "NOTICE OF VACANCY")
        self.assertContains(page, "BDH-ADM-HR-01F02")
        self.assertContains(page, "Digitally approved")
        self.client.force_login(c.sec.user)
        resp = self.client.post(reverse("recruitment:receive", args=[p.pk]), dict(
            PERSON, received_on=today.isoformat(), received_how="IN_PERSON"))
        app = A.objects.get()
        self.assertRedirects(resp, reverse("recruitment:application", args=[app.pk]))
        page = self.client.get(reverse("recruitment:application", args=[app.pk]))
        self.assertContains(page, "Copy text")
        self.client.post(reverse("recruitment:application_act", args=[app.pk]),
                         {"what": "checklist", "doc_letter": "C", "doc_pds": "I"})
        app.refresh_from_db()
        self.assertEqual(app.status, A.INCOMPLETE)
        # a second application by the same person on another notice: duplicate shown, then picked
        self.assertContains(self.client.get(reverse("recruitment:applicants") + "?q=Santos"), app.control_no)
        resp = self.client.post(reverse("recruitment:receive", args=[p.pk]), dict(
            PERSON, received_on=today.isoformat(), received_how="EMAIL"))
        self.assertContains(resp, "Possible duplicate")
        self.client.force_login(c.ao.user)  # views, no encoding
        self.assertEqual(self.client.get(reverse("recruitment:application", args=[app.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("recruitment:receive", args=[p.pk])).status_code, 403)
        self.client.force_login(c.labhead.user)
        self.assertEqual(self.client.get(reverse("recruitment:application", args=[app.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse("recruitment:posting", args=[p.pk])).status_code, 403)
