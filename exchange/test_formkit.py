"""Exchange of Duty request on formkit (Part B, owner approval 2026-12-13): the one-column page posts the
same fields and saves exactly what the old page saved. Made-up data only (schedules.tests.Base)."""

from datetime import date

from django.test import override_settings
from django.urls import reverse

from formkit.testing import same_save
from schedules.tests import MONTH, YEAR, Base, code

from .models import DutyExchangeRequest as X
from .models import DutyExchangeRequestAction


class ExchangeFormkitTests(Base):
    def data(self):
        return {"employee_b": self.bob.pk, "date_a": date(YEAR, MONTH, 10), "date_b": date(YEAR, MONTH, 11),
                "reason": "family", "shift_a": code("7A-7P").pk, "shift_b": code("7P-7A").pk}

    def test_new_page_saves_what_the_old_page_saved(self):
        self.client.force_login(self.alice.user)
        saved = same_save(self, self.client, reverse("exchange:exchange_apply"), self.data(), lambda: {
            "request": X.objects.all(), "log": DutyExchangeRequestAction.objects.all(),
        }, "exchange", skip=("request", "acted_at", "filed_at"))
        self.assertEqual(saved["request"][0]["kind"], X.KIND_REGULAR)

    @override_settings(FORMKIT_FORMS=("exchange",))
    def test_layout_and_errors(self):
        self.client.force_login(self.alice.user)
        page = self.client.get(reverse("exchange:exchange_apply")).content.decode()
        self.assertIn("formkitSingle", page)
        self.assertIn("Which kind of exchange is this?", page)
        self.assertIn("Your partner consents", page)
        r = self.client.post(reverse("exchange:exchange_apply"), {**self.data(), "is_emergency": "on"})
        self.assertContains(r, "correction. Nothing was submitted.")
        self.assertContains(r, "Required when filing as a documented emergency.")
        self.assertFalse(X.objects.exists())

    @override_settings(FORMKIT_FORMS=())
    def test_switch_off_keeps_the_old_page(self):
        self.client.force_login(self.alice.user)
        self.assertNotContains(self.client.get(reverse("exchange:exchange_apply")), "formkitSingle")
