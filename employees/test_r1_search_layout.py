"""Round 1 issue 2, layout part (2026-12-02): the Find-an-employee form is a one-row search form, not the
table-button style that made the card collapse and the button overlap the field."""
from django.test import TestCase
from django.urls import reverse

from accounts.models import RoleAssignment as R
from homepage.test_role_cards import person


class SearchLayoutTests(TestCase):
    def test_search_form_layout_and_help(self):
        hra = person("r1hra", R.HR_ADMINISTRATOR)
        self.client.force_login(hra.user)
        html = self.client.get(reverse("employees:assignments") + "?q=zzz").content.decode()
        self.assertIn('class="card form-row" role="search"', html)
        self.assertNotIn('class="card row-actions"', html)
        self.assertIn("Type a surname, first name or employee ID, then pick from the list.", html)
        self.assertIn("data-picker-go", html)
        self.assertIn('Searched for "zzz"', html)
