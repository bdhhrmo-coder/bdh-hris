"""Single Official Business / Errand / COH OT request on formkit (Part B, owner approval 2026-12-13): the
one-column page posts the same fields and saves exactly what the old page saved. Made-up data only."""

from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import RoleAssignment
from formkit.testing import same_save

from .models import OfficialRequest, OfficialRequestAction
from .tests import make_employee

KEY = "official_request"


def made():
    return {"request": OfficialRequest.objects.all(), "log": OfficialRequestAction.objects.all()}


class OfficialRequestFormkitTests(TestCase):
    def setUp(self):
        self.employee = make_employee("fkob", "EMP-FKOB")
        self.coh = make_employee("fkcoh", "EMP-FKCOH", role=RoleAssignment.CHIEF_OF_HOSPITAL)
        self.url = reverse("official_requests:request_apply")

    def test_each_type_saves_what_the_old_page_saved(self):
        cases = [
            (self.employee, {"request_type": OfficialRequest.TRAVEL, "start_date": "2026-11-05", "end_date": "2026-11-05",
                             "time_from": "09:00", "time_to": "11:30", "destination": "Municipal Hall",
                             "vehicle": "Service Vehicle", "purpose": "Submit payroll documents"}),
            (self.employee, {"request_type": OfficialRequest.OFFICIAL_BUSINESS, "start_date": "2026-11-09",
                             "end_date": "2026-11-10", "destination": "Puerto Princesa", "expenses_authorized": "PER_DIEM",
                             "transportation_allowed": "Public Transportation", "purpose": "Training"}),
            (self.coh, {"request_type": OfficialRequest.OT_RESTDAY_HOLIDAY, "start_date": "2026-11-07",
                        "end_date": "2026-11-07", "time_from": "08:00", "time_to": "12:00", "purpose": "Board meeting",
                        "hours_requested": "4", "is_restday_or_holiday": "on"}),
        ]
        for who, data in cases:
            self.client.force_login(who.user)
            same_save(self, self.client, self.url, data, made, KEY, skip=("request", "acted_at"))
            OfficialRequest.objects.all().delete()

    @override_settings(FORMKIT_FORMS=(KEY,))
    def test_layout_and_errors(self):
        self.client.force_login(self.employee.user)
        page = self.client.get(self.url).content.decode()
        self.assertIn("formkitSingle", page)
        self.assertIn("COH recommends approval", page)
        self.assertNotIn(f'<option value="{OfficialRequest.OT_RESTDAY_HOLIDAY}"', page)
        r = self.client.post(self.url, {"request_type": OfficialRequest.OFFICIAL_BUSINESS, "start_date": "2026-11-09",
                                        "end_date": "2026-11-08", "purpose": "Training"})
        self.assertContains(r, "correction. Nothing was submitted.")
        self.assertContains(r, 'href="#id_destination"')
        self.assertFalse(OfficialRequest.objects.exists())

    @override_settings(FORMKIT_FORMS=())
    def test_switch_off_keeps_the_old_page(self):
        self.client.force_login(self.employee.user)
        self.assertNotContains(self.client.get(self.url), "formkitSingle")


from orgstructure.models import Section  # noqa: E402

from .models import OfficialRequestBatch, OfficialRequestBatchAction  # noqa: E402
from .test_batch import emp, post_data  # noqa: E402


def made_batch():
    return {"batch": OfficialRequestBatch.objects.all(), "lines": OfficialRequest.objects.all(),
            "log": OfficialRequestBatchAction.objects.all(), "line log": OfficialRequestAction.objects.all()}


BATCH_SKIP = ("batch", "request", "acted_at", "filed_at")


class BatchFormkitTests(TestCase):
    """File for a Group on the three-pane page (key "batch")."""

    def setUp(self):
        self.lab = Section.objects.get(name="Laboratory Section")
        self.sup = emp("fksup", self.lab, "SUPERVISOR")
        self.a = emp("fkstaffa", self.lab)
        self.b = emp("fkstaffb", self.lab)
        self.proc = emp("fkproc", None, "HR_PROCESSOR")
        self.url = reverse("official_requests:batch_file")

    def test_file_saves_what_the_old_page_saved(self):
        self.client.force_login(self.sup.user)
        data = post_data("OFFICIAL_BUSINESS", [self.a, self.b], [{"date": "2027-02-03"}, {"date": "2027-02-04"}])
        saved = same_save(self, self.client, self.url, data, made_batch, "batch", skip=BATCH_SKIP)
        self.assertEqual(len(saved["lines"]), 4)

    def test_one_employee_per_line_saves_the_same(self):
        self.client.force_login(self.proc.user)
        data = post_data("TRAVEL", [self.a, self.b], [{"date": "2027-02-03", "employee": self.a, "time_from": "09:00",
                                                         "time_to": "11:00"}], apply_same=False, vehicle="Service Vehicle")
        same_save(self, self.client, self.url, data, made_batch, "batch", skip=BATCH_SKIP)

    def test_edit_while_pending_saves_the_same(self):
        self.client.force_login(self.sup.user)
        self.client.post(self.url, post_data("OFFICIAL_BUSINESS", [self.a], [{"date": "2027-02-03"}]))
        batch = OfficialRequestBatch.objects.get()
        url = reverse("official_requests:batch_edit", args=[batch.pk])
        data = post_data("OFFICIAL_BUSINESS", [self.a, self.b], [{"date": "2027-02-05"}], apply_same=True,
                         purpose="Changed purpose", resubmit_note="Added a colleague")
        same_save(self, self.client, url, data, made_batch, "batch", skip=BATCH_SKIP)

    @override_settings(FORMKIT_FORMS=("batch",))
    def test_three_panes_route_and_errors(self):
        self.client.force_login(self.sup.user)
        page = self.client.get(self.url).content.decode()
        for text in ("fk-nav", "Type and purpose", "Employees", "Dates and times", "Review and file",
                     "Route for this type", "batchEditor()"):
            self.assertIn(text, page)
        r = self.client.post(self.url, post_data("OFFICIAL_BUSINESS", [], [{"date": "2027-02-03"}], destination=""))
        self.assertContains(r, "correction. Nothing was submitted.")
        self.assertContains(r, 'href="#id_employees"')
        self.assertFalse(OfficialRequestBatch.objects.exists())

    @override_settings(FORMKIT_FORMS=("batch",))
    def test_conflicts_are_shown_inside_the_form(self):
        self.client.force_login(self.sup.user)
        data = post_data("OFFICIAL_BUSINESS", [self.a], [{"date": "2027-02-03"}])
        self.client.post(self.url, data)
        r = self.client.post(self.url, data).content.decode()
        self.assertIn("Conflicts found (1)", r)
        self.assertLess(r.index("csrfmiddlewaretoken", r.index("fk-main")), r.index("Conflicts found"))

    @override_settings(FORMKIT_FORMS=())
    def test_switch_off_keeps_the_old_page(self):
        self.client.force_login(self.sup.user)
        self.assertNotContains(self.client.get(self.url), "fk-nav")
