"""Announcement form on formkit (Part B #17): the one-column page posts the same fields and saves exactly what
the old page saved. Made-up data only."""

from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import RoleAssignment
from formkit.testing import same_save
from orgstructure.models import Section

from .models import Announcement
from .tests import MEDIA, TODAY, emp


@override_settings(MEDIA_ROOT=MEDIA)
class AnnouncementFormkitTests(TestCase):
    def setUp(self):
        self.hr = emp("annhr", role=RoleAssignment.HR_ADMINISTRATOR)
        self.client.force_login(self.hr.user)
        self.lab = Section.objects.get(name="Laboratory Section")

    def test_new_page_saves_what_the_old_page_saved(self):
        data = {"announcement_type": "OFFICE_ORDER", "title": "Office hours", "reference_no": "OO 30",
                "date_issued": TODAY.isoformat(), "effective_date": TODAY.isoformat(), "summary": "Made-up text.",
                "visibility": "SELECTED", "sections": [self.lab.pk]}
        same_save(self, self.client, reverse("announcements:create"), data,
                  lambda: {"a": Announcement.objects.all()}, "announcement", skip=("created_by",))

    @override_settings(FORMKIT_FORMS=("announcement",))
    def test_layout_and_errors(self):
        page = self.client.get(reverse("announcements:create")).content.decode()
        for text in ("formkitSingle", "Who sees it", 'enctype="multipart/form-data"', "Save draft"):
            self.assertIn(text, page)
        r = self.client.post(reverse("announcements:create"), {"visibility": "ALL"})
        self.assertContains(r, "correction. Nothing was submitted.")
        self.assertFalse(Announcement.objects.exists())
