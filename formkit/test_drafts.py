"""Part C (owner decisions 2026-12-13): drafts and auto-save. A draft is the owner's only, is never a
request (no reference, route, notice or count), and is deleted after FORMKIT_DRAFT_DAYS untouched or once
its form is submitted. Made-up data only."""

import json
from datetime import date, timedelta

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from leave.models import LeaveApplication, LeaveType
from leave.tests import make_employee
from notifications.models import Notification

from . import drafts
from .models import FormDraft

SECRET = "Made-up reason ZQX-17"


@override_settings(FORMKIT_FORMS=("leave", "datechange"), FORMKIT_DRAFT_FORMS=("leave",), FORMKIT_DRAFT_DAYS=15)
class DraftTests(TestCase):
    def setUp(self):
        self.owner = make_employee("drowner", "DR-1", date_hired=date(2018, 1, 1))
        self.other = make_employee("drother", "DR-2", date_hired=date(2018, 1, 1))
        self.url = reverse("leave:leave_apply")
        self.vl = LeaveType.objects.get(code="VL")

    def save(self, who=None, **extra):
        self.client.force_login((who or self.owner).user)
        data = {"fk_draft_key": "leave", "fk_draft_title": "Leave application", "fk_draft_url": self.url,
                "leave_type": self.vl.pk, "justification": SECRET, "csrfmiddlewaretoken": "x"}
        data.update(extra)
        return self.client.post(reverse("formkit:draft_save"), data)

    def config(self, html):
        start = html.index('<script id="fk-draft-config" type="application/json">') + len(
            '<script id="fk-draft-config" type="application/json">')
        return json.loads(html[start:html.index("</script>", start)])

    # -- saving ---------------------------------------------------------------------------------------
    def test_save_creates_a_draft_and_no_request(self):
        r = self.save()
        self.assertEqual(r.status_code, 200)
        j = r.json()
        self.assertTrue(j["saved"].endswith(("AM", "PM")))
        d = FormDraft.objects.get()
        self.assertEqual((d.owner, d.form_key, d.version), (self.owner.user, "leave", 1))
        self.assertEqual(d.data["justification"], SECRET)
        self.assertNotIn("csrfmiddlewaretoken", d.data)
        self.assertEqual(LeaveApplication.objects.count(), 0)   # no record, no reference number
        self.assertEqual(Notification.objects.count(), 0)       # nobody notified

    def test_second_window_gets_a_conflict(self):
        d = self.save().json()
        self.assertEqual(self.save(fk_draft_id=d["id"], fk_draft_version=d["version"]).status_code, 200)
        r = self.save(fk_draft_id=d["id"], fk_draft_version=d["version"])   # the other window's old version
        self.assertEqual(r.status_code, 409)
        self.assertEqual(FormDraft.objects.get().version, 2)

    def test_only_listed_switched_on_forms(self):
        self.assertEqual(self.save(fk_draft_key="datechange").status_code, 400)
        self.assertEqual(self.save(fk_draft_url="https://example.com/x").status_code, 400)
        with override_settings(FORMKIT_FORMS=()):
            self.assertEqual(self.save().status_code, 400)
        self.assertFalse(FormDraft.objects.exists())

    # -- privacy --------------------------------------------------------------------------------------
    def test_nobody_else_sees_continues_or_discards_it(self):
        d = self.save().json()
        self.client.force_login(self.other.user)
        cfg = self.config(self.client.get(f"{self.url}?draft={d['id']}").content.decode())
        self.assertIsNone(cfg["data"])
        self.assertTrue(cfg["missing"])
        self.assertNotContains(self.client.get(reverse("menu_group", args=["mine"])), SECRET)
        self.assertNotContains(self.client.get(reverse("menu_group", args=["mine"])), "Drafts are kept")
        self.assertEqual(self.client.post(reverse("formkit:draft_discard", args=[d["id"]])).status_code, 404)
        r = self.save(self.other, fk_draft_id=d["id"], fk_draft_version=d["version"])
        self.assertEqual(r.status_code, 409)   # not theirs: treated as gone, nothing saved
        self.assertEqual(FormDraft.objects.get().data["justification"], SECRET)
        for url in (reverse("homepage:home"), reverse("leave:my_applications")):
            self.assertNotContains(self.client.get(url), SECRET)

    def test_owner_continues_from_my_requests(self):
        d = self.save().json()
        page = self.client.get(reverse("menu_group", args=["mine"]))
        self.assertContains(page, "Drafts are kept for 15 calendar days after the last change.")
        self.assertContains(page, f'{self.url}?draft={d["id"]}')
        self.assertContains(page, (timezone.localdate() + timedelta(days=15)).strftime("%b %d, %Y"))
        cfg = self.config(self.client.get(f"{self.url}?draft={d['id']}").content.decode())
        self.assertEqual(cfg["data"]["justification"], SECRET)
        self.assertEqual(cfg["draft"]["id"], d["id"])

    def test_discard(self):
        d = self.save().json()
        r = self.client.post(reverse("formkit:draft_discard", args=[d["id"]]), {"next": "/hris/menu/mine/"})
        self.assertRedirects(r, "/hris/menu/mine/", fetch_redirect_response=False)
        self.assertFalse(FormDraft.objects.exists())

    # -- not counted ----------------------------------------------------------------------------------
    def test_not_counted_anywhere(self):
        from homepage import kpis
        self.save()
        self.assertEqual(LeaveApplication.objects.count(), 0)
        self.assertEqual(sum(n for _, n, _ in kpis.returned_to_me(self.owner, self.owner.user)), 0)
        self.assertEqual(sum(n for _, n, _ in kpis.waiting_for_me(self.other, self.other.user)), 0)
        self.assertNotIn(SECRET, self.client.get(reverse("homepage:home")).content.decode())

    # -- submitting -----------------------------------------------------------------------------------
    def submit(self, **data):
        d = self.save().json()
        base = {"leave_type": self.vl.pk, "location": "PH", "start_date": "2027-02-01", "end_date": "2027-02-01",
                "number_of_days": "1", "commutation": "NOT_REQUESTED", "fk_draft_id": d["id"]}
        base.update(data)
        return self.client.post(self.url, base)

    def test_submitted_form_deletes_its_draft(self):
        r = self.submit()
        self.assertEqual(r.status_code, 302)
        self.assertEqual(LeaveApplication.objects.count(), 1)
        self.assertFalse(FormDraft.objects.exists())

    def test_refused_submit_keeps_the_draft_and_runs_the_normal_checks(self):
        r = self.submit(number_of_days="")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(LeaveApplication.objects.count(), 0)
        self.assertTrue(FormDraft.objects.exists())
        cfg = self.config(r.content.decode())
        self.assertIsNone(cfg["data"])                      # what was just typed stays on the page
        self.assertEqual(cfg["draft"]["id"], FormDraft.objects.get().pk)

    def test_someone_elses_draft_id_is_never_deleted(self):
        d = self.save().json()
        self.client.force_login(self.other.user)
        self.client.post(self.url, {"leave_type": self.vl.pk, "location": "PH", "start_date": "2027-02-01",
                                    "end_date": "2027-02-01", "number_of_days": "1",
                                    "commutation": "NOT_REQUESTED", "fk_draft_id": d["id"]})
        self.assertTrue(FormDraft.objects.exists())

    # -- where drafts are offered ---------------------------------------------------------------------
    def test_offered_on_new_filings_of_listed_forms_only(self):
        self.client.force_login(self.owner.user)
        self.assertContains(self.client.get(self.url), 'id="fk-draft-config"')
        self.assertContains(self.client.get(self.url), "Save draft")
        with override_settings(FORMKIT_DRAFT_FORMS=()):
            self.assertNotContains(self.client.get(self.url), "Save draft")
        self.client.post(self.url, {"leave_type": self.vl.pk, "location": "PH", "start_date": "2027-02-01",
                                    "end_date": "2027-02-01", "number_of_days": "1", "commutation": "NOT_REQUESTED"})
        a = LeaveApplication.objects.get()
        self.assertNotContains(self.client.get(reverse("leave:leave_edit", args=[a.pk])), "Save draft")

    def test_no_browser_storage(self):
        import pathlib
        js = (pathlib.Path(__file__).resolve().parent.parent / "static/js/formkit.js").read_text()
        self.assertFalse(any(x in js for x in ("localStorage.", "sessionStorage.", "indexedDB", "document.cookie")),
                         "a draft must not be kept in the browser")

    # -- deleted after 15 days ------------------------------------------------------------------------
    def test_deleted_after_fifteen_days_untouched(self):
        self.save()
        d = FormDraft.objects.get()
        FormDraft.objects.filter(pk=d.pk).update(updated_at=timezone.now() - timedelta(days=14, hours=23))
        self.assertEqual(drafts.purge(), 0)
        self.assertEqual(drafts.live_for(self.owner.user).count(), 1)
        FormDraft.objects.filter(pk=d.pk).update(updated_at=timezone.now() - timedelta(days=15, seconds=1))
        self.assertEqual(drafts.live_for(self.owner.user).count(), 0)   # hidden even before the job runs
        call_command("formkit_purge_drafts", stdout=open("/dev/null", "w"))
        self.assertFalse(FormDraft.objects.exists())

    @override_settings(FORMKIT_DRAFT_DAYS=3)
    def test_days_is_a_setting(self):
        self.save()
        FormDraft.objects.update(updated_at=timezone.now() - timedelta(days=3, seconds=1))
        self.assertEqual(drafts.purge(), 1)
