"""HR Documents, HR side (plan stage D1). Made-up documents only (MOCK- codes)."""

import shutil
import tempfile
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import RoleAssignment as R
from auditlog.aggregation import audit_rows

from . import files, rules
from .models import HRDocument, HRDocumentAction, HRDocumentRevision as Rev
from .tests_helpers import emp, hr_people, ooxml, pdf

MEDIA = tempfile.mkdtemp()
TODAY = timezone.localdate()


def add_form(kind="POLICY", visibility="ALL", **extra):
    data = {"title": "Mock Leave Policy", "kind": kind, "code": "MOCK-HR-01", "category": "General", "owner": "HR",
            "visibility": visibility, "online_page": "", "parent": "", "rev-revision": "0",
            "rev-effective_date": TODAY.isoformat(), "rev-approved_by": "Chief of Hospital",
            "rev-approval_reference": "Office Order No. MOCK-0001", "rev-change_note": "", "action": "draft"}
    data.update(extra)
    return data


@override_settings(MEDIA_ROOT=MEDIA)
class ManageTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.admin, self.proc, self.staff = hr_people()

    def post_add(self, who, **extra):
        self.client.force_login(who.user)
        data = add_form(**extra)
        data.setdefault("rev-file", pdf())
        return self.client.post(reverse("hrdocs:add"), data)

    # --- who may manage -----------------------------------------------------------------------------------
    def test_only_hr_opens_the_manage_pages(self):
        for who, code in ((self.staff, 403), (self.proc, 200), (self.admin, 200)):
            self.client.force_login(who.user)
            self.assertEqual(self.client.get(reverse("hrdocs:manage")).status_code, code)
            self.assertEqual(self.client.get(reverse("hrdocs:add")).status_code, code)
        for role in (R.ADMINISTRATIVE_OFFICER, R.CHIEF_OF_HOSPITAL, R.SYSTEM_ADMINISTRATOR):
            self.client.force_login(emp(f"x{role[:6].lower()}", role=role).user)
            self.assertEqual(self.client.get(reverse("hrdocs:manage")).status_code, 403)

    def test_processor_saves_drafts_only_and_admin_publishes(self):
        r = self.post_add(self.proc, action="publish")
        self.assertEqual(r.status_code, 403)
        self.post_add(self.proc)
        rev = Rev.objects.get()
        self.assertEqual(rev.status, Rev.DRAFT)
        self.client.force_login(self.proc.user)
        self.assertEqual(self.client.post(reverse("hrdocs:publish", args=[rev.pk])).status_code, 403)
        self.client.force_login(self.admin.user)
        self.client.post(reverse("hrdocs:publish", args=[rev.pk]))
        rev.refresh_from_db()
        self.assertEqual(rev.status, Rev.PUBLISHED)
        self.assertEqual(rev.published_by, self.admin.user)

    def test_publish_needs_effective_date_approver_and_reference(self):
        self.post_add(self.proc, **{"rev-effective_date": "", "rev-approval_reference": ""})
        rev = Rev.objects.get()
        self.client.force_login(self.admin.user)
        self.client.post(reverse("hrdocs:publish", args=[rev.pk]))
        rev.refresh_from_db()
        self.assertEqual(rev.status, Rev.DRAFT)
        r = self.post_add(self.admin, action="publish", title="Mock Two", **{"rev-approval_reference": ""})
        self.assertEqual(r.status_code, 200)            # form shown again with the error
        self.assertContains(r, "Needed to publish.")

    def test_file_is_stored_under_a_random_name_and_kept_untouched(self):
        self.post_add(self.proc, **{"rev-file": pdf("Real looking name.pdf")})
        rev = Rev.objects.get()
        self.assertTrue(rev.file.name.startswith("hr_documents/"))
        self.assertNotIn("Real", rev.file.name)
        self.assertEqual(rev.original_name, "Real looking name.pdf")
        self.assertEqual(Path(MEDIA, rev.file.name).read_bytes()[:5], b"%PDF-")
        self.assertEqual(len(rev.sha256), 64)

    def test_new_revision_keeps_the_old_file_and_row(self):
        self.post_add(self.admin, action="publish")
        doc = HRDocument.objects.get()
        old = doc.revisions.get()
        old_path = Path(MEDIA, old.file.name)
        self.client.post(reverse("hrdocs:revision_add", args=[doc.pk]), {
            "rev-revision": "1", "rev-effective_date": TODAY.isoformat(), "rev-approved_by": "Chief of Hospital",
            "rev-approval_reference": "Office Order No. MOCK-0009", "rev-file": pdf(body=b"v2"), "action": "publish"})
        self.assertEqual(doc.revisions.count(), 2)
        self.assertTrue(old_path.exists())
        old.refresh_from_db()
        self.assertEqual(old.status, Rev.PUBLISHED)
        self.assertEqual(rules.current_revision(doc).revision, "1")
        page = self.client.get(reverse("hrdocs:manage_document", args=[doc.pk]))
        self.assertContains(page, "Superseded")

    def test_same_revision_label_refused_but_free_again_after_withdraw(self):
        self.post_add(self.proc)
        doc = HRDocument.objects.get()
        data = {"rev-revision": "0", "rev-file": pdf(), "action": "draft"}
        r = self.client.post(reverse("hrdocs:revision_add", args=[doc.pk]), data)
        self.assertContains(r, "already has a revision with this label")
        self.client.post(reverse("hrdocs:withdraw", args=[doc.revisions.get().pk]))
        self.client.post(reverse("hrdocs:revision_add", args=[doc.pk]), {**data, "rev-file": pdf()})
        self.assertEqual(doc.revisions.count(), 2)
        self.assertEqual(doc.revisions.filter(status=Rev.WITHDRAWN).count(), 1)

    def test_only_drafts_can_be_withdrawn(self):
        self.post_add(self.admin, action="publish")
        rev = Rev.objects.get()
        self.client.post(reverse("hrdocs:withdraw", args=[rev.pk]))
        rev.refresh_from_db()
        self.assertEqual(rev.status, Rev.PUBLISHED)

    def test_retire_and_restore_admin_only_with_reason(self):
        self.post_add(self.admin, action="publish")
        doc = HRDocument.objects.get()
        self.client.force_login(self.proc.user)
        self.assertEqual(self.client.post(reverse("hrdocs:retire", args=[doc.pk]), {"reason": "x"}).status_code, 403)
        self.client.force_login(self.admin.user)
        self.client.post(reverse("hrdocs:retire", args=[doc.pk]), {"reason": ""})
        doc.refresh_from_db()
        self.assertIsNone(doc.retired_on)
        self.client.post(reverse("hrdocs:retire", args=[doc.pk]), {"reason": "Replaced by a made-up module"})
        doc.refresh_from_db()
        self.assertEqual(doc.retired_on, TODAY)
        self.assertEqual(rules.document_state(doc), "Retired")
        self.client.post(reverse("hrdocs:restore", args=[doc.pk]), {"reason": "Made-up restore"})
        doc.refresh_from_db()
        self.assertIsNone(doc.retired_on)

    def test_visibility_changes_only_by_admin_and_logged(self):
        self.post_add(self.proc, visibility="ALL")
        doc = HRDocument.objects.get()
        edit = {"title": doc.title, "kind": doc.kind, "code": doc.code, "category": doc.category, "owner": doc.owner,
                "visibility": "HR_MGMT", "online_page": "", "parent": ""}
        self.client.force_login(self.proc.user)
        self.client.post(reverse("hrdocs:edit", args=[doc.pk]), edit)
        doc.refresh_from_db()
        self.assertEqual(doc.visibility, "ALL")           # the field is disabled for HR Processors
        self.client.force_login(self.admin.user)
        self.client.post(reverse("hrdocs:edit", args=[doc.pk]), edit)
        doc.refresh_from_db()
        self.assertEqual(doc.visibility, "HR_MGMT")
        self.assertTrue(doc.actions.filter(action="visibility").exists())

    def test_visibility_has_no_default(self):
        r = self.post_add(self.proc, visibility="")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(HRDocument.objects.count(), 0)

    def test_online_form_needs_no_file_and_only_forms_can_be_online(self):
        r = self.post_add(self.proc, kind="FORM", online_page="LEAVE", **{"rev-file": ""})
        self.assertEqual(r.status_code, 302)
        rev = Rev.objects.get()
        self.assertFalse(rev.file)
        r = self.post_add(self.proc, title="Mock Policy B", online_page="LEAVE")
        self.assertContains(r, "Only a form or template can be filed in the HRMS.")

    def test_save_and_add_another_keeps_shared_fields(self):
        r = self.post_add(self.proc, action="another", category="Discipline", visibility="HR_MGMT")
        self.assertIn("category=Discipline", r["Location"])
        self.assertIn("visibility=HR_MGMT", r["Location"])
        self.assertIn("approval_reference=", r["Location"])
        page = self.client.get(r["Location"])
        self.assertContains(page, 'value="Office Order No. MOCK-0001"')

    def test_every_change_reaches_the_audit_log_and_downloads_do_not(self):
        self.post_add(self.admin, action="publish")
        doc = HRDocument.objects.get()
        rev = doc.revisions.get()
        before = HRDocumentAction.objects.count()
        self.client.get(reverse("hrdocs:hr_file", args=[rev.pk]))
        self.assertEqual(HRDocumentAction.objects.count(), before)
        self.client.post(reverse("hrdocs:retire", args=[doc.pk]), {"reason": "Made-up reason"})
        actions = {r["action"] for r in audit_rows(module="HR Documents")}
        self.assertTrue({"Added", "Revision uploaded", "Published", "Retired"} <= actions)

    def test_hr_file_download_pdf_inline_docx_attachment(self):
        self.post_add(self.admin, action="publish")
        r = self.client.get(reverse("hrdocs:hr_file", args=[Rev.objects.get().pk]))
        self.assertEqual(r.status_code, 200)
        self.assertIn("inline", r["Content-Disposition"])
        self.assertIn("MOCK-HR-01 Rev 0 - Mock Leave Policy.pdf", r["Content-Disposition"])
        self.post_add(self.admin, action="publish", kind="FORM", title="Mock Form", **{"rev-file": ooxml("docx")})
        r = self.client.get(reverse("hrdocs:hr_file", args=[Rev.objects.get(document__title="Mock Form").pk]))
        self.assertIn("attachment", r["Content-Disposition"])
        self.client.force_login(self.staff.user)
        self.assertEqual(self.client.get(reverse("hrdocs:hr_file", args=[Rev.objects.first().pk])).status_code, 403)

    def test_menu_item_for_hr_only(self):
        self.client.force_login(self.proc.user)
        self.assertContains(self.client.get(reverse("menu_group", args=["admin"])), reverse("hrdocs:manage"))
        self.client.force_login(self.staff.user)
        self.assertNotContains(self.client.get(reverse("homepage:home")), reverse("hrdocs:manage"))


class FileCheckTests(TestCase):
    def test_policy_pdf_only(self):
        self.assertEqual(files.validate("POLICY", pdf()), "PDF")
        with self.assertRaisesMessage(ValidationError, "PDF only"):
            files.validate("MANUAL", ooxml("docx"))

    def test_forms_accept_pdf_docx_xlsx(self):
        for f in (pdf(), ooxml("docx"), ooxml("xlsx")):
            files.validate("FORM", f)

    def test_content_must_match_the_extension(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        with self.assertRaises(ValidationError):
            files.validate("FORM", SimpleUploadedFile("renamed.pdf", b"MZ not a pdf"))
        with self.assertRaises(ValidationError):
            files.validate("FORM", SimpleUploadedFile("renamed.docx", b"%PDF-1.4"))
        with self.assertRaises(ValidationError):              # an xlsx package renamed .docx
            files.validate("FORM", ooxml("xlsx", name="wrong.docx"))

    def test_old_and_macro_formats_refused(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        for name in ("old.doc", "old.xls", "macro.docm", "macro.xlsm", "tool.exe", "x.zip"):
            with self.assertRaises(ValidationError):
                files.validate("FORM", SimpleUploadedFile(name, b"%PDF-1.4"))
        with self.assertRaisesMessage(ValidationError, "macros"):
            files.validate("FORM", ooxml("docx", extra={"word/vbaProject.bin": b"x"}))
        with self.assertRaisesMessage(ValidationError, "macros"):
            files.validate("FORM", ooxml("docx", macro=True))
        with self.assertRaisesMessage(ValidationError, "ActiveX"):
            files.validate("FORM", ooxml("xlsx", extra={"xl/activeX/activeX1.xml": b"x"}))
        with self.assertRaisesMessage(ValidationError, "embedded"):
            files.validate("FORM", ooxml("docx", extra={"word/embeddings/oleObject1.bin": b"x"}))

    @override_settings(HR_DOCUMENT_MAX_MB=1)
    def test_size_limit(self):
        with self.assertRaisesMessage(ValidationError, "too large"):
            files.validate("POLICY", pdf(body=b"0" * (1024 * 1024 + 10)))

    @override_settings(HR_DOCUMENT_MAX_UNPACKED_MB=1)
    def test_zip_bomb_guard(self):
        with self.assertRaisesMessage(ValidationError, "too large when opened"):
            files.validate("FORM", ooxml("docx", extra={"word/big.xml": b"0" * (2 * 1024 * 1024)}))


class EffectiveDateTests(TestCase):
    """D1 = A: a future-dated revision appears on its effective date; until then the previous one stays current."""

    def test_scheduled_then_current(self):
        doc = HRDocument.objects.create(title="Mock", kind="POLICY", category="General", owner="HR", visibility="ALL")
        now = timezone.now()
        r0 = Rev.objects.create(document=doc, revision="0", effective_date=TODAY - timedelta(days=30),
                                status=Rev.PUBLISHED, published_at=now)
        r1 = Rev.objects.create(document=doc, revision="1", effective_date=TODAY + timedelta(days=10),
                                status=Rev.PUBLISHED, published_at=now)
        self.assertEqual(rules.current_revision(doc, TODAY), r0)
        self.assertEqual(rules.revision_state(r1, r0, TODAY), "Scheduled")
        later = TODAY + timedelta(days=10)
        self.assertEqual(rules.current_revision(doc, later), r1)
        self.assertEqual(rules.revision_state(r0, r1, later), "Superseded")
        self.assertEqual(rules.replaced_on(r0, [r0, r1], later), later)

    def test_draft_never_current(self):
        doc = HRDocument.objects.create(title="Mock", kind="FORM", category="General", owner="HR", visibility="ALL")
        Rev.objects.create(document=doc, revision="0", effective_date=TODAY)
        self.assertIsNone(rules.current_revision(doc))
        self.assertEqual(rules.document_state(doc), "Draft")


class NoRealDocumentsInGitTests(TestCase):
    def test_uploads_folder_is_ignored_by_git(self):
        ignore = Path(settings.BASE_DIR, ".gitignore").read_text()
        self.assertIn("secure_media/", ignore)
        self.assertFalse(Path(settings.BASE_DIR, "hrdocs", "fixtures").exists())
