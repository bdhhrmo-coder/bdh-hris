"""fix-r3 item 3 (owner decision 6 = A, 2026-12-07): HR records the Capitol's decision on a regular leave:
approved (days stay deducted, form stays printable), returned for correction or disapproved (days given back).
Labels only for the two old actions; stored codes unchanged. Made-up people only."""

from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from auditlog.aggregation import ACTION_LABELS
from notifications.models import Notification

from .models import LeaveApplication as A
from .permissions import may_print_csc6, print_wait_reason
from .tests import RoutingTests

TODAY = timezone.localdate()


class CapitolDecisionTests(TestCase):
    setUp = RoutingTests.setUp
    _submit = RoutingTests._submit
    _used = RoutingTests._used
    _to_hr = RoutingTests._to_hr

    def _act(self, username, application, action, notes="", **extra):
        self.client.login(username=username, password="testpass123")
        r = self.client.post(reverse("leave:leave_action", args=[application.pk]),
                             {"action": action, "notes": notes, "next": "detail", **extra})
        application.refresh_from_db()
        return r

    def at_capitol(self):
        a = self._submit(self.employee, self.vl)
        self._to_hr(a)
        self._act("hrleave1", a, "record")
        self._act("aoleave1", a, "review")
        self._act("cohleave1", a, "recommend_capitol")
        self.assertEqual(a.status, A.FOR_CAPITOL_APPROVAL)
        return a

    def test_approved_by_the_capitol_keeps_the_days_and_the_form_printable(self):
        a = self.at_capitol()
        self._act("hrleave1", a, "capitol_approve")  # no date: refused
        self.assertEqual(a.status, A.FOR_CAPITOL_APPROVAL)
        self._act("hrleave1", a, "capitol_approve", capitol_date=str(TODAY + timedelta(days=1)))  # future
        self.assertEqual(a.status, A.FOR_CAPITOL_APPROVAL)
        self._act("hrleave1", a, "capitol_approve", capitol_date=str(TODAY))
        self.assertEqual(a.status, A.APPROVED)
        self.assertEqual(a.status_label, "Approved by the Capitol")
        self.assertEqual(self._used(a), Decimal("-2"))  # still deducted (taken at the HR step)
        self.assertIn(f"Form came back {TODAY:%b %d, %Y}.", a.actions.last().notes)
        self.assertIsNone(print_wait_reason(self.employee, a))
        self.assertTrue(may_print_csc6(self.employee, a))
        self.assertIn("approved by the Capitol", Notification.objects.filter(recipient=self.employee).latest("pk").message)
        self.assertTrue(A.objects.filter(A.counted_q(), pk=a.pk).exists())

    def test_return_and_disapproval_keep_their_effect_with_the_new_wording(self):
        for action, status, label in (("capitol_return", A.RETURNED, "Returned by the Capitol for correction"),
                                      ("capitol_reject", A.REJECTED, "Disapproved by the Capitol")):
            a = self.at_capitol()
            self._act("hrleave1", a, action, "Capitol: made-up remark")
            self.assertEqual(a.status, status)
            self.assertEqual(a.status_label, label)
            self.assertEqual(self._used(a), Decimal("0"))  # days given back, as before
            self.assertIn(label.lower().replace(" the capitol", " the Capitol"),
                          Notification.objects.filter(recipient=self.employee).latest("pk").message)

    def test_detail_page_box_history_and_audit_wording(self):
        a = self.at_capitol()
        self.client.login(username="hrleave1", password="testpass123")
        page = self.client.get(reverse("leave:leave_detail", args=[a.pk]))
        for text in ("Approved by the Capitol", "Returned by the Capitol for correction", "Disapproved by the Capitol",
                     'name="capitol_date"'):
            self.assertContains(page, text)
        self.assertNotContains(page, ">Rejected by the Capitol<")
        self._act("hrleave1", a, "capitol_approve", capitol_date=str(TODAY))
        self.assertEqual(a.actions.last().label, "Approved by the Capitol (recorded by HR)")
        self.assertContains(self.client.get(reverse("leave:leave_detail", args=[a.pk])), "Approved by the Capitol")
        for code in ("capitol_approve", "capitol_return", "capitol_reject"):
            self.assertIn("Capitol", ACTION_LABELS[code])

    def test_only_hr_and_only_at_the_capitol_step(self):
        a = self.at_capitol()
        self.assertEqual(self._act("cohleave1", a, "capitol_approve", capitol_date=str(TODAY)).status_code, 403)
        self.assertEqual(a.status, A.FOR_CAPITOL_APPROVAL)
        b = self._submit(self.employee, self.vl)
        self._to_hr(b)
        self.assertEqual(self._act("hrleave1", b, "capitol_approve", capitol_date=str(TODAY)).status_code, 403)

    def test_cosp_leave_never_shows_the_box(self):
        from .tests import make_employee

        cosp = make_employee("cospcap1", "EMP-C9", employment_status="COSP")
        cosp.sections.add(self.section)
        a = self._submit(cosp, self.cosp_leave, days=Decimal("1"))
        self.assertEqual(a.route, A.ROUTE_COSP)
        self.client.login(username="hrleave1", password="testpass123")
        self.assertNotContains(self.client.get(reverse("leave:leave_detail", args=[a.pk])), "Record the Capitol")
        self.assertIsNone(a.capitol_decision)
