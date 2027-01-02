"""Incident Reports (CLAUDE.md §36). Made-up people and incidents only."""

import json
import re
from datetime import date, timedelta
from pathlib import Path

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import RoleAssignment as R
from auditlog.aggregation import audit_rows
from employees.models import Holiday
from joborders.testutil import Cast
from notifications.models import Notification

from . import access, f01, rules, services
from .models import CATEGORIES, IncidentAction, IncidentFocal, IncidentReport as IR

SECRET = "zebra-striped-ladder"  # in the text of the reports; must not appear outside the report


@override_settings(INCIDENTS_START_DATE=None)
class Base(TestCase):
    def setUp(self):
        self.c = Cast()
        self.pso = self.c.emp("incpso", self.c.nursing, R.PATIENT_SAFETY_OFFICER)
        self.psc = self.c.emp("incpsc", role=R.PATIENT_SAFETY_COMMITTEE)
        self.hrp = self.c.emp("inchrp", role=R.HR_PROCESSOR)
        self.sysad = self.c.emp("incsys", role=R.SYSTEM_ADMINISTRATOR)
        self.today = timezone.localdate()

    def data(self, **kw):
        d = {"occurred_on": self.today - timedelta(days=1), "occurred_time": "23:59", "area": f"u{self.c.er.pk}",
             "person": "Patient", "patient_case_no": "MOCK-001", "types": ["Patient fall"],
             "what_happened": f"Made-up: {SECRET}", "immediate_action": "Made-up action", "initial_harm": "No harm",
             "item_kept": "NA", "told_UNIT_HEAD": "on", "time_UNIT_HEAD": "08:15"}
        d.update(kw)
        return {k: v for k, v in d.items() if v is not None}

    def send(self, who=None, **kw):
        self.client.force_login((who or self.c.nurse).user)
        res = self.client.post(reverse("incidents:new"), self.data(**kw))
        self.assertEqual(res.status_code, 302, getattr(res, "context", None) and res.context["form"].errors)
        return IR.objects.latest("pk")

    def status(self, who, name, *args):
        self.client.force_login(who.user)
        return self.client.get(reverse(f"incidents:{name}", args=args)).status_code

    def act(self, who, r, action, **kw):
        self.client.force_login(who.user)
        return self.client.post(reverse("incidents:act", args=[r.pk]), {"action": action, **kw})

    def classify(self, r, who=None, **kw):
        self.client.force_login((who or self.pso).user)
        d = {"status": "OPEN", "category": "Patient fall", "harm": "No harm", "severity": "1", "external": "None"}
        d.update(kw)
        return self.client.post(reverse("incidents:classify", args=[r.pk]), d)

    def told(self, who):
        return Notification.objects.filter(recipient=who).count()


class ReportTests(Base):
    def test_sent_to_pso_and_unit_head_only(self):
        r = self.send()
        self.assertEqual((r.status, r.ir_no, r.reporter, r.received_on), (IR.SUBMITTED, None, self.c.nurse, self.today))
        self.assertEqual(r.section, self.c.nursing)
        self.assertEqual(r.notified, {"UNIT_HEAD": "08:15"})
        self.assertEqual((self.told(self.pso), self.told(self.c.unithead)), (1, 1))
        for other in (self.c.cn, self.c.coh, self.c.ao, self.c.hradmin, self.c.nurse):
            self.assertEqual(self.told(other), 0)

    def test_section_head_when_the_area_has_no_unit_head(self):
        self.send(area=f"s{self.c.nursing.pk}")
        self.assertEqual((self.told(self.c.cn), self.told(self.c.unithead)), (1, 0))

    def test_severe_harm_alerts_pso_unit_head_and_coh(self):
        r = self.send(initial_harm="Severe")
        for who in (self.pso, self.c.unithead, self.c.coh):
            self.assertIn("URGENT", Notification.objects.get(recipient=who).message)
        self.assertContains(self.client.get(reverse("incidents:detail", args=[r.pk])), "Call the Patient Safety Officer")

    def test_pso_only_is_hidden_from_the_area(self):
        r = self.send(pso_only="on", initial_harm="Severe")
        self.assertEqual(self.told(self.c.unithead), 0)
        self.assertEqual(self.status(self.c.unithead, "detail", r.pk), 404)
        self.assertEqual(self.status(self.c.cn, "detail", r.pk), 404)
        self.assertEqual(self.status(self.pso, "detail", r.pk), 200)

    def test_no_pso_goes_to_the_coh(self):
        R.objects.filter(role=R.PATIENT_SAFETY_OFFICER).delete()
        self.send()
        self.assertEqual(self.told(self.c.coh), 1)

    def test_form_checks(self):
        self.client.force_login(self.c.nurse.user)
        for bad, field in (({"types": None}, "types"), ({"types": ["Other"]}, "other_type"),
                           ({"occurred_on": self.today + timedelta(days=1)}, "occurred_on"),
                           ({"person": "Visitor/ watcher"}, "person_role"), ({"item_kept": "YES"}, "item_kept_text"),
                           ({"occurred_time": None}, "occurred_time"), ({"area": None}, "area")):
            res = self.client.post(reverse("incidents:new"), self.data(**bad))
            self.assertEqual(res.status_code, 200, bad)
            self.assertIn(field, res.context["form"].errors)
        self.assertFalse(IR.objects.exists())

    def test_fields_of_another_person_type_are_dropped(self):
        r = self.send(person="None", patient_case_no="MOCK-9", person_role="x")
        self.assertEqual((r.patient_case_no, r.person_role), ("", ""))

    def test_reporter_sees_status_and_feedback_but_not_the_review(self):
        r = services.log(self.send(), self.pso.user)
        self.classify(r, remarks="private remark", feedback="Thank you, rail was fixed.")
        self.client.force_login(self.c.nurse.user)
        page = self.client.get(reverse("incidents:detail", args=[r.pk]))
        self.assertContains(page, "Thank you, rail was fixed.")
        self.assertNotContains(page, "private remark")
        self.assertIn("no-store", page["Cache-Control"])
        for name in ("classify", "correct", "f01"):
            self.assertEqual(self.status(self.c.nurse, name, r.pk), 404)
        self.assertEqual(self.act(self.c.nurse, r, "head", head_comments="x").status_code, 404)

    def test_data_privacy_and_exposure_go_to_the_focal_persons(self):
        dpo, ipc = self.c.emp("incdpo"), self.c.emp("incipc")
        services.set_focal(IncidentFocal.DPO, dpo, self.pso.user)
        services.set_focal(IncidentFocal.IPC, ipc, self.pso.user)
        fall, breach = self.send(), self.send(types=["Records/ data privacy/ EMR"])
        self.assertEqual((self.told(dpo), self.told(ipc)), (1, 0))
        self.assertEqual(self.status(dpo, "detail", breach.pk), 200)
        self.assertNotContains(self.client.get(reverse("incidents:detail", args=[breach.pk])), self.c.nurse.full_name)
        self.assertEqual(self.status(dpo, "detail", fall.pk), 404)
        self.assertEqual(self.status(ipc, "detail", breach.pk), 404)
        self.assertEqual(self.status(dpo, "log"), 404)


class AccessTests(Base):
    def test_hr_ao_and_system_administrator_are_shut_out(self):
        r = services.log(self.send(), self.pso.user)
        for who in (self.hrp, self.c.hradmin, self.c.ao, self.sysad, self.c.ictu, self.c.labhead, self.c.labstaff):
            for name, args in (("detail", [r.pk]), ("f01", [r.pk]), ("classify", [r.pk]), ("correct", [r.pk]),
                               ("log", []), ("log_print", []), ("summary", []), ("paper", []), ("settings", [])):
                self.assertEqual(self.status(who, name, *args), 404, (who, name))
            self.assertEqual(self.act(who, r, "log").status_code, 404)

    def test_psc_and_coh_read_but_do_not_change(self):
        r = services.log(self.send(), self.pso.user)
        for who in (self.psc, self.c.coh):
            for name, args in (("detail", [r.pk]), ("log", []), ("log_print", []), ("summary", [])):
                self.assertEqual(self.status(who, name, *args), 200, name)
            for name, args in (("classify", [r.pk]), ("correct", [r.pk]), ("paper", []), ("settings", [])):
                self.assertEqual(self.status(who, name, *args), 404, name)
            self.assertEqual(self.act(who, r, "not_logged", reason="x").status_code, 404)
        r.refresh_from_db()
        self.assertEqual(r.status, IR.OPEN)

    def test_heads_see_their_area_while_open(self):
        r = services.log(self.send(), self.pso.user)
        self.assertEqual(self.status(self.c.unithead, "detail", r.pk), 200)
        self.assertEqual(self.status(self.c.cn, "detail", r.pk), 200)
        self.assertEqual(self.status(self.c.gsuhead, "detail", r.pk), 404)
        self.assertEqual(self.status(self.c.gsuhead, "area"), 200)
        self.assertEqual(self.status(self.c.nurse, "area"), 404)
        self.classify(r, status="CLOSED", closed_on=self.today, feedback="Done")
        self.assertEqual(self.status(self.c.unithead, "detail", r.pk), 404)

    def test_supervisor_line_without_scope_sees_nothing(self):
        self.send()
        loose = self.c.emp("incloose", role=R.SUPERVISOR)
        self.assertFalse(access.is_area_head(loose))
        self.assertFalse(access.area_reports(loose).exists())

    def test_audit_log_and_notices_never_tell_the_story_or_the_reporter(self):
        r = services.log(self.send(), self.pso.user)
        self.classify(r, description=SECRET, remarks=SECRET, review_result=SECRET)
        self.act(self.c.unithead, r, "head", head_comments=SECRET)
        rows = audit_rows(module="Incident Reports")
        self.assertEqual({x["action"] for x in rows}, {"Report sent", "Received and numbered", "PSO entries updated",
                                                       "Unit Head comments saved"})
        self.assertNotIn(SECRET, str(rows))
        self.assertTrue(all(x["actor"] != self.c.nurse.user for x in rows))
        self.assertFalse(Notification.objects.filter(message__contains=SECRET).exists())
        self.assertFalse(IncidentAction.objects.filter(notes__contains=SECRET).exists())

    def test_not_in_system_administration(self):
        from django.contrib import admin
        from notifications.admin import NotificationAdmin

        self.assertFalse([m for m in admin.site._registry if m._meta.app_label == "incidents"])
        self.send()
        self.assertFalse(NotificationAdmin(Notification, admin.site).get_queryset(None)
                         .filter(url__startswith="/incidents/").exists())

    @override_settings(INCIDENTS_START_DATE=date(2999, 1, 11))
    def test_before_the_start_date(self):
        self.client.force_login(self.c.nurse.user)
        self.assertContains(self.client.get(reverse("incidents:new")), "not yet in use")
        self.assertNotContains(self.client.get(reverse("homepage:home")), "Incident Reports")
        self.assertEqual(self.status(self.pso, "settings"), 200)

    def test_menu(self):
        def labels(who):
            self.client.force_login(who.user)
            groups = self.client.get(reverse("incidents:mine")).context["nav_groups"]
            return [i["label"] for g in groups if g["key"] == "incidents" for i in g["items"]]
        mine = ["Report an Incident", "My Incident Reports"]
        self.assertEqual(labels(self.c.nurse), mine)
        self.assertEqual(labels(self.c.hradmin), mine)
        self.assertEqual(labels(self.c.unithead), mine + ["Incidents in My Area"])
        self.assertEqual(labels(self.psc), mine + ["Incident Log", "Incident Summary"])
        self.assertEqual(labels(self.pso), mine + ["Incident Log", "Incident Summary", "Incident Settings"])


class PsoTests(Base):
    def test_numbers_run_by_year_received(self):
        a, b = self.send(), self.send()
        IR.objects.filter(pk=b.pk).update(received_on=date(self.today.year - 1, 12, 31))
        c = self.send()
        for r in (a, b, c):
            self.act(self.pso, r, "log")
            r.refresh_from_db()
        y = self.today.year
        self.assertEqual([a.ir_no, b.ir_no, c.ir_no], [f"IR-{y}-001", f"IR-{y - 1}-001", f"IR-{y}-002"])
        with self.assertRaises(ValidationError):
            services.log(a, self.pso.user)
        with self.assertRaises(IntegrityError), transaction.atomic():
            IR.objects.filter(pk=c.pk).update(ir_no=a.ir_no)
        self.assertEqual(services.next_ir_no(y), f"IR-{y}-003")

    def test_number_after_999(self):
        r = services.log(self.send(), self.pso.user)
        IR.objects.filter(pk=r.pk).update(ir_no=f"IR-{self.today.year}-1000")
        self.assertEqual(services.next_ir_no(self.today.year), f"IR-{self.today.year}-1001")

    def test_not_logged_needs_a_reason_and_uses_no_number(self):
        r = self.send()
        self.act(self.pso, r, "not_logged", reason=" ")
        r.refresh_from_db()
        self.assertEqual(r.status, IR.SUBMITTED)
        self.act(self.pso, r, "not_logged", reason="Same as another report")
        r.refresh_from_db()
        self.assertEqual((r.status, r.ir_no), (IR.NOT_LOGGED, None))
        self.client.force_login(self.c.nurse.user)
        self.assertContains(self.client.get(reverse("incidents:detail", args=[r.pk])), "Same as another report")

    def test_closing_needs_classification_date_and_feedback(self):
        r = services.log(self.send(), self.pso.user)
        for kw in ({}, {"feedback": "x"}, {"closed_on": self.today}, {"feedback": "x", "closed_on": self.today, "severity": ""},
                   {"feedback": "x", "closed_on": self.today - timedelta(days=1)},
                   {"feedback": "x", "closed_on": self.today + timedelta(days=1)}):
            self.assertEqual(self.classify(r, status="CLOSED", **kw).status_code, 200, kw)
        r.refresh_from_db()
        self.assertEqual(r.status, IR.OPEN)
        self.assertEqual(self.classify(r, status="CLOSED", feedback="x", closed_on=self.today).status_code, 302)
        r.refresh_from_db()
        self.assertEqual((r.status, r.closed_on), (IR.CLOSED, self.today))
        self.classify(r, status="REVIEW", feedback="x", closed_on=self.today)
        r.refresh_from_db()
        self.assertEqual((r.status, r.closed_on), (IR.REVIEW, None))
        self.assertEqual([a.action for a in r.actions.all()][-2:], ["close", "reopen"])

    def test_later_found_sentinel_alerts_the_coh(self):
        r = services.log(self.send(), self.pso.user)
        self.classify(r, sentinel="on", severity="3")
        self.assertEqual(self.told(self.c.coh), 1)
        self.classify(r, sentinel="on", severity="4")
        self.assertEqual(self.told(self.c.coh), 1)

    def test_correct_changes_parts_and_logs_field_names_only(self):
        r = services.log(self.send(), self.pso.user)
        self.assertEqual(self.status(self.pso, "correct", r.pk), 200)
        self.client.post(reverse("incidents:correct", args=[r.pk]), self.data(what_happened="Name taken out"))
        r.refresh_from_db()
        self.assertEqual(r.what_happened, "Name taken out")
        self.assertEqual(r.types_list, ["Patient fall"])
        self.assertEqual(r.actions.last().notes, "Fields: What happened?")

    def test_paper_report_anonymous(self):
        self.client.force_login(self.pso.user)
        received = self.today - timedelta(days=1)
        res = self.client.post(reverse("incidents:paper"), self.data(
            received_on=received, occurred_on=received, occurred_time=None, head_comments="Rail repaired"))
        r = IR.objects.get()
        self.assertRedirects(res, reverse("incidents:classify", args=[r.pk]))
        self.assertEqual((r.reporter, r.source, r.received_on, r.status), (None, IR.PAPER, received, IR.OPEN))
        self.assertTrue(r.ir_no)

    def test_unit_head_comments(self):
        r = self.send()
        self.assertEqual(services.head_count(self.c.unithead), 1)
        self.act(self.c.unithead, r, "head", head_comments="Rail repaired")
        r.refresh_from_db()
        self.assertEqual((r.head_comments, r.head_by), ("Rail repaired", self.c.unithead.user))
        self.assertEqual(services.head_count(self.c.unithead), 0)

    def test_waiting_count_for_the_pso(self):
        self.assertEqual(services.pso_count(self.pso), 0)
        r = services.log(self.send(), self.pso.user)
        self.assertEqual(services.pso_count(self.pso), 1)  # not yet classified
        self.classify(r)
        self.assertEqual(services.pso_count(self.pso), 0)
        self.classify(r, severity="4", harm="Severe")
        self.assertEqual(services.pso_count(self.pso), 1)  # SIR needed
        self.assertEqual(services.pso_count(self.psc), 0)


class RuleTests(Base):
    def make(self, **kw):
        d = {"received_on": date(2026, 3, 2), "occurred_on": date(2026, 3, 2), "section": self.c.nursing, "person": "Patient",
             "types": "|Patient fall|", "initial_harm": "Mild", "encoded_by": self.pso.user, "source": IR.PAPER,
             "status": IR.OPEN, "category": "Patient fall", "harm": "Mild", "severity": 2, "head_comments": "x"}
        d.update(kw)
        return IR.objects.create(**d)

    def test_same_results_as_the_f02_excel(self):
        fx = json.loads((Path(__file__).parent / "testdata" / "f02_excel_cases.json").read_text())
        today = date.fromisoformat(fx["today"])
        status = {label: value for value, label in IR.STATUS_CHOICES}
        day = lambda v: date.fromisoformat(v) if v else None
        for n, case in enumerate(fx["cases"]):
            i, x = case["input"], case["excel"]
            r = self.make(received_on=day(i["B"]), occurred_on=day(i["C"]), person=i["E"], category=i.get("F") or "",
                          harm=i.get("H") or "", severity=i.get("I"), sentinel=i.get("J") == "Yes", sir_no=i.get("M") or "",
                          status=status[i["P"]], closed_on=day(i.get("Q")), ir_no=f"IR-X-{n}")
            with self.subTest(case=n):
                self.assertEqual(rules.review_level(r), x["reviewLevel"] or "")
                self.assertEqual(rules.review_due(r), day(x["reviewDue"]))
                self.assertEqual(rules.days_open(r, today), x["daysOpen"])
                shown = [f for f in rules.flags(r, today) if f in (rules.OVERDUE, rules.SIR_NEEDED)]
                # "Enter date closed" cannot happen here: a report cannot be closed without its date.
                self.assertEqual(shown, [f for f in x["flags"] if f != "Enter date closed"])
        s = rules.summary(fx["year"], today)
        for (_, table), key in zip(s["tables"], ("byCategory", "byHarm", "byPerson")):
            self.assertEqual({row["name"]: row["months"] for row in table["rows"]}, fx["summary"][key])
        self.assertEqual({"open": s["open"], "reviewOverdue": s["overdue"], "sentinel": s["sentinel"], "rca": s["rca"]},
                         fx["summary"]["status"])

    def test_unit_review_skips_holidays(self):
        r = self.make(severity=3)
        self.assertEqual(rules.review_due(r), date(2026, 3, 11))
        Holiday.objects.create(date=date(2026, 3, 4), name="Made-up holiday", created_by=self.pso.user)
        self.assertEqual(rules.review_due(r), date(2026, 3, 12))

    def test_moderate_with_system_cause_needs_an_sir(self):
        self.assertFalse(rules.sir_needed(self.make(severity=3)))
        self.assertTrue(rules.sir_needed(self.make(severity=3, system_cause=IR.YES)))
        self.assertFalse(rules.sir_needed(self.make(severity=3, system_cause=IR.YES, sir_no="SIR-1")))
        self.assertFalse(rules.sir_needed(self.make(severity=2, system_cause=IR.YES)))

    def test_late_and_unit_head_flags(self):
        late = self.make(occurred_on=date(2026, 2, 27), head_comments="")
        self.assertEqual(rules.flags(late, date(2026, 3, 3)), [rules.LATE])
        self.assertEqual(rules.flags(late, date(2026, 3, 4)), [rules.HEAD_OVERDUE, rules.LATE])
        online = self.make(source=IR.ONLINE, occurred_on=self.today, occurred_time=rules.parse_time("00:00"))
        self.assertFalse(rules.is_late(online))
        online.occurred_on -= timedelta(days=2)
        self.assertTrue(rules.is_late(online))

    def test_summary_page_and_last_12_months(self):
        r = self.make(occurred_on=self.today - timedelta(days=364), received_on=self.today)
        self.make(occurred_on=self.today - timedelta(days=365), received_on=self.today)
        self.make(status=IR.SUBMITTED, occurred_on=self.today, received_on=self.today)
        self.assertEqual(rules.summary(self.today.year)["last12"], [("Patient fall", 1)])
        self.assertEqual(self.status(self.pso, "summary"), 200)
        self.assertEqual(self.status(self.pso, "detail", r.pk), 200)

    def test_summary_look_is_screen_only_and_changes_no_figure(self):
        self.make(occurred_on=self.today - timedelta(days=1), received_on=self.today)
        self.client.force_login(self.pso.user)
        year = (self.today - timedelta(days=1)).year
        r = self.client.get(reverse("incidents:summary"), {"year": year})
        s = r.context["s"]
        for n in (s["in_year"], s["open"], s["overdue"], s["sentinel"], s["rca"]):
            self.assertContains(r, f'<p class="kpi-value">{n}</p>')
        self.assertContains(r, 'class="has-n"><span>1</span>')
        self.assertContains(r, 'class="shell-v2 inc-summary')
        self.assertNotContains(self.client.get(reverse("incidents:log")), "shell-v2")  # this page only, for now
        for name in ("shell-v2.css", "incident-summary.css"):  # nothing but hiding the icons may reach the printout
            css = (Path(__file__).parents[1] / "static/css" / name).read_text()
            css = re.sub(r"/\*.*?\*/", "", css, flags=re.S).replace("@media print { .is-icon { display: none; } }", "")
            top = re.sub(r"@media screen[^{]*\{(?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*\}|@font-face \{[^{}]*\}", "", css)
            self.assertEqual(top.strip(), "", name)


class PrintTests(Base):
    def text(self, r):
        doc = f01.build_document(r)
        return "\n".join(c.text for t in doc.tables for row in t.rows for c in row.cells)

    def test_f01_is_filled(self):
        r = services.log(self.send(types=["Patient fall", "Other"], other_type="Made-up type"), self.pso.user)
        self.act(self.c.unithead, r, "head", head_comments="Rail repaired")
        self.classify(r, severity="3", harm="Moderate", external="FDA", disclosed="Yes")
        r.refresh_from_db()
        text = self.text(r)
        for part in (r.ir_no, "MOCK-001", "☒ Patient   ☐ Personnel", "☒ Patient fall", "☐ Patient identification",
                     "☒ Other: Made-up type", SECRET, "☒ Unit Head", "Time: 8:15 AM", "☒ No harm", "☒ Not applicable",
                     self.c.nurse.full_name, "Rail repaired", "☒ Unit review", "☐ RCA (PSC)", "☒ FDA",
                     "☐ Yes  ☒ No", "☒ Yes  ☐ No  ☐ N/A"):
            self.assertIn(part, text)

    def test_every_type_has_its_box(self):
        r = services.log(self.send(types=CATEGORIES, other_type="Made-up"), self.pso.user)
        self.assertEqual(sum(self.text(r).count(f"☒ {c}") for c in CATEGORIES), 20)

    def test_prints_are_logged(self):
        r = services.log(self.send(), self.pso.user)
        self.client.force_login(self.pso.user)
        self.assertContains(self.client.get(reverse("incidents:log_print")), r.ir_no)
        self.assertEqual(self.client.get(reverse("incidents:f01", args=[r.pk]))["Content-Type"], "application/pdf")
        self.assertEqual(list(IncidentAction.objects.filter(action__startswith="print").values_list("action", flat=True)),
                         ["print_f02", "print_f01"])


class SectionLayoutTests(Base):
    """The four forms use the section-by-section layout, end with a review step and keep no draft."""

    def test_forms_have_sections_and_a_review_step(self):
        r = self.send()
        self.act(self.pso, r, "log")
        for name, args, keys in (("new", [], "a b c send check"), ("paper", [], "paper a b c e check"),
                                 ("correct", [r.pk], "a b c check"), ("classify", [r.pk], "class review close check")):
            page = self.client.get(reverse(f"incidents:{name}", args=args))
            for key in keys.split():
                self.assertContains(page, f'data-fk-section="{key}"')
            self.assertContains(page, "fk-side-body")
            self.assertNotContains(page, "data-fk-draft")

    def test_a_refused_report_opens_the_section_to_fix(self):
        self.client.force_login(self.c.nurse.user)
        res = self.client.post(reverse("incidents:new"), self.data(what_happened=""))
        self.assertEqual(res.context["fk_start"], "c")
        self.assertEqual(IR.objects.count(), 0)

    def test_every_field_belongs_to_a_section(self):
        from .forms import ClassifyForm, CorrectForm, PaperForm, ReportForm
        from .formspec import CLASSIFY_SPEC, CORRECT_SPEC, PAPER_SPEC, REPORT_SPEC
        for form, spec in ((ReportForm(), REPORT_SPEC), (PaperForm(), PAPER_SPEC), (CorrectForm(), CORRECT_SPEC),
                           (ClassifyForm(), CLASSIFY_SPEC)):
            left = [n for n in form.fields if spec.section_of(n) is None]
            self.assertEqual(left, [], spec.key)
