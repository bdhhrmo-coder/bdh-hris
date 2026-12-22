"""Recruitment, Phase 1 (CLAUDE.md §29): plantilla list and recruitment requests. Made-up data only."""

import io
from datetime import date, timedelta

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from openpyxl import Workbook

from accounts.models import RoleAssignment as R
from auditlog.aggregation import audit_rows
from joborders.testutil import Cast
from notifications.models import Notification

from . import plantilla as P
from . import requests as Q
from .models import PlantillaItem, PlantillaOccupancy, RecruitmentRequest as RR

D = date(2026, 12, 1)


def xlsx(rows, header=None):
    wb = Workbook()
    ws = wb.active
    ws.title = P.SHEET
    ws.append(header or [t for _, t in P.COLUMNS])
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


class RCast(Cast):
    def __init__(self):
        super().__init__()
        self.hrp = self.emp("rhrp", role=R.HR_PROCESSOR)
        self.hradmin2 = self.emp("rhra2", role=R.HR_ADMINISTRATOR)
        self.sec = self.emp("rsec", role=R.HRMPSB_SECRETARIAT)
        for e in (self.nurse, self.labstaff, self.labhead):
            e.item_plantilla_no = ""
            e.save()


def load(c, rows, as_of=D, who=None):
    who = who or c.hradmin
    plan, missing = P.build_plan(xlsx(rows), as_of)
    P.apply_plan(who, who.user, plan, as_of, "ref 1", "copy.xlsx")
    return plan, missing


class PlantillaImportTests(TestCase):
    def setUp(self):
        self.c = RCast()

    def test_first_load_creates_items_holders_and_vacancies(self):
        c = self.c
        load(c, [["N-1", "Nurse II", "15", "Nursing Service Section", c.nurse.employee_id, date(2020, 1, 6), None, ""],
                 ["N-2", "Nurse I", "11", "nursing service section", None, None, date(2026, 10, 1), ""],
                 ["L-1", "Medical Technologist I", "11", None, None, None, None, ""]])
        n1, n2, l1 = (PlantillaItem.objects.get(item_no=x) for x in ("N-1", "N-2", "L-1"))
        self.assertEqual(n1.current.employee, c.nurse)
        self.assertIsNone(n1.vacant_since)
        self.assertEqual(n2.vacant_since, date(2026, 10, 1))
        self.assertEqual(n2.section, c.nursing)  # case ignored
        self.assertEqual(l1.vacant_since, D)  # vacant, no date given: the copy's date
        self.assertEqual(list(P.vacant_items()), [n2, l1])

    def test_errors_block_the_load(self):
        c = self.c
        plan, _ = P.build_plan(xlsx([
            ["X-1", "", None, None, None, None, None, None],                       # no title
            ["X-2", "Nurse I", None, "No Such Section", None, None, None, None],    # bad section
            ["X-3", "Nurse I", None, None, "NOPE-1", None, None, None],             # unknown employee
            ["X-4", "Nurse I", None, None, c.nurse.employee_id, None, None, None],
            ["X-5", "Nurse I", None, None, c.nurse.employee_id, None, None, None],  # same holder twice
            ["X-4", "Nurse I", None, None, None, None, None, None],                 # same item twice
        ]), D)
        self.assertEqual(sum(1 for r in plan if r.errors), 5)
        with self.assertRaises(ValidationError):
            P.apply_plan(c.hradmin, c.hradmin.user, plan, D, "", "f.xlsx")
        self.assertFalse(PlantillaItem.objects.exists())

    def test_reload_changes_holder_and_details_and_lists_missing(self):
        c = self.c
        load(c, [["N-1", "Nurse II", "15", None, c.nurse.employee_id, date(2020, 1, 6), None, ""],
                 ["N-2", "Nurse I", "11", None, None, None, None, ""],
                 ["L-1", "Med Tech I", "11", None, c.labstaff.employee_id, None, None, ""]])
        later = D + timedelta(days=10)
        # The nurse moves to N-2 (promotion the other way, made up); N-1 vacant; L-1 not on this copy.
        plan, missing = load(c, [["N-1", "Nurse II", "16", None, None, None, date(2026, 12, 5), ""],
                                 ["N-2", "Nurse I", "11", None, c.nurse.employee_id, date(2026, 12, 5), None, ""]],
                             as_of=later)
        self.assertEqual([i.item_no for i in missing], ["L-1"])
        n1, n2 = PlantillaItem.objects.get(item_no="N-1"), PlantillaItem.objects.get(item_no="N-2")
        self.assertIsNone(n1.current)
        self.assertEqual(n1.vacant_since, date(2026, 12, 5))
        self.assertEqual(n1.salary_grade, "16")
        self.assertEqual(n2.current.employee, c.nurse)
        old = PlantillaOccupancy.objects.get(item=n1, employee=c.nurse)
        self.assertEqual(old.end_date, date(2026, 12, 4))  # closed the day before, never deleted
        self.assertEqual(PlantillaItem.objects.get(item_no="L-1").current.employee, c.labstaff)  # untouched

    def test_holder_on_an_item_not_in_the_copy_is_an_error(self):
        c = self.c
        load(c, [["L-1", "Med Tech I", "11", None, c.labstaff.employee_id, None, None, ""]])
        plan, _ = P.build_plan(xlsx([["L-2", "Med Tech II", "13", None, c.labstaff.employee_id, None, None, ""]]), D)
        self.assertTrue(plan[0].errors)

    def test_only_hr_admin_loads(self):
        c = self.c
        plan, _ = P.build_plan(xlsx([["A-1", "Nurse I", None, None, None, None, None, None]]), D)
        with self.assertRaises(ValidationError):
            P.apply_plan(c.hrp, c.hrp.user, plan, D, "", "f.xlsx")

    def test_upload_preview_then_confirm_by_page(self):
        c = self.c
        self.client.force_login(c.hradmin.user)
        f = xlsx([["A-1", "Nurse I", "11", None, None, None, None, None]])
        f.name = "copy.xlsx"
        r = self.client.post(reverse("recruitment:import"), {"as_of": "2026-12-01", "file": f})
        self.assertContains(r, "New item")
        self.assertFalse(PlantillaItem.objects.exists())  # preview saves nothing
        r = self.client.post(reverse("recruitment:import"), {"step": "confirm"})
        self.assertRedirects(r, reverse("recruitment:plantilla"))
        self.assertTrue(PlantillaItem.objects.filter(item_no="A-1").exists())
        self.assertIn("Copy loaded", [x["action"].replace("Plantilla: ", "") for x in audit_rows()])


class HolderTests(TestCase):
    def setUp(self):
        self.c = RCast()
        load(self.c, [["N-1", "Nurse II", "15", None, self.c.nurse.employee_id, date(2020, 1, 6), None, ""],
                      ["N-2", "Nurse I", "11", None, None, None, None, ""]])
        self.n1, self.n2 = PlantillaItem.objects.get(item_no="N-1"), PlantillaItem.objects.get(item_no="N-2")

    def test_moving_a_holder_vacates_the_old_item(self):
        c = self.c
        P.set_holder(c.hradmin.user, self.n2, c.nurse, date(2026, 12, 10))
        self.n1.refresh_from_db()
        self.assertEqual(self.n1.vacant_since, date(2026, 12, 10))
        self.assertEqual(PlantillaOccupancy.objects.filter(employee=c.nurse, end_date__isnull=True).get().item, self.n2)

    def test_date_must_be_after_the_present_holder_started(self):
        with self.assertRaises(ValidationError):
            P.set_holder(self.c.hradmin.user, self.n1, None, date(2020, 1, 6))

    def test_database_allows_one_current_holder_per_item(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            PlantillaOccupancy.objects.create(item=self.n1, employee=self.c.labstaff, start_date=D)

    def test_abolish_needs_vacant_item_and_reason(self):
        c = self.c
        with self.assertRaises(ValidationError):
            P.set_status(c.hradmin, c.hradmin.user, self.n1, True, "Abolished per letter")  # held
        with self.assertRaises(ValidationError):
            P.set_status(c.hradmin, c.hradmin.user, self.n2, True, " ")
        with self.assertRaises(ValidationError):
            P.set_status(c.hrp, c.hrp.user, self.n2, True, "letter")  # not HR Admin
        P.set_status(c.hradmin, c.hradmin.user, self.n2, True, "PHRMO letter 12")
        self.assertNotIn(self.n2, P.vacant_items())

    def test_checks_against_employee_records(self):
        c = self.c
        why = {(i.item_no if i else None, e.pk): w for i, e, w in P.masterlist_checks()}
        self.assertIn(("N-1", c.nurse.pk), why)  # employee record has no item no.
        self.assertIn((None, c.labstaff.pk), why)  # regular, holds no item
        c.nurse.item_plantilla_no = "n-1"
        c.nurse.save()
        why = {(i.item_no if i else None, e.pk) for i, e, w in P.masterlist_checks()}
        self.assertNotIn(("N-1", c.nurse.pk), why)


F01 = {"date_required": date(2099, 1, 1), "vacancy_reason": "RESIGNATION", "nature": RR.NATURE_REPLACEMENT,
       "replaces_name": "Former Nurse", "hiring_mode": "ORIGINAL"}


class RequestTests(TestCase):
    def setUp(self):
        self.c = RCast()
        load(self.c, [["N-2", "Nurse I", "11", "Nursing Service Section", None, None, date(2026, 10, 1), ""],
                      ["L-1", "Medical Technologist I", "11", "Laboratory Section", None, None, date(2026, 10, 1), ""]])
        self.item = PlantillaItem.objects.get(item_no="N-2")

    def file(self, who=None, **kw):
        who = who or self.c.hrp
        data = dict(F01, item=self.item, justification="Ward is short of nurses.")
        data.update(kw)
        return Q.file_request(who, who.user, RR.PLANTILLA, data)

    def to_coh(self, r):
        c = self.c
        Q.act(c.ao, c.ao.user, r, "recommend")
        Q.act(c.coh, c.coh.user, r, "approve")
        r.refresh_from_db()
        return r

    def test_plantilla_route_to_the_capitol(self):
        c = self.c
        r = self.file()
        self.assertEqual(r.reference, f"REC-{timezone.localdate().year}-0001")
        self.assertEqual(Q.stage_text(r), "Waiting: AO")  # F01: no HR Administrator step (P3)
        self.assertFalse(Q.may_act(c.hradmin, c.hradmin.user, r))
        self.assertFalse(Q.may_act(c.coh, c.coh.user, r))  # AO before COH
        Q.act(c.ao, c.ao.user, r, "recommend")
        r.refresh_from_db()
        self.assertEqual(Q.stage_text(r), "Waiting: COH")
        Q.act(c.coh, c.coh.user, r, "approve")
        r.refresh_from_db()
        self.assertEqual(r.status, RR.APPROVED)
        self.assertFalse(Q.may_record_capitol(c.hradmin, r))  # HR files it first
        with self.assertRaises(ValidationError):
            Q.record_capitol(c.hradmin, c.hradmin.user, r, "forward", timezone.localdate())
        self.assertFalse(Q.may_mark_filed(c.hrp, c.hrp.user, r))  # the filer never files it
        Q.mark_filed(c.hradmin, c.hradmin.user, r)
        r.refresh_from_db()
        self.assertEqual(Q.stage_text(r), "Filed by HR, waiting: HR to forward to the Capitol")
        self.assertFalse(Q.may_record_capitol(c.hrp, r))  # the filer never records it
        Q.record_capitol(c.hradmin, c.hradmin.user, r, "forward", timezone.localdate(), "T-1")
        Q.record_capitol(c.hradmin, c.hradmin.user, r, "capitol_approve", timezone.localdate(), "Gov-1")
        r.refresh_from_db()
        self.assertEqual(r.status, RR.CAPITOL_APPROVED)
        self.assertTrue(Notification.objects.filter(recipient=c.hrp, message__contains=r.reference).exists())

    def test_immediate_head_files_for_own_section_only(self):
        c = self.c
        with self.assertRaises(ValidationError):  # N-2 is a Nursing item
            self.file(who=c.labhead)
        lab_item = PlantillaItem.objects.get(item_no="L-1")
        r = self.file(who=c.labhead, item=lab_item)
        self.assertEqual(r.section, c.lab)
        r2 = self.file(who=c.unithead)  # an ER unit head, Nursing item
        self.assertEqual(r2.unit, c.er)
        self.assertTrue(Q.may_view(c.cn, r2))  # the Chief Nurse sees the section's requests
        self.assertTrue(Q.may_view(c.unithead, r2))
        self.assertFalse(Q.may_view(c.labhead, r2))
        self.assertFalse(Q.may_prepare(c.nurse, RR.PLANTILLA))

    def test_f01_fields_checked(self):
        with self.assertRaises(ValidationError) as cm:
            self.file(date_required=None, vacancy_reason="", nature="", hiring_mode="", replaces_name="")
        msgs = " ".join(cm.exception.messages)
        for words in ("date the post is required", "reason for the vacancy", "nature of the request",
                      "mode of hiring"):
            self.assertIn(words, msgs)
        with self.assertRaises(ValidationError) as cm:
            self.file(replaces_name="")
        self.assertIn("employee to replace", " ".join(cm.exception.messages))
        with self.assertRaises(ValidationError):  # other reason needs words
            self.file(vacancy_reason="OTHER")
        with self.assertRaises(ValidationError):  # a new post needs a justification
            self.file(nature=RR.NATURE_NEW, justification="")
        r = self.file(justification="")  # a replacement may skip it, as on the form
        self.assertEqual(r.replaces_name, "Former Nurse")

    def test_no_self_and_no_two_steps(self):
        c = self.c
        R.objects.create(employee=c.ao, role=R.HR_ADMINISTRATOR)
        r = self.file(who=c.hradmin)
        self.assertFalse(Q.may_act(c.hradmin, c.hradmin.user, r))  # never at any step of their own
        Q.act(c.ao, c.ao.user, r, "recommend")
        Q.act(c.coh, c.coh.user, r, "approve")
        r.refresh_from_db()
        self.assertFalse(Q.may_mark_filed(c.ao, c.ao.user, r))  # holds HR too, but recommended it
        self.assertTrue(Q.may_mark_filed(c.hrp, c.hrp.user, r))
        self.assertFalse(Q.may_mark_filed(c.hradmin, c.hradmin.user, r))  # the filer

    def test_return_needs_remark_and_resubmit_restarts(self):
        c = self.c
        r = self.file()
        with self.assertRaises(ValidationError):
            Q.act(c.ao, c.ao.user, r, "return", " ")
        Q.act(c.ao, c.ao.user, r, "recommend")
        Q.act(c.coh, c.coh.user, r, "return", "Add the patient load figures.")
        r.refresh_from_db()
        self.assertEqual(r.status, RR.RETURNED)
        Q.edit_request(c.hrp, c.hrp.user, r, dict(F01, item=self.item, justification="Ward is short; 40 beds."))
        r.refresh_from_db()
        self.assertEqual(r.status, RR.SUBMITTED)
        self.assertTrue(Q.may_act(c.ao, c.ao.user, r))  # starts again at the first step

    def test_capitol_return_goes_back_to_the_filer(self):
        c = self.c
        r = self.to_coh(self.file())
        Q.mark_filed(c.hradmin, c.hradmin.user, r)
        with self.assertRaises(ValidationError):  # before the COH approved it
            Q.record_capitol(c.hradmin, c.hradmin.user, r, "forward", timezone.localdate() - timedelta(days=1))
        Q.record_capitol(c.hradmin, c.hradmin.user, r, "forward", timezone.localdate())
        with self.assertRaises(ValidationError):
            Q.record_capitol(c.hradmin, c.hradmin.user, r, "capitol_return", timezone.localdate())  # no remark
        with self.assertRaises(ValidationError):  # before it was forwarded
            Q.record_capitol(c.hradmin, c.hradmin.user, r, "capitol_return", timezone.localdate() - timedelta(days=1),
                             "", "x")
        Q.record_capitol(c.hradmin, c.hradmin.user, r, "capitol_return", timezone.localdate(), "", "Attach the PSIPOP")
        r.refresh_from_db()
        self.assertEqual(r.status, RR.RETURNED)
        self.assertTrue(Q.may_edit(c.hrp, r))

    def test_one_live_request_per_vacancy_and_held_items_refused(self):
        c = self.c
        self.file()
        with self.assertRaises(ValidationError):
            self.file()
        other = PlantillaItem.objects.create(item_no="N-9", position_title="Nurse I")
        PlantillaOccupancy.objects.create(item=other, employee=c.nurse, start_date=D)
        with self.assertRaises(ValidationError):
            self.file(item=other)

    def test_cosp_route_immediate_head_files(self):
        c = self.c
        data = dict(F01, area=Q.area_key(c.lab), position_title="Laboratory Aide", workers_needed="2",
                    duration_months="6", funding=RR.FUND_PGP, duties="Specimen runs", nature=RR.NATURE_ADDITIONAL,
                    justification="Two more aides for the night shift.")
        with self.assertRaises(ValidationError):
            Q.file_request(c.hrp, c.hrp.user, RR.COSP, data)  # HR does not file COSP requests
        with self.assertRaises(ValidationError):
            Q.file_request(c.cn, c.cn.user, RR.COSP, data)  # not the head of that section
        r = Q.file_request(c.labhead, c.labhead.user, RR.COSP, data)
        for who, action in ((c.ao, "recommend"), (c.coh, "approve")):
            self.assertTrue(Q.may_act(who, who.user, r), action)
            Q.act(who, who.user, r, action)
            r.refresh_from_db()
        self.assertEqual(r.status, RR.APPROVED)
        self.assertTrue(Q.may_cancel(c.hradmin, r))
        Q.mark_filed(c.hrp, c.hrp.user, r)
        r.refresh_from_db()
        self.assertEqual(r.status, Q.FINAL[RR.COSP])
        self.assertFalse(Q.may_record_capitol(c.hradmin, r))  # COSP never goes to the Capitol
        self.assertFalse(Q.may_cancel(c.hradmin, r))
        self.assertTrue(Q.may_view(c.labhead, r))
        self.assertFalse(Q.may_view(c.cn, r))
        # a unit head files for their own unit
        r2 = Q.file_request(c.unithead, c.unithead.user, RR.COSP, dict(data, area=Q.area_key(c.nursing, c.er)))
        self.assertEqual((r2.section, r2.unit), (c.nursing, c.er))

    def test_waiting_counts_and_audit(self):
        c = self.c
        r = self.file()
        self.assertEqual(Q.waiting_count(c.ao, c.ao.user), 1)
        self.assertEqual(Q.waiting_count(c.coh, c.coh.user), 0)
        Q.act(c.ao, c.ao.user, r, "recommend")
        self.assertEqual(Q.waiting_count(c.coh, c.coh.user), 1)
        Q.act(c.coh, c.coh.user, r, "approve")
        self.assertEqual(Q.waiting_count(c.hradmin, c.hradmin.user), 1)  # HR to file
        self.assertEqual(Q.waiting_count(c.hrp, c.hrp.user), 0)  # the filer
        acts = [x["action"] for x in audit_rows() if x["module"] == "Recruitment"]
        self.assertIn("Recommended (AO)", acts)


class PageTests(TestCase):
    def setUp(self):
        self.c = RCast()
        load(self.c, [["N-2", "Nurse I", "11", None, None, None, None, ""],
                      ["N-1", "Nurse II", "15", None, self.c.nurse.employee_id, None, None, ""]])

    def test_who_opens_the_pages(self):
        c = self.c
        for who in (c.hrp, c.hradmin, c.ao, c.coh, c.sec):
            self.client.force_login(who.user)
            self.assertEqual(self.client.get(reverse("recruitment:plantilla")).status_code, 200, who)
            self.assertEqual(self.client.get(reverse("recruitment:requests")).status_code, 200, who)
        for who in (c.nurse, c.labhead):
            self.client.force_login(who.user)
            self.assertEqual(self.client.get(reverse("recruitment:plantilla")).status_code, 403)
        self.client.force_login(c.labhead.user)  # section head: requests only
        self.assertEqual(self.client.get(reverse("recruitment:requests")).status_code, 200)
        for name in ("recruitment:postings", "recruitment:applicants"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 403)
        self.client.force_login(c.nurse.user)
        self.assertEqual(self.client.get(reverse("recruitment:requests")).status_code, 403)
        self.client.force_login(c.hrp.user)  # HR Processor cannot load a copy
        self.assertEqual(self.client.get(reverse("recruitment:import")).status_code, 403)

    def test_pages_render_and_flow(self):
        c = self.c
        item = PlantillaItem.objects.get(item_no="N-2")
        self.client.force_login(c.hrp.user)
        self.assertContains(self.client.get(reverse("recruitment:plantilla") + "?tab=vacant"), "Prepare request")
        self.assertContains(self.client.get(reverse("recruitment:plantilla") + "?tab=checks"), "What to check")
        self.assertEqual(self.client.get(reverse("recruitment:plantilla") + "?format=xlsx").status_code, 200)
        self.assertContains(self.client.get(reverse("recruitment:item", args=[item.pk])), "Prepare a recruitment")
        r = self.client.post(reverse("recruitment:request_new"), {
            "track": "PLANTILLA", "item": item.pk, "justification": "Needed.", "date_required": "2099-01-01",
            "vacancy_reason": "RETIREMENT", "nature": "NEW", "hiring_mode": "EXTERNAL"})
        req = RR.objects.get()
        self.assertRedirects(r, reverse("recruitment:request", args=[req.pk]))
        self.client.force_login(c.hradmin.user)
        self.assertContains(self.client.get(reverse("recruitment:requests") + "?tab=all"), req.reference)
        self.client.force_login(c.ao.user)
        self.assertContains(self.client.get(reverse("homepage:home")), reverse("recruitment:requests"))
        page = self.client.get(reverse("recruitment:request", args=[req.pk]))
        self.assertContains(page, "Your step: AO")
        self.client.force_login(c.nurse.user)
        self.assertEqual(self.client.get(reverse("recruitment:request", args=[req.pk])).status_code, 404)

    def test_menu(self):
        c = self.c
        self.client.force_login(c.hradmin.user)
        page = self.client.get(reverse("homepage:home")).content.decode()
        self.assertIn(reverse("recruitment:plantilla"), page)
        self.client.force_login(c.nurse.user)
        page = self.client.get(reverse("homepage:home")).content.decode()
        self.assertNotIn(reverse("recruitment:plantilla"), page)
