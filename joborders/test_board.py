"""fix-r5 item 3: act from the Job Order boards (office head, AO, GSU/ICTU queue, requester confirmation).
Same buttons as the detail page at that step, same result, reason required for Return / Disapprove / Hold.
Made-up data."""
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.board_actions import acting_for  # noqa: F401  (imported so a rename breaks this test)
from notifications.models import Notification

from . import services
from .models import JobOrder as J, PriorityTarget as P
from .testutil import Cast, service
from .views import action_flags

HX = {"HTTP_HX_REQUEST": "true"}
ROW_KEYS = ("endorse", "approve", "assign", "start", "resume", "done", "hold", "confirm", "return", "reject")


def new_job(c, who, priority=P.MEDIUM):
    data = dict(section=who.sections.first(), service_type=service("Electrical", "REPAIR"), priority=priority,
                location="Room 1", details="Made-up problem.")
    return services.file_job(who, who.user, data)


@override_settings(JOB_ORDER_START_DATE=None, JOB_ORDER_PILOT_SECTIONS=[])
class JobOrderBoardTests(TestCase):
    def setUp(self):
        self.c = Cast()
        self.job = new_job(self.c, self.c.labstaff)

    def get(self, emp, name):
        self.client.force_login(emp.user)
        return self.client.get(reverse(name)).content.decode()

    def post(self, emp, action, board="jon", **extra):
        self.client.force_login(emp.user)
        return self.client.post(reverse("joborders:act", args=[self.job.pk]),
                                {"action": action, "board": board, **extra}, **HX)

    def shown(self, html):
        return {k for k in ROW_KEYS if f'name="action" value="{k}"' in html}

    def expected(self, emp):
        f = action_flags(emp, self.job)
        return {k for k in ROW_KEYS if f[k]}

    def test_rows_show_exactly_the_detail_page_actions_at_each_step(self):
        c = self.c
        self.assertEqual(self.shown(self.get(c.labhead, "joborders:approvals")), self.expected(c.labhead))
        self.assertEqual(self.expected(c.labhead), {"endorse", "return", "reject"})
        self.assertEqual(self.shown(self.get(c.ao, "joborders:approvals")), set())  # not the AO's step yet
        self.post(c.labhead, "endorse")
        self.job.refresh_from_db()
        self.assertEqual(self.shown(self.get(c.ao, "joborders:approvals")), self.expected(c.ao))
        self.assertEqual(self.expected(c.ao), {"approve", "return", "reject"})
        self.post(c.ao, "approve", board="joa")
        self.job.refresh_from_db()
        self.assertEqual(self.shown(self.get(c.gsuhead, "joborders:queue")), self.expected(c.gsuhead))
        self.assertIn("assign", self.expected(c.gsuhead))

    def test_whole_route_from_the_rows_matches_the_service_route(self):
        c = self.c
        self.post(c.labhead, "endorse")
        self.post(c.ao, "approve", board="joa")
        r = self.post(c.gsuhead, "assign", board="joq1", technician=c.tech.pk)
        self.assertContains(r, f"Assigned {self.job.reference}.")
        self.post(c.tech, "start", board="joq2")
        r = self.post(c.tech, "hold", board="joq2", notes="", requisition_no="")
        self.assertContains(r, "Nothing was changed.")                 # hold needs a reason
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, J.IN_PROGRESS)
        self.post(c.tech, "hold", board="joq2", notes="Waiting for made-up parts", requisition_no="27-0001")
        self.post(c.tech, "resume", board="joq2")
        r = self.post(c.tech, "done", board="joq2", notes="Replaced the made-up breaker.")
        self.assertContains(r, f"Marked done {self.job.reference}.")
        html = self.get(c.labstaff, "joborders:mine")                # requester confirmation board
        self.assertIn(f"Confirm and close {self.job.reference}?", html)
        self.post(c.labstaff, "confirm", board="jom2")
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, J.CLOSED)
        self.assertEqual([a.action for a in self.job.actions.all()],
                         ["file", "endorse", "approve", "assign", "start", "hold", "resume", "done", "confirm"])
        self.assertTrue(Notification.objects.filter(recipient=c.labstaff).exists())

    def test_return_and_disapprove_need_a_reason(self):
        for action in ("return", "reject"):
            r = self.post(self.c.labhead, action, notes="")
            self.assertContains(r, "Nothing was changed.")
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, J.FILED)
        r = self.post(self.c.labhead, "reject", notes="Made-up: not a GSU job.")
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, J.REJECTED)
        self.assertContains(r, f"Disapproved {self.job.reference}.")

    def test_high_priority_done_needs_notes_like_the_page(self):
        c = self.c
        self.job = new_job(c, c.labstaff, P.HIGH)
        services.endorse(self.job, c.labhead, c.labhead.user)
        services.approve(self.job, c.ao, c.ao.user)
        services.assign(self.job, c.gsuhead, c.gsuhead.user, c.tech)
        services.start(self.job, c.tech, c.tech.user)
        html = self.get(c.tech, "joborders:queue")
        self.assertIn("required for High and Emergency", html)
        r = self.post(c.tech, "done", board="joq2", notes="")
        self.assertContains(r, "Nothing was changed.")
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, J.IN_PROGRESS)

    def test_requester_never_gets_approval_buttons_on_own_job(self):
        self.assertEqual(self.shown(self.get(self.c.labstaff, "joborders:mine")), set())
        r = self.post(self.c.labstaff, "endorse", board="jom2")
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, J.FILED)
        self.assertContains(r, "Nothing was changed.")
