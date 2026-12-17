"""fix-r5 item 3: act from "Vehicle Requests to Act On". Same checks, status, notice and history line as the
request page; only the actions the person may take; a reason is required to return or disapprove. Made-up data."""
from datetime import timedelta

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from notifications.models import Notification

from .models import VehicleRequest as V
from .tests import VCast, standalone

HX = {"HTTP_HX_REQUEST": "true"}


@override_settings(VEHICLES_START_DATE=None)
class VehicleBoardTests(TestCase):
    def setUp(self):
        self.c = VCast()
        self.day = timezone.localdate() + timedelta(days=3)
        self.vr = standalone(self.c, self.c.labstaff, self.day)  # waits for the Laboratory head to note it

    def page(self, emp):
        self.client.force_login(emp.user)
        return self.client.get(reverse("vehicles:approvals"))

    def post(self, emp, action, **extra):
        self.client.force_login(emp.user)
        return self.client.post(reverse("vehicles:act", args=[self.vr.pk]),
                                {"action": action, "board": "vrn", **extra}, **HX)

    def test_office_head_sees_note_return_disapprove_only(self):
        html = self.page(self.c.labhead).content.decode()
        self.assertIn('value="endorse"', html)
        self.assertIn(">Note</button>", html)
        self.assertIn(">Return</button>", html)
        self.assertIn(">Disapprove</button>", html)
        self.assertNotIn('value="approve"', html)                    # not this person's step
        self.assertIn(f"Note {self.vr.reference}?", html)            # the short confirmation line
        self.assertIn("Made-up warehouse", html)                      # with the main facts
        self.assertIn(f'href="{reverse("vehicles:detail", args=[self.vr.pk])}"', html)  # reference link kept

    def test_others_see_no_buttons(self):
        for emp in (self.c.labstaff, self.c.ao, self.c.nurse):          # requester, AO before the note, outsider
            html = self.page(emp).content.decode()
            self.assertNotIn('name="board"', html)

    def test_note_from_the_row_gives_the_same_result_as_the_page(self):
        r = self.post(self.c.labhead, "endorse")
        self.vr.refresh_from_db()
        self.assertEqual(self.vr.status, V.NOTED)
        self.assertEqual([a.action for a in self.vr.actions.all()], ["file", "endorse"])
        self.assertTrue(Notification.objects.filter(recipient=self.c.ao).exists())  # the AO is told, as before
        body = r.content.decode()
        self.assertIn("<tbody", body)                                   # just the row, no page
        self.assertIn(f"Noted {self.vr.reference}.", body)
        self.assertIn(f"Open {self.vr.reference}", body)                # it left the list: message + link
        self.assertNotIn("<html", body)

    def test_approve_on_the_row_then_the_row_leaves(self):
        self.post(self.c.labhead, "endorse")
        self.client.force_login(self.c.ao.user)
        html = self.client.get(reverse("vehicles:approvals")).content.decode()
        self.assertIn(f"Approve {self.vr.reference}?", html)
        r = self.client.post(reverse("vehicles:act", args=[self.vr.pk]), {"action": "approve", "board": "vra"}, **HX)
        self.vr.refresh_from_db()
        self.assertEqual(self.vr.status, V.APPROVED)
        self.assertContains(r, f"Approved {self.vr.reference}.")
        self.assertTrue(Notification.objects.filter(recipient=self.c.disp).exists())

    def test_return_and_disapprove_need_a_reason(self):
        for action in ("return", "reject"):
            r = self.post(self.c.labhead, action, notes="  ")
            self.vr.refresh_from_db()
            self.assertEqual(self.vr.status, V.FILED)
            self.assertContains(r, "Nothing was changed.")
            self.assertContains(r, 'class="board-err"')
        r = self.post(self.c.labhead, "return", notes="Add the made-up item list.")
        self.vr.refresh_from_db()
        self.assertEqual(self.vr.status, V.RETURNED)
        self.assertContains(r, f"Returned {self.vr.reference}.")

    def test_someone_who_may_not_act_changes_nothing(self):
        r = self.post(self.c.nurse, "endorse")
        self.assertIn(r.status_code, (404, 200))
        self.vr.refresh_from_db()
        self.assertEqual(self.vr.status, V.FILED)

    def test_without_htmx_it_still_works_and_lands_on_the_request(self):
        self.client.force_login(self.c.labhead.user)
        r = self.client.post(reverse("vehicles:act", args=[self.vr.pk]), {"action": "endorse", "board": "vrn"})
        self.assertRedirects(r, reverse("vehicles:detail", args=[self.vr.pk]), fetch_redirect_response=False)
        self.vr.refresh_from_db()
        self.assertEqual(self.vr.status, V.NOTED)

    def test_buttons_are_text_and_reason_box_sits_on_the_row(self):
        html = self.page(self.c.labhead).content.decode()
        self.assertIn('class="board-panel"', html)
        self.assertNotIn("confirm(", html)                              # no pop-up window
        self.assertIn('aria-label="Actions for', html)
