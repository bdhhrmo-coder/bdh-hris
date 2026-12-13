"""Development plan and COSP Performance Form in the three-pane look (Part B, owner decision 2026-12-13
"Change the look only"): the pages post the same inputs and save exactly what the old pages saved.
Made-up data only."""

from datetime import timedelta

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from formkit.testing import same_save

from .models import CospForm, PerfOutput, DevCheckin, DevGoal, DevPlan, EvaluationPeriod as P
from .test_devplans import PlanBase, TODAY
from .test_raters import Base
from .availability import disable_after_tests as tearDownModule, enable_for_tests as setUpModule  # noqa: F401


class PlanFormkitTests(PlanBase):
    def data(self, what):
        d = {"what": what, "strengths": "Calm under pressure", "growth_areas": "Handover"}
        for i in (1, 2):
            d.update({f"commitment_{i}": f"Made-up commitment {i}", f"intervention_type_{i}": "COACHING",
                      f"responsible_{i}": "EMPLOYEE", f"intervention_{i}": "",
                      f"target_date_{i}": (TODAY + timedelta(days=60)).isoformat(), f"training_request_ref_{i}": ""})
        d.update({"checkin_1": self.dates[0], "checkin_2": self.dates[1]})
        return d

    def test_draft_and_send_save_the_same(self):
        self.client.force_login(self.erh.user)
        url = reverse("performance:plan", args=[self.p.pk])
        made = lambda: {"plan": DevPlan.objects.all(), "goals": DevGoal.objects.all(),  # noqa: E731
                        "checkins": DevCheckin.objects.all()}
        skip = ("*_at", "plan", "goal")
        same_save(self, self.client, url, self.data("draft"), made, "pm_plan", skip=skip)
        DevPlan.objects.all().delete()
        same_save(self, self.client, url, self.data("send"), made, "pm_plan", skip=skip)

    @override_settings(FORMKIT_FORMS=("pm_plan",))
    def test_three_panes_only_while_drafting(self):
        self.client.force_login(self.erh.user)
        url = reverse("performance:plan", args=[self.p.pk])
        r = self.client.get(url)
        self.assertTemplateUsed(r, "performance/plan_fk.html")
        self.assertContains(r, 'class="fk-nav"')
        self.assertContains(r, "Save and send to the employee")
        self.client.post(url, self.data("send"))
        self.client.force_login(self.n[0].user)          # the employee answers on the old page
        self.assertTemplateUsed(self.client.get(url), "performance/plan.html")


class CospFormkitTests(Base):
    def data(self, what):
        d = {"what": what, "remark": ""}
        for i in range(1, 6):
            full = i <= 3
            d.update({f"output_{i}": f"Made-up output {i}" if full else "",
                      f"indicator_{i}": "All on time" if full else "", f"q_{i}": "4" if full else "",
                      f"e_{i}": "4" if full else "", f"t_{i}": "" if full else ""})
        return d

    def test_save_and_submit_save_the_same(self):
        p = self.period(self.n[0], window=False, kind=P.QUARTERLY if hasattr(P, "QUARTERLY") else P.SEMESTRAL)
        self.client.force_login(self.erh.user)
        url = reverse("performance:cosp_form", args=[p.pk])
        made = lambda: {"form": CospForm.objects.all(), "outputs": PerfOutput.objects.all()}  # noqa: E731
        same_save(self, self.client, url, self.data("save"), made, "pm_cosp", skip=("*_at", "form"))
        CospForm.objects.all().delete()
        same_save(self, self.client, url, self.data("submit"), made, "pm_cosp", skip=("*_at", "form"))
        with override_settings(FORMKIT_FORMS=("pm_cosp",)):
            self.assertTemplateUsed(self.client.get(url), "performance/cosp_form.html")   # submitted: read-only page
