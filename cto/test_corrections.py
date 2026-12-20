"""CTO corrections (owner decisions 2026-12-09, Option B; CLAUDE.md §26). Made-up people only."""

from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import RoleAssignment as R
from auditlog.aggregation import audit_rows
from notifications.models import Notification
from orgstructure.models import Section, Unit

from . import corrections as C
from .claims import create_exception_claim
from .models import CTOCarryOverReason, CTOClaim, CTOOpeningReview, CTOReduction
from .opening import add_opening_line
from .tests import make_employee

BEFORE_LOCK = date(2026, 12, 20)
AFTER_LOCK = date(2027, 1, 20)
LOCK = date(2027, 1, 8)


@override_settings(CTO_OPENING_BALANCE_DATE=LOCK)
class Base(TestCase):
    def setUp(self):
        self.lab = Section.objects.get(name="Laboratory Section")
        self.hra = make_employee("cchra", "CC-1", role=R.HR_ADMINISTRATOR)
        self.hra2 = make_employee("cchra2", "CC-2", role=R.HR_ADMINISTRATOR)
        self.ao = make_employee("ccao", "CC-3", role=R.ADMINISTRATIVE_OFFICER)
        self.coh = make_employee("cccoh", "CC-4", role=R.CHIEF_OF_HOSPITAL)
        self.staff = make_employee("ccstaff", "CC-5", section=self.lab)
        self.head = make_employee("cchead", "CC-6", section=self.lab)
        R.objects.create(employee=self.head, role=R.SUPERVISOR, section=self.lab)
        self.line = add_opening_line(self.hra, self.staff, Decimal("3"), date(2026, 10, 5), "Paper CTO card",
                                     self.hra.user, BEFORE_LOCK)


class CorrectionClaimTests(Base):
    def rejected(self):
        return CTOCarryOverReason.objects.create(employee=self.staff, year=2026, reason="Busy month",
                                                 submitted_by=self.head, status=CTOCarryOverReason.REJECTED,
                                                 decided_by=self.coh, decided_at=timezone.now())

    def test_correction_needs_kind_and_reference(self):
        r = self.rejected()
        with self.assertRaises(ValidationError):
            create_exception_claim(self.hra, self.staff, CTOClaim.DUTY_REGULAR, "Fix", self.hra.user,
                                   corrects_reason=r)
        claim = create_exception_claim(self.hra, self.staff, CTOClaim.DUTY_REGULAR, "Fix", self.hra.user,
                                       corrects_reason=r, error_kind=CTOClaim.ERROR_WRONG_DATE,
                                       error_reference="Logbook p. 12")
        self.assertEqual(claim.corrects_reason, r)
        self.assertTrue(claim.actions.filter(action="correction").exists())
        r.refresh_from_db()
        self.assertEqual(r.status, CTOCarryOverReason.REJECTED)  # the rejection stays final

    def test_only_a_rejected_reason_of_the_same_employee(self):
        other = make_employee("ccother", "CC-9")
        r = CTOCarryOverReason.objects.create(employee=other, year=2026, reason="x", submitted_by=self.head,
                                              status=CTOCarryOverReason.REJECTED)
        with self.assertRaises(ValidationError):
            create_exception_claim(self.hra, self.staff, CTOClaim.DUTY_REGULAR, "Fix", self.hra.user,
                                   corrects_reason=r, error_kind=CTOClaim.ERROR_ENCODING, error_reference="x")
        r.status = CTOCarryOverReason.APPROVED
        r.employee = self.staff
        r.save()
        with self.assertRaises(ValidationError):
            create_exception_claim(self.hra, self.staff, CTOClaim.DUTY_REGULAR, "Fix", self.hra.user,
                                   corrects_reason=r, error_kind=CTOClaim.ERROR_ENCODING, error_reference="x")

    def test_error_fields_without_a_reason_are_refused(self):
        with self.assertRaises(ValidationError):
            create_exception_claim(self.hra, self.staff, CTOClaim.DUTY_REGULAR, "x", self.hra.user,
                                   error_kind=CTOClaim.ERROR_ENCODING)

    def test_plain_exception_claim_unchanged(self):
        claim = create_exception_claim(self.hra, self.staff, CTOClaim.DUTY_REGULAR, "x", self.hra.user)
        self.assertIsNone(claim.corrects_reason)


class ReductionTests(Base):
    def file(self, days="1", today=AFTER_LOCK, actor=None):
        return C.file_reduction(actor or self.hra, self.line, days, "Double entry", "Memo 12", today)

    def test_only_after_the_lock(self):
        with self.assertRaises(ValidationError):
            self.file(today=BEFORE_LOCK)

    def test_filer_rules(self):
        with self.assertRaises(ValidationError):  # the employee is not an HR Administrator
            self.file(actor=self.staff)
        own = add_opening_line(self.hra2, self.hra, Decimal("1"), date(2026, 10, 5), "card", self.hra2.user,
                               BEFORE_LOCK)
        with self.assertRaises(ValidationError):  # never for oneself
            C.file_reduction(self.hra, own, "1", "x", "y", AFTER_LOCK)

    def test_reason_evidence_and_days_required(self):
        for days, reason, ev in (("1", "", "y"), ("1", "x", ""), ("0", "x", "y"), ("4", "x", "y")):
            with self.assertRaises(ValidationError):
                C.file_reduction(self.hra, self.line, days, reason, ev, AFTER_LOCK)

    def test_full_route_reduces_the_line_only_at_coh_approval(self):
        red = self.file("1.5")
        self.assertEqual([e.pk for e in C.step_actors(red)], [self.ao.pk])
        self.assertTrue(Notification.objects.filter(recipient=self.ao).exists())
        with self.assertRaises(ValidationError):
            C.act(self.coh, red, "approve", "")  # not the COH's turn yet
        C.act(self.ao, red, "endorse", "")
        red.refresh_from_db()
        self.line.refresh_from_db()
        self.assertEqual(red.status, CTOReduction.ENDORSED)
        self.assertEqual(self.line.credited_days, Decimal("3"))
        C.act(self.coh, red, "approve", "")
        red.refresh_from_db()
        self.line.refresh_from_db()
        self.assertEqual(red.status, CTOReduction.APPROVED)
        self.assertEqual(self.line.credited_days, Decimal("1.5"))
        self.assertEqual((red.days_before, red.days_after), (Decimal("3"), Decimal("1.5")))
        self.assertTrue(Notification.objects.filter(recipient=self.staff).exists())

    def test_disapprove_needs_remark_and_changes_nothing(self):
        red = self.file()
        with self.assertRaises(ValidationError):
            C.act(self.ao, red, "reject", "")
        C.act(self.ao, red, "reject", "Evidence does not match")
        self.line.refresh_from_db()
        self.assertEqual(self.line.credited_days, Decimal("3"))
        self.file()  # a new one may be filed

    def test_one_open_reduction_per_line(self):
        self.file()
        with self.assertRaises(ValidationError):
            self.file()

    def test_never_below_held_or_used_at_approval(self):
        red = self.file("2")
        C.act(self.ao, red, "endorse", "")
        with patch("cto.corrections.remaining_days", return_value=Decimal("1")):
            with self.assertRaises(ValidationError):
                C.act(self.coh, red, "approve", "")
        self.line.refresh_from_db()
        self.assertEqual(self.line.credited_days, Decimal("3"))

    def test_ao_as_employee_goes_to_coh_in_one_step(self):
        line = add_opening_line(self.hra, self.ao, Decimal("2"), date(2026, 10, 5), "card", self.hra.user,
                                BEFORE_LOCK)
        red = C.file_reduction(self.hra, line, "1", "x", "y", AFTER_LOCK)
        self.assertEqual([e.pk for e in C.step_actors(red)], [self.coh.pk])
        self.assertTrue(C.is_one_step(red))
        C.act(self.coh, red, "approve", "")
        line.refresh_from_db()
        self.assertEqual(line.credited_days, Decimal("1"))

    def test_page_counts_and_audit(self):
        red = self.file()
        self.client.force_login(self.ao.user)
        page = self.client.get(reverse("cto:reductions"))
        self.assertContains(page, "Waiting for my decision")
        self.assertContains(page, "Endorse")
        self.client.post(reverse("cto:reductions"), {"reduction": red.pk, "action": "endorse"})
        red.refresh_from_db()
        self.assertEqual(red.status, CTOReduction.ENDORSED)
        self.client.force_login(self.staff.user)
        self.assertEqual(self.client.get(reverse("cto:reductions")).status_code, 403)
        self.assertTrue(any(r["module"] == "CTO Correction" for r in audit_rows()))

    def test_file_through_the_page(self):
        self.client.force_login(self.hra.user)
        with patch("cto.correction_views.timezone.localdate", return_value=AFTER_LOCK):
            self.client.post(reverse("cto:reductions") + f"?employee={self.staff.pk}",
                             {"action": "file", "line": self.line.pk, "days": "1", "reason": "x", "evidence": "y"})
        self.assertEqual(CTOReduction.objects.count(), 1)


class OpeningReviewTests(Base):
    def test_supervisor_sees_own_staff_and_marks_reviewed(self):
        self.assertEqual(C.review_areas(self.head), [(self.lab, None)])
        self.client.force_login(self.head.user)
        with patch("cto.correction_views.timezone.localdate", return_value=BEFORE_LOCK):
            page = self.client.get(reverse("cto:opening_review"))
            self.assertContains(page, self.staff.full_name)
            self.assertContains(page, "Paper CTO card")
            self.client.post(reverse("cto:opening_review"), {"section": self.lab.pk, "unit": "", "note": "OK"})
        self.assertEqual(CTOOpeningReview.objects.count(), 1)

    def test_not_after_lock_nor_for_another_area(self):
        with self.assertRaises(ValidationError):
            C.mark_reviewed(self.head, self.lab, None, "", AFTER_LOCK)
        er = Unit.objects.filter(section__name="Nursing Service Section").first()
        with self.assertRaises(ValidationError):
            C.mark_reviewed(self.head, er.section, er, "", BEFORE_LOCK)

    def test_staff_without_area_get_403_hr_sees_reviews(self):
        self.client.force_login(self.staff.user)
        self.assertEqual(self.client.get(reverse("cto:opening_review")).status_code, 403)
        C.mark_reviewed(self.head, self.lab, None, "checked", BEFORE_LOCK)
        self.client.force_login(self.hra.user)
        self.assertContains(self.client.get(reverse("cto:opening_review")), "checked")
