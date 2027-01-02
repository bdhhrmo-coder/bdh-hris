"""Activity form on formkit (Part B #19, three panes): the new page posts the same fields and saves exactly what
the old page saved, with its invite lines. Made-up data only."""

from django.test import override_settings
from django.urls import reverse

from formkit.testing import same_save

from .models import Activity, ActivityInvite
from .tests import Base


class ActivityFormkitTests(Base):
    def made(self):
        return {"a": Activity.objects.all(), "lines": ActivityInvite.objects.all()}

    def test_new_and_change_save_what_the_old_page_saved(self):
        self.client.force_login(self.hr.user)
        same_save(self, self.client, reverse("activities:create"),
                  self.form(req_sections=[self.lab.pk], opt_people=[self.pharmer.pk]), self.made, "activity",
                  skip=("created_by", "series", "activity", "*_at"))
        a = Activity.objects.get()
        same_save(self, self.client, reverse("activities:edit", args=[a.pk]),
                  {k: v for k, v in self.form(title="Moved meeting", start_time="10:00", req_units=[self.er.pk]).items()
                   if not k.startswith("repeat")}, self.made, "activity",
                  skip=("created_by", "series", "activity", "*_at"))

    @override_settings(FORMKIT_FORMS=("activity",))
    def test_layout_and_errors(self):
        self.client.force_login(self.hr.user)
        page = self.client.get(reverse("activities:create")).content.decode()
        for text in ('x-data="formkit(', "Who is invited", "Repeat", "Save and notify"):
            self.assertIn(text, page)
        # The review step names required and optional invitees apart, people included (fix 2026-12-23).
        for label in ("Required sections", "Required units", "Required people",
                      "Optional sections", "Optional units", "Optional people"):
            self.assertIn(f'data-fk-label="{label}"', page)
        r = self.client.post(reverse("activities:create"), self.form(title=""))
        self.assertContains(r, "correction. Nothing was submitted.")
        self.assertFalse(Activity.objects.exists())
