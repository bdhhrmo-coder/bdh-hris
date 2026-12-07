"""HR Documents, staff side (plan stage D2). Made-up documents only (MOCK- codes)."""

import shutil
import tempfile
from datetime import timedelta

from django.core.files.base import ContentFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import RoleAssignment as R
from orgstructure.models import Section

from .models import HRDocument, HRDocumentRevision as Rev
from .tests_helpers import PDF_BYTES, emp

MEDIA = tempfile.mkdtemp()
TODAY = timezone.localdate()


def doc(title, kind="POLICY", visibility="ALL", code="", category="General", parent=None, online="", retired=False):
    return HRDocument.objects.create(title=title, kind=kind, code=code, category=category, owner="HR",
                                     visibility=visibility, parent=parent, online_page=online,
                                     retired_on=TODAY if retired else None, retired_reason="Made-up" if retired else "")


def rev(d, label="0", status=Rev.PUBLISHED, days=-10, body=b"", file_type="PDF", online=False):
    r = Rev(document=d, revision=label, status=status, effective_date=TODAY + timedelta(days=days),
            approved_by="Chief of Hospital", approval_reference="Office Order No. MOCK-0001",
            published_at=timezone.now() if status == Rev.PUBLISHED else None, file_type="" if online else file_type)
    if not online:
        data = PDF_BYTES + body if file_type == "PDF" else b"PK made-up"
        r.file.save(f"mock.{file_type.lower()}", ContentFile(data), save=False)
        r.file_size = len(data)
    r.save()
    return r


@override_settings(MEDIA_ROOT=MEDIA)
class StaffPageTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.lab = Section.objects.get(name="Laboratory Section")
        self.staff = emp("sdstaff", self.lab)
        self.sup = emp("sdsup", self.lab, R.SUPERVISOR)
        self.hr = emp("sdhr", role=R.HR_PROCESSOR)
        self.ao = emp("sdao", role=R.ADMINISTRATIVE_OFFICER)
        self.policy = doc("Mock Leave Policy", code="MOCK-HR-01")
        rev(self.policy)
        self.sup_doc = doc("Mock Supervisor Template", kind="TEMPLATE", visibility="SUPERVISORS")
        rev(self.sup_doc)
        self.hr_doc = doc("Mock Notice to Explain", kind="FORM", visibility="HR_MGMT", category="Discipline")
        rev(self.hr_doc)
        self.draft = doc("Mock Draft Policy")
        rev(self.draft, status=Rev.DRAFT)
        self.future = doc("Mock Future Policy")
        rev(self.future, days=+5)
        self.retired = doc("Mock Retired Form", kind="FORM", retired=True)
        rev(self.retired)

    def titles(self, who, tab):
        self.client.force_login(who.user)
        r = self.client.get(reverse("hrdocs:library"), {"tab": tab})
        return {row["doc"].title for row in r.context["rows"]}

    def test_each_level_sees_only_what_it_may(self):
        self.assertEqual(self.titles(self.staff, "policies"), {"Mock Leave Policy"})
        self.assertEqual(self.titles(self.staff, "forms"), set())
        self.assertEqual(self.titles(self.sup, "forms"), {"Mock Supervisor Template"})
        self.assertEqual(self.titles(self.hr, "forms"), {"Mock Supervisor Template", "Mock Notice to Explain"})
        self.assertEqual(self.titles(self.ao, "forms"), {"Mock Supervisor Template", "Mock Notice to Explain"})

    def test_drafts_scheduled_retired_and_restricted_answer_not_found(self):
        self.client.force_login(self.staff.user)
        for d in (self.draft, self.future, self.retired, self.hr_doc, self.sup_doc):
            self.assertEqual(self.client.get(reverse("hrdocs:document", args=[d.pk])).status_code, 404, d.title)
            self.assertEqual(self.client.get(reverse("hrdocs:file", args=[d.pk])).status_code, 404, d.title)
        self.client.force_login(self.hr.user)          # HR too: retired documents only on the manage pages (D9 = B)
        self.assertEqual(self.client.get(reverse("hrdocs:document", args=[self.retired.pk])).status_code, 404)

    def test_future_revision_waits_for_its_effective_date(self):
        rev(self.policy, label="1", days=+3, body=b"NEW")
        self.client.force_login(self.staff.user)
        body = b"".join(self.client.get(reverse("hrdocs:file", args=[self.policy.pk])).streaming_content)
        self.assertNotIn(b"NEW", body)
        page = self.client.get(reverse("hrdocs:document", args=[self.policy.pk]))
        self.assertContains(page, "Revision 0")

    def test_pdf_opens_inline_docx_downloads_and_login_is_needed(self):
        self.client.force_login(self.staff.user)
        r = self.client.get(reverse("hrdocs:file", args=[self.policy.pk]))
        self.assertIn("inline", r["Content-Disposition"])
        form = doc("Mock Allowed-to-Work Form", kind="FORM", code="MOCK-HR-01F07", parent=self.policy)
        rev(form, file_type="DOCX")
        r = self.client.get(reverse("hrdocs:file", args=[form.pk]))
        self.assertIn("attachment", r["Content-Disposition"])
        self.client.logout()
        r = self.client.get(reverse("hrdocs:file", args=[self.policy.pk]))
        self.assertEqual(r.status_code, 302)
        self.assertIn(reverse("login"), r["Location"])

    def test_online_form_sends_people_to_the_hrms_page(self):
        f = doc("Mock COSP Leave Application", kind="FORM", online="LEAVE", parent=self.policy)
        rev(f, online=True)
        self.client.force_login(self.staff.user)
        page = self.client.get(reverse("hrdocs:library"), {"tab": "forms"})
        self.assertContains(page, "File in the HRMS")
        self.assertContains(page, reverse("leave:leave_apply"))
        self.assertEqual(self.client.get(reverse("hrdocs:file", args=[f.pk])).status_code, 404)

    def test_policy_page_lists_only_visible_current_related_forms(self):
        rev(doc("Mock Visible Form", kind="FORM", parent=self.policy))
        rev(doc("Mock Restricted Form", kind="FORM", parent=self.policy, visibility="HR_MGMT"))
        rev(doc("Mock Draft Form", kind="FORM", parent=self.policy), status=Rev.DRAFT)
        self.client.force_login(self.staff.user)
        page = self.client.get(reverse("hrdocs:document", args=[self.policy.pk]))
        self.assertContains(page, "Related forms")
        self.assertContains(page, "Mock Visible Form")
        self.assertNotContains(page, "Mock Restricted Form")
        self.assertNotContains(page, "Mock Draft Form")
        lib = self.client.get(reverse("hrdocs:library"))
        self.assertContains(lib, "1 related form")

    def test_search_category_and_tab_counts(self):
        rev(doc("Mock Code of Conduct", category="Discipline", code="MOCK-HR-09"))
        self.client.force_login(self.staff.user)
        r = self.client.get(reverse("hrdocs:library"), {"tab": "policies", "q": "hr-09"})
        self.assertEqual([x["doc"].title for x in r.context["rows"]], ["Mock Code of Conduct"])
        r = self.client.get(reverse("hrdocs:library"), {"tab": "policies", "category": "General"})
        self.assertEqual([x["doc"].title for x in r.context["rows"]], ["Mock Leave Policy"])
        self.assertContains(r, "Policies and Manuals (2)")

    def test_staff_never_see_the_manage_link_hr_does(self):
        self.client.force_login(self.staff.user)
        self.assertNotContains(self.client.get(reverse("hrdocs:library")), reverse("hrdocs:manage"))
        self.client.force_login(self.hr.user)
        self.assertContains(self.client.get(reverse("hrdocs:library")), reverse("hrdocs:manage"))


class TouchPointTests(TestCase):
    def test_home_rows_tile_page_jump_and_help(self):
        e = emp("tpstaff")
        self.client.force_login(e.user)
        home = self.client.get(reverse("homepage:home"))
        self.assertContains(home, reverse("hrdocs:library") + "?tab=policies")
        self.assertContains(home, reverse("hrdocs:library") + "?tab=forms")
        self.assertNotContains(home, "Coming soon")
        tiles = [t["label"] for t in home.context["quick_actions"]]
        self.assertEqual(tiles[-1], "HR Documents")
        self.assertIn(reverse("hrdocs:library"), [p["url"] for p in home.context["nav_pages"]])
        self.assertContains(self.client.get(reverse("help_support")), reverse("hrdocs:library"))
