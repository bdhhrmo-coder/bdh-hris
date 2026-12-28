"""The Dashboard's Patient Safety tab (made-up incidents only): who may open it, and that it always agrees with
the Incident Summary."""

from datetime import date, timedelta
from io import BytesIO

from django.test import override_settings
from django.urls import reverse
from openpyxl import load_workbook

from accounts.models import RoleAssignment as R
from incidents import rules
from incidents.models import IncidentReport as IR
from incidents.tests import SECRET, Base as IncidentBase

from . import attention, snapshots
from .measures import REGISTRY, SAFETY, Ctx, by_domain
from .models import AccessLog, Snapshot

DAY = date(2027, 6, 15)


@override_settings(DASHBOARD_V2=True)
class Base(IncidentBase):
    def setUp(self):
        super().setUp()
        self.coh = self.c.emp("inccoh", role=R.CHIEF_OF_HOSPITAL)
        self.ao = self.c.emp("incao", role=R.ADMINISTRATIVE_OFFICER)
        self.hra = self.c.emp("inchra", role=R.HR_ADMINISTRATOR)
        self.n = 0

    def make(self, day, category="Patient fall", harm="No harm", severity=1, status=IR.OPEN, **kw):
        self.n += 1
        d = dict(ir_no=f"IR-T-{self.n:03d}", occurred_on=day, received_on=day, section=self.c.nursing, unit=self.c.er,
                 person="Patient", types="|Patient fall|", what_happened=SECRET, immediate_action="Made-up",
                 initial_harm="No harm", category=category, harm=harm, severity=severity, status=status,
                 encoded_by=self.pso.user, source=IR.PAPER)
        d.update(kw)
        return IR.objects.create(**d)

    def some(self):
        t = self.today
        self.make(t)
        self.make(t - timedelta(days=20), severity=2, harm="Mild", person="Personnel")
        self.make(t - timedelta(days=60), "Medication/ IV fluid", "Severe", 4)
        self.make(t - timedelta(days=90), "Medication/ IV fluid", "Moderate", 3, IR.CLOSED, system_cause="YES")
        self.make(t - timedelta(days=5), "", "", None, initial_harm="Death")
        self.make(t - timedelta(days=400), "Other", "Death", 5, sentinel=True)
        self.make(t, ir_no=None, status=IR.SUBMITTED)
        self.make(t, ir_no=None, status=IR.NOT_LOGGED)

    def get(self, who, url, **params):
        self.client.force_login(who.user)
        return self.client.get(url, params)

    def page(self, who=None, **params):
        return self.get(who or self.pso, reverse("dashboard:safety"), **params)


class AccessTests(Base):
    def urls(self):
        return ([reverse("dashboard:safety"), reverse("dashboard:safety") + "?format=xlsx"]
                + [reverse("dashboard:v2_list", args=[m.id]) for m in by_domain(SAFETY)])

    def test_only_the_readers_of_the_incident_log(self):
        self.some()
        for who in (self.pso, self.psc, self.coh):
            for url in self.urls():
                self.assertEqual(self.get(who, url).status_code, 200, (who, url))
        for who in (self.hrp, self.hra, self.ao, self.sysad, self.c.nurse, self.c.unithead):
            for url in self.urls():
                self.assertEqual(self.get(who, url).status_code, 404, (who, url))

    def test_pso_gets_no_staff_figures(self):
        for name, args in [("dashboard_home", []), ("dashboard_classic", []), ("v2_domain", ["workforce"]),
                           ("v2_list", ["WF-01"]), ("v2_actions", []), ("v2_dictionary", []), ("v2_settings", []),
                           ("leave_balance_report", []), ("application_summary_report", []), ("v2_access_log", [])]:
            self.assertEqual(self.get(self.pso, reverse(f"dashboard:{name}", args=args)).status_code, 403, name)
        res = self.page()
        self.assertNotContains(res, reverse("dashboard:v2_domain", args=["workforce"]))
        self.assertNotContains(res, "iometric")
        res = self.get(self.pso, reverse("dashboard:v2_trends"), measure="WF-01")
        self.assertEqual({m.domain for m in res.context["measures"]}, {SAFETY})
        self.assertEqual(res.context["m"].domain, SAFETY)

    def test_hr_and_ao_never_meet_an_incident_figure(self):
        self.some()
        for who in (self.hra, self.ao):
            for name in ("dashboard_home", "v2_dictionary", "v2_trends", "v2_actions", "v2_settings", "v2_access_log"):
                res = self.get(who, reverse(f"dashboard:{name}"), **({"measure": "PS-01"} if name == "v2_trends" else {}))
                self.assertEqual(res.status_code, 200, name)
                self.assertNotContains(res, ">PS-0", msg_prefix=name)
                self.assertNotContains(res, "Incidents reported", msg_prefix=name)
                self.assertNotContains(res, reverse("dashboard:safety"), msg_prefix=name)
        found = attention.problems(Ctx(self.today, self.today, ""))
        self.assertFalse([p for p in found if "ncident" in p.title])
        first = self.today.replace(day=1) - timedelta(days=1)
        snapshots.take(first.year, first.month)
        self.assertTrue(Snapshot.objects.exists())
        self.assertFalse(Snapshot.objects.filter(measure__startswith="PS-").exists())

    def test_coh_has_the_tab_and_the_pso_a_menu_link(self):
        self.assertContains(self.get(self.coh, reverse("dashboard:dashboard_home")), "Patient Safety</a>")
        self.assertContains(self.get(self.pso, reverse("incidents:log")), "Patient Safety Dashboard")
        self.assertNotContains(self.get(self.coh, reverse("incidents:log")), "Patient Safety Dashboard")

    def test_off_with_either_switch(self):
        with override_settings(DASHBOARD_V2=False):
            self.assertEqual(self.page().status_code, 404)
            self.assertNotContains(self.get(self.pso, reverse("incidents:log")), "Patient Safety Dashboard")
        with override_settings(INCIDENTS_START_DATE=self.today + timedelta(days=1)):
            self.assertEqual(self.page().status_code, 404)
            self.assertNotContains(self.get(self.coh, reverse("dashboard:dashboard_home")), "Patient Safety</a>")

    def test_never_what_a_report_says(self):
        self.some()
        for url in self.urls()[:1] + self.urls()[2:]:
            self.assertNotContains(self.get(self.pso, url), SECRET)
        self.assertEqual(self.get(self.pso, reverse("dashboard:v2_list", args=["PS-01"]), format="xlsx").status_code, 404)
        self.assertTrue(AccessLog.objects.filter(page="Patient Safety").exists())
        self.assertFalse(AccessLog.objects.filter(detail__contains="IR-T").exists())


class FigureTests(Base):
    def test_same_figures_as_the_incident_summary(self):
        self.some()
        for year in {self.today.year, self.today.year - 1, (self.today - timedelta(days=400)).year}:
            s = rules.summary(year)
            res = self.page(period="year", year=year)
            value = {c["m"].id: c["res"].value for c in res.context["period_cards"] + res.context["now_cards"]}
            self.assertEqual((value["PS-01"] or 0, value["PS-03"] or 0, value["PS-05"], value["PS-06"]),
                             (s["in_year"], s["rca"], s["open"], s["overdue"]))
            self.assertEqual(res.context["unclassified"], s["unclassified"])
            for mine, (title, theirs) in zip(res.context["tables"], s["tables"]):
                self.assertEqual(mine["title"], title)
                counts = {r["name"]: r["counts"][0] for r in mine["rows"] if r["name"] != "Not yet classified"}
                self.assertEqual({k: v for k, v in counts.items() if v},
                                 {r["name"]: r["total"] for r in theirs["rows"] if r["total"]})

    def test_everything_on_the_page_adds_up(self):
        self.some()
        res = self.page(period="year", year=self.today.year)
        for t in res.context["tables"]:
            for k, total in enumerate(t["total"]):
                if total is not None:
                    self.assertEqual(sum(r["counts"][k] for r in t["rows"]), total)
        rv = res.context["reviews"]
        now = {c["m"].id: c["res"].value for c in res.context["now_cards"]}
        self.assertEqual(rv["total"][-2:], [now["PS-05"], now["PS-06"]])
        for m in by_domain(SAFETY):  # a card always equals its list
            ctx = Ctx(date(self.today.year, 1, 1), date(self.today.year, 12, 31), "", period="year")
            self.assertEqual(m.run(ctx)[0].value, len(m.records(ctx)[1]), m.id)

    def test_not_tracked_is_not_zero(self):
        with override_settings(INCIDENTS_START_DATE=date(2027, 1, 11)):
            run = lambda y, mo: REGISTRY["PS-01"].run(  # noqa: E731
                Ctx(date(y, mo, 1), date(y, mo, 28), "", today=DAY))[0].value
            self.assertIsNone(run(2026, 12))
            self.assertEqual(run(2027, 1), 0)
            self.assertIsNone(run(2027, 8))  # still ahead
            self.make(date(2026, 12, 20))  # an earlier paper report is still shown
            self.assertEqual(run(2026, 12), 1)
        res = self.page()
        self.assertContains(res, "A dash means not tracked, not zero.")

    def test_section_filter(self):
        self.some()
        other = self.c.emp("incother").sections.first()
        from orgstructure.models import Section

        other = other or Section.objects.create(name="Made-up Section", code="MUS")
        res = self.page(period="year", year=self.today.year, section=other.pk)
        self.assertEqual(res.context["now_cards"][0]["res"].value,
                         IR.objects.filter(section=other, status__in=IR.LOG_STATUSES).exclude(status=IR.CLOSED).count())

    def test_repeated_in_the_same_area(self):
        self.some()
        self.make(self.today, "Other", unit=None)
        rows = self.page().context["repeated"]
        self.assertEqual({(r["category"], r["count"]) for r in rows}, {("Patient fall", 2), ("Medication/ IV fluid", 2)})

    def test_trend_and_excel(self):
        self.some()
        res = self.page()
        self.assertContains(res, "Incidents reported, last 12 months")
        book = load_workbook(BytesIO(self.page(period="year", year=self.today.year, format="xlsx").content))
        self.assertEqual(book.sheetnames, ["Figures", "Months", "By category", "By harm level", "By person affected",
                                           "Open reviews now", "Repeated, 12 months"])
        s = rules.summary(self.today.year)
        self.assertEqual(book["By harm level"].cell(book["By harm level"].max_row, 2).value, s["in_year"])
        text = " ".join(str(c) for ws in book for row in ws.values for c in row)
        self.assertNotIn("IR-T", text)
        self.assertNotIn(SECRET, text)

    def test_empty(self):
        res = self.page()
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "No reports does not mean no harm")
