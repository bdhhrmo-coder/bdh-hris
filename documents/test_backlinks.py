"""fix-r4 item 2 (owner, 2026-12-09): after an upload, Back must never show "Missing" for a document that is
there. The claim page and the Documents pages send no-cache headers; the Documents and Upload pages have a
"Back to ..." button. Made-up data only."""

from datetime import date

from django.contrib.contenttypes.models import ContentType
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from cto.models import CTOClaim
from leave.models import LeaveApplication, LeaveType

from .models import DocumentRequirement
from .tests import PDF_BYTES, make_credit_entry, make_employee


def _no_store(response):
    cc = response.get("Cache-Control", "")
    return "no-store" in cc or "no-cache" in cc


@override_settings(MEDIA_ROOT="/tmp/bdh_hris_test_media")
class ClaimDocumentsBackTests(TestCase):
    def setUp(self):
        self.emp = make_employee("mockclaimer", "MOCK-CL1")
        self.claim = make_credit_entry(self.emp, self.emp.user, duty_type=CTOClaim.DUTY_MEDICAL_TRANSPORT)
        ct = ContentType.objects.get_for_model(self.claim)
        self.reqs = list(DocumentRequirement.objects.filter(
            content_type=ct, sub_type_value__in=["", self.claim.duty_type], is_mandatory=True))
        self.assertTrue(self.reqs, "Medical Transport claims have required documents")
        self.args = ["cto", "ctoclaim", self.claim.pk]
        self.client.force_login(self.emp.user)

    def _upload(self, req):
        f = SimpleUploadedFile("mock.pdf", PDF_BYTES, content_type="application/pdf")
        return self.client.post(reverse("documents:document_upload", args=self.args),
                                {"file": f, "requirement": req.pk})

    def test_missing_shows_until_uploaded_then_submitted(self):
        claim_url = reverse("cto:claim_detail", args=[self.claim.pk])
        r = self.client.get(claim_url)
        self.assertContains(r, ">Missing<")
        self.assertContains(r, "Required documents not yet uploaded")
        for req in self.reqs:
            r = self._upload(req)
            self.assertRedirects(r, reverse("documents:document_list", args=self.args))
        r = self.client.get(claim_url)
        self.assertNotContains(r, ">Missing<")
        self.assertNotContains(r, "Required documents not yet uploaded")

    def test_pages_are_never_cached(self):
        self.assertTrue(_no_store(self.client.get(reverse("cto:claim_detail", args=[self.claim.pk]))))
        self.assertTrue(_no_store(self.client.get(reverse("documents:document_list", args=self.args))))
        self.assertTrue(_no_store(self.client.get(reverse("documents:document_upload", args=self.args))))

    def test_back_buttons(self):
        claim_url = reverse("cto:claim_detail", args=[self.claim.pk])
        list_url = reverse("documents:document_list", args=self.args)
        r = self.client.get(list_url)
        self.assertContains(r, f'href="{claim_url}"')
        self.assertContains(r, "Back to CTO claim")
        r = self.client.get(reverse("documents:document_upload", args=self.args))
        self.assertContains(r, f'href="{list_url}"')
        self.assertContains(r, "Back to documents")
        self.assertContains(r, "Back to CTO claim")

    def test_confirmation_names_the_requirement(self):
        r = self._upload(self.reqs[0])
        r = self.client.get(r["Location"])
        self.assertContains(r, f"for {self.reqs[0].label}")


@override_settings(MEDIA_ROOT="/tmp/bdh_hris_test_media")
class OtherUploadPagesBackTests(TestCase):
    def test_leave_documents_link_back_to_the_leave(self):
        emp = make_employee("mockleaver", "MOCK-LV1")
        app = LeaveApplication.objects.create(employee=emp, leave_type=LeaveType.objects.get(code="VL"),
                                              start_date=date(2026, 4, 6), end_date=date(2026, 4, 6),
                                              number_of_days="1.00")
        self.client.force_login(emp.user)
        r = self.client.get(reverse("documents:document_list", args=["leave", "leaveapplication", app.pk]))
        self.assertContains(r, reverse("leave:leave_detail", args=[app.pk]))
        self.assertContains(r, "Back to leave application")

    def test_every_listed_page_resolves(self):
        """Each entry in the back-link table names a real page (job orders may be absent on this branch)."""
        from django.urls import NoReverseMatch

        from .backlinks import BACK

        for key, (name, _label) in BACK.items():
            if key.startswith("joborders."):
                continue
            try:
                reverse(name, args=[1])
            except NoReverseMatch:
                self.fail(f"{key}: {name} does not resolve")
