"""HR Documents on formkit (Part B #18): the add (three panes) and edit (one column) pages post the same fields
and save exactly what the old pages saved. Made-up MOCK- documents only."""

from django.test import TestCase, override_settings
from django.urls import reverse

from formkit.testing import same_save

from .models import HRDocument, HRDocumentAction, HRDocumentRevision as Rev
from .test_manage import MEDIA, add_form
from .tests_helpers import hr_people, pdf


@override_settings(MEDIA_ROOT=MEDIA)
class HRDocFormkitTests(TestCase):
    def setUp(self):
        self.admin, self.proc, self.staff = hr_people()
        self.client.force_login(self.admin.user)

    def made(self):
        return {"doc": HRDocument.objects.all(), "rev": Rev.objects.all(), "log": HRDocumentAction.objects.all()}

    def test_add_saves_what_the_old_page_saved(self):
        same_save(self, self.client, reverse("hrdocs:add"), lambda: dict(add_form(), **{"rev-file": pdf()}),
                  self.made, "hrdoc", skip=("created_by", "uploaded_by", "file", "document", "revision", "*_at"),
                  status=302)

    def test_edit_saves_what_the_old_page_saved(self):
        self.client.post(reverse("hrdocs:add"), dict(add_form(), **{"rev-file": pdf()}))
        doc = HRDocument.objects.get()
        data = {"title": "Mock Leave Policy 2", "kind": "POLICY", "code": "MOCK-HR-01", "category": "General",
                "owner": "HR", "visibility": "ALL", "online_page": "", "parent": ""}
        same_save(self, self.client, reverse("hrdocs:edit", args=[doc.pk]), data,
                  lambda: {"doc": HRDocument.objects.all(), "log": HRDocumentAction.objects.all()}, "hrdoc",
                  skip=("created_by", "acted_by", "document", "revision", "*_at"))

    @override_settings(FORMKIT_FORMS=("hrdoc",))
    def test_add_layout_and_errors(self):
        page = self.client.get(reverse("hrdocs:add")).content.decode()
        for text in ('x-data="formkit(', "First revision", "Save and publish", 'enctype="multipart/form-data"'):
            self.assertIn(text, page)
        r = self.client.post(reverse("hrdocs:add"), add_form(title="", **{"rev-revision": ""}))
        self.assertContains(r, "correction. Nothing was submitted.")
        self.assertFalse(HRDocument.objects.exists())

    def test_revision_saves_what_the_old_page_saved(self):
        self.client.post(reverse("hrdocs:add"), dict(add_form(), **{"rev-file": pdf()}))
        doc = HRDocument.objects.get()
        url = reverse("hrdocs:revision_add", args=[doc.pk])
        same_save(self, self.client, url, lambda: {"rev-revision": "1", "rev-effective_date": "2027-02-01",
                                                   "rev-approved_by": "Chief of Hospital",
                                                   "rev-approval_reference": "MOCK-0002", "rev-change_note": "Typo",
                                                   "rev-file": pdf(), "action": "draft"},
                  lambda: {"rev": Rev.objects.filter(revision="1")}, "hrdoc",
                  skip=("uploaded_by", "file", "document", "*_at"))
