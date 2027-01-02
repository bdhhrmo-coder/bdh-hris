"""fix-r5 item 5: Types and positions editor with tick boxes; same data as before. Made-up positions."""
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from io import StringIO

from accounts.models import RoleAssignment as R
from employees.models import Position
from employees.positions import title_key
from leave.tests import make_employee

from .models import CredentialType
from .positions_check import suspicious_titles


class TypesEditorTests(TestCase):
    def setUp(self):
        self.hra = make_employee("demo_lic_hra", "DEMO-LIC1", role=R.HR_ADMINISTRATOR)
        titles = ["Nurse II", "administrative aide I", "Zoo Keeper (made-up)", "Medical Technologist II",
                  "ADMINISTRATIVE SUPPORT AIDE II", "Nurse II/ Chief Nurse", "Nurse II / Chief Nurse"]
        self.pos = {t: Position.objects.get_or_create(title_key=title_key(t), defaults={"title": t})[0] for t in titles}
        self.ct = CredentialType.objects.create(name="Made-up License", issued_by="Made-up Board")
        self.ct.positions.set([self.pos["Nurse II"], self.pos["Medical Technologist II"]])
        self.client.force_login(self.hra.user)

    def page(self):
        return self.client.get(reverse("licenses:types")).content.decode()

    def test_tick_boxes_replace_the_multi_select(self):
        html = self.page()
        self.assertNotIn("<select name=\"positions\" multiple", html)
        self.assertNotIn("Hold Ctrl", html)
        self.assertIn('type="checkbox" name="positions"', html)
        for text in ("Search positions", "Tick all shown", "Clear all shown", "Show selected only",
                     'data-noun="position"', ">Cancel</button>", ">Save</button>"):
            self.assertIn(text, html)
        self.assertEqual(html.count('data-checkgroup data-noun="position"'), CredentialType.objects.count() + 1)

    def test_table_shows_count_and_show_list_not_a_long_text(self):
        html = self.page()
        self.assertIn("2 positions", html)
        self.assertIn("Show list", html)

    def test_positions_are_a_to_z_whatever_the_capitals(self):
        html = self.page()
        start = html.index('id="edit-')
        a, b = html.index("<span>administrative aide I</span>", start), html.index("<span>Nurse II</span>", start)
        z = html.index("<span>Zoo Keeper (made-up)</span>", start)
        self.assertLess(a, b)
        self.assertLess(b, z)

    def test_ticked_positions_are_checked(self):
        html = self.page()
        self.assertIn(f'value="{self.pos["Nurse II"].pk}" checked', html)
        self.assertNotIn(f'value="{self.pos["Zoo Keeper (made-up)"].pk}" checked', html)

    def test_save_posts_the_same_field_and_keeps_the_rules(self):
        ids = [self.pos["Nurse II"].pk, self.pos["Zoo Keeper (made-up)"].pk]
        self.client.post(reverse("licenses:types"), {"pk": self.ct.pk, "name": "Made-up License", "kind": "LICENSE",
                                                     "issued_by": "Made-up Board", "positions": ids})
        self.assertEqual(set(self.ct.positions.values_list("pk", flat=True)), set(ids))
        self.client.post(reverse("licenses:types"), {"name": "Made-up Cert", "kind": "CERTIFICATE",
                                                     "positions": [self.pos["Nurse II"].pk]})
        self.assertEqual(list(CredentialType.objects.get(name="Made-up Cert").positions.all()),
                         [self.pos["Nurse II"]])

    def test_position_title_check_lists_and_changes_nothing(self):
        self.before = Position.objects.count()
        found = suspicious_titles()
        kinds = {(k, tuple(t)) for k, t, _ in found}
        self.assertIn(("Possibly the same", ("Nurse II / Chief Nurse", "Nurse II/ Chief Nurse")), kinds)
        self.assertIn(("All capitals", ("ADMINISTRATIVE SUPPORT AIDE II",)), kinds)
        out = StringIO()
        call_command("check_position_titles", stdout=out)
        self.assertIn("Nothing was changed.", out.getvalue())
        self.assertEqual(Position.objects.count(), self.before)
