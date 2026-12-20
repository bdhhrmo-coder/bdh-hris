"""Date change on formkit (Part B, owner approval 2026-12-13): the one-column page posts the same fields and
saves exactly what the old page saved. Made-up data only."""

from datetime import date

from django.test import override_settings
from django.urls import reverse

from formkit.testing import same_save

from .models import DateChangeAction
from .models import DateChangeRequest as DC
from .tests import TODAY, Base, L, on


class DateChangeFormkitTests(Base):
    def test_new_page_saves_what_the_old_page_saved(self):
        app = self.leave(self.cosp, self.cosp_leave, date(2026, 12, 1), date(2026, 12, 1), "1", L.APPROVED)
        self.client.force_login(self.cosp.user)
        with on(TODAY):
            same_save(self, self.client, reverse("datechange:new", args=["leave", app.pk]),
                      {"new_start_date": "2026-12-08", "new_end_date": "2026-12-08", "justification": "Family event moved"},
                      lambda: {"change": DC.objects.all(), "log": DateChangeAction.objects.all()}, "datechange",
                      skip=("request", "acted_at"))

    @override_settings(FORMKIT_FORMS=("datechange",))
    def test_layout_and_errors(self):
        app = self.leave(self.cosp, self.cosp_leave, date(2026, 12, 1), date(2026, 12, 1), "1", L.APPROVED)
        self.client.force_login(self.cosp.user)
        with on(TODAY):
            url = reverse("datechange:new", args=["leave", app.pk])
            self.assertContains(self.client.get(url), "formkitSingle")
            r = self.client.post(url, {"new_start_date": "2026-12-08", "new_end_date": "2026-12-08",
                                       "justification": ""})
        self.assertContains(r, "correction. Nothing was submitted.")
        self.assertContains(r, "Approved dates (now)")
        self.assertFalse(DC.objects.exists())
