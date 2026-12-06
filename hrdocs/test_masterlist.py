"""HR Documents stage D3: master list, restore check, announcement pre-fill, retention display. Made-up data."""

import io
import os
import shutil
import tempfile
from datetime import date, timedelta

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from accounts.models import RoleAssignment as R

from . import rules
from .models import HRDocumentRevision as Rev
from .test_staff import doc, rev
from .tests_helpers import emp

MEDIA = tempfile.mkdtemp()
TODAY = timezone.localdate()


@override_settings(MEDIA_ROOT=MEDIA)
class MasterListTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.hr = emp("mlhr", role=R.HR_PROCESSOR)
        self.admin = emp("mladmin", role=R.HR_ADMINISTRATOR)
        self.policy = doc("Mock Leave Policy", code="MOCK-HR-01")
        self.r0 = rev(self.policy, "0", days=-400)
        self.r1 = rev(self.policy, "1", days=-20)
        self.retired = doc("Mock Old Form", kind="FORM", retired=True)
        rev(self.retired)
        withdrawn = rev(doc("Mock Withdrawn", kind="FORM"), status=Rev.DRAFT)
        withdrawn.status = Rev.WITHDRAWN
        withdrawn.save()

    def sheet(self, who):
        self.client.force_login(who.user)
        r = self.client.get(reverse("hrdocs:master_list"))
        self.assertEqual(r.status_code, 200)
        self.assertIn("attachment", r["Content-Disposition"])
        ws = load_workbook(io.BytesIO(r.content))["Master list"]
        return [[c.value for c in row] for row in ws.iter_rows(min_row=5) if row[0].value]

    def test_one_row_per_revision_with_replaced_and_keep_until(self):
        rows = self.sheet(self.hr)
        leave = [r for r in rows if r[0] == "Mock Leave Policy"]
        self.assertEqual([(r[3], r[4]) for r in leave], [("1", "Current"), ("0", "Superseded")])
        replaced = leave[1][6].date() if hasattr(leave[1][6], "date") else leave[1][6]
        self.assertEqual(replaced, TODAY - timedelta(days=20))
        keep = leave[1][7].date() if hasattr(leave[1][7], "date") else leave[1][7]
        self.assertEqual(keep, rules.keep_until(TODAY - timedelta(days=20)))
        self.assertIn(("Mock Old Form", "Retired"), [(r[0], r[4]) for r in rows])
        self.assertNotIn("Mock Withdrawn", [r[0] for r in rows if r[4] != "Nothing published"])

    def test_staff_cannot_export(self):
        self.client.force_login(emp("mlstaff").user)
        self.assertEqual(self.client.get(reverse("hrdocs:master_list")).status_code, 403)

    def test_keep_until_is_three_years(self):
        self.assertEqual(rules.keep_until(date(2026, 12, 6)), date(2029, 12, 6))
        self.assertEqual(rules.keep_until(date(2028, 2, 29)), date(2031, 2, 28))
        self.assertIsNone(rules.keep_until(None))

    def test_document_page_shows_keep_until_and_announcement_link_for_admin(self):
        self.client.force_login(self.admin.user)
        page = self.client.get(reverse("hrdocs:manage_document", args=[self.policy.pk]))
        self.assertContains(page, "keep until")
        self.assertContains(page, "Write an announcement")
        self.client.force_login(self.hr.user)
        self.assertNotContains(self.client.get(reverse("hrdocs:manage_document", args=[self.policy.pk])),
                               "Write an announcement")

    def test_announcement_form_takes_the_prefill_but_copies_no_file(self):
        self.client.force_login(self.admin.user)
        r = self.client.get(reverse("announcements:create"),
                            {"announcement_type": "POLICY", "title": "Mock Leave Policy", "summary": "See HR Documents."})
        self.assertEqual(r.context["form"].initial["title"], "Mock Leave Policy")
        self.assertEqual(r.context["form"].initial["announcement_type"], "POLICY")
        self.assertNotIn("pdf", r.context["form"].initial)


@override_settings(MEDIA_ROOT=MEDIA)
class RestoreCheckTests(TestCase):
    def test_ok_then_missing_then_changed(self):
        d = doc("Mock Policy")
        v = rev(d)
        import hashlib

        path = os.path.join(MEDIA, v.file.name)
        with open(path, "rb") as f:
            v.sha256 = hashlib.sha256(f.read()).hexdigest()
        v.save()
        out = io.StringIO()
        call_command("check_hr_documents", stdout=out)
        self.assertIn("OK", out.getvalue())
        with open(path, "ab") as f:
            f.write(b"x")
        with self.assertRaises(CommandError):
            call_command("check_hr_documents", stdout=io.StringIO())
        os.remove(path)
        out = io.StringIO()
        with self.assertRaises(CommandError):
            call_command("check_hr_documents", stdout=out)
        self.assertIn("MISSING", out.getvalue())
