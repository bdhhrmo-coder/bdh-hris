"""Owner decisions of 2026-12-01 on raters' names: 1A (identified raters visible to
HR staff; peers' and subordinates' names hidden; COH approves access), 1a (access
until the period is Final), 1b (HR Processors and HR Administrators), 2A (due-process
disclosure: HR files, COH decides, HR releases in writing). All data made up."""

from django.core.exceptions import ValidationError
from django.urls import reverse

from auditlog.aggregation import audit_rows

from . import name_access as na
from .models import EvaluationPeriod as P, NameAccess, RaterAssignment as A
from .test_scoring import ScoringBase
from .availability import disable_after_tests as tearDownModule, enable_for_tests as setUpModule  # noqa: F401 (module switched on for its tests)


class NameAccessTests(ScoringBase):
    def setUp(self):
        super().setUp()
        self.p = self.period(self.n[0])
        self.sup = self.rater(self.p, A.SUPERVISOR, self.erh)
        self.peer = self.rater(self.p, A.PEER, self.n[3])

    def page(self, who):
        self.client.force_login(who.user)
        html = self.client.get(reverse("performance:period", args=[self.p.pk])).content.decode()
        return html.split("<h2 class=\"mt-0\">Raters</h2>")[1].split("</table>")[0]  # the raters table only

    def test_hr_processor_sees_the_supervisor_but_not_the_peer(self):
        html = self.page(self.hrp)
        self.assertIn(self.erh.full_name, html)
        self.assertNotIn(self.n[3].full_name, html)
        self.assertIn("Peer 1", html)

    def test_coh_approval_opens_names_for_the_requester_only(self):
        req = na.request_access(self.hrp, self.hrp.user, self.p, "Checking a flagged form")
        self.assertIn(req, na.waiting_for_coh(self.coh))
        with self.assertRaises(ValidationError):
            na.decide(self.hra, self.hra.user, req, True)  # only the COH decides
        na.decide(self.coh, self.coh.user, req, True)
        self.assertTrue(na.has_access(self.hrp, self.p))
        self.assertFalse(na.has_access(self.hra, self.p))
        self.assertIn(self.n[3].full_name, self.page(self.hrp))
        self.assertNotIn(self.n[3].full_name, self.page(self.hra))

    def test_access_ends_when_the_period_is_final(self):
        req = na.request_access(self.hrp, self.hrp.user, self.p, "Reason")
        na.decide(self.coh, self.coh.user, req, True)
        P.objects.filter(pk=self.p.pk).update(status=P.FINAL)
        self.p.refresh_from_db()
        self.assertFalse(na.has_access(self.hrp, self.p))
        with self.assertRaises(ValidationError):
            na.request_access(self.hra, self.hra.user, self.p, "Reason")

    def test_denial_needs_a_reason_and_non_hr_cannot_ask(self):
        req = na.request_access(self.hrp, self.hrp.user, self.p, "Reason")
        with self.assertRaises(ValidationError):
            na.decide(self.coh, self.coh.user, req, False, "")
        na.decide(self.coh, self.coh.user, req, False, "Not needed")
        self.assertFalse(na.has_access(self.hrp, self.p))
        with self.assertRaises(ValidationError):
            na.request_access(self.erh, self.erh.user, self.p, "Reason")

    def test_disclosure_route_and_audit_rows(self):
        self.peer.status = A.SUBMITTED
        self.peer.save()
        req = na.request_disclosure(self.hra, self.hra.user, self.p, "The employee, for the contest",
                                    "Contest 1", "Due process")
        self.assertEqual(na.disclosed_names(self.hra, req), [])  # nothing before the COH decides
        na.decide(self.coh, self.coh.user, req, True)
        req.refresh_from_db()
        self.assertEqual(na.disclosed_names(self.hra, req), [("Peer", self.n[3].full_name)])
        self.assertEqual(na.disclosed_names(self.erh, req), [])
        na.mark_released(self.hra, self.hra.user, req, "Nurse A")
        req.refresh_from_db()
        self.assertEqual(req.released_to, "Nurse A")
        actions = {r["action"] for r in audit_rows(module="Performance")}
        self.assertTrue({"Disclosure of raters' names requested (due process)",
                         "Disclosure of raters' names approved by the COH",
                         "Raters' names released in writing"} <= actions)
        self.assertFalse(any(self.n[3].full_name in r["detail"] for r in audit_rows(module="Performance")))

    def test_coh_decides_on_the_reviews_page(self):
        req = na.request_access(self.hrp, self.hrp.user, self.p, "Reason")
        self.client.force_login(self.coh.user)
        self.assertIn("Requests for raters", self.client.get(reverse("performance:reviews")).content.decode())
        self.client.post(reverse("performance:reviews"), {"what": "names_ok", "request": req.pk, "note": ""})
        req.refresh_from_db()
        self.assertEqual(req.status, NameAccess.APPROVED)
