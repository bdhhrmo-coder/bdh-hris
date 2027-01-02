"""Kaagapay form framework, Phase 2 (owner 2026-12-13): the shared three-pane layout and the Leave
application on it. Layout only: the leave tests (leave/) cover every leave rule. Made-up data only."""

from datetime import date

from django.test import TestCase, override_settings
from django.urls import reverse

from leave.models import LeaveApplication, LeaveType
from leave.tests import make_employee

from .spec import FormSpec, Section, certification_error, error_summary


@override_settings(FORMKIT_FORMS=("leave",))
class LeaveOnFormkitTests(TestCase):
    def setUp(self):
        self.reg = make_employee("fkreg", "FK-1", date_hired=date(2018, 1, 1))
        self.cosp = make_employee("fkcosp", "FK-2", date_hired=date(2025, 1, 1), employment_status="COSP")

    def page(self, who, data=None):
        self.client.force_login(who.user)
        url = reverse("leave:leave_apply")
        r = self.client.post(url, data) if data is not None else self.client.get(url)
        return r, r.content.decode()

    def test_three_panes_and_sections(self):
        r, html = self.page(self.reg)
        self.assertTemplateUsed(r, "leave/leave_apply_fk.html")
        for part in ('class="fk-nav"', 'class="fk-main card"', 'class="fk-side"', 'aria-label="Form sections"'):
            self.assertIn(part, html)
        for title in ("Leave type and details", "Dates and days", "Commutation and justification", "Review and submit"):
            self.assertIn(title, html)
        self.assertIn("Given when submitted", html)          # no reference before filing
        self.assertIn("The Capitol approves", html)          # regular route, display only
        self.assertIn("Forced Leave: 0 of 5 days taken this year", html)  # selected type's balance (note + summary)
        self.assertNotIn('class="bal-types"', html)  # Part A: the full balance block no longer pushes the form down
        self.assertIn("My balance", html)
        self.assertNotIn('class="fk-errors"', html)

    def test_cosp_route_and_cto_choice(self):
        _, html = self.page(self.cosp)
        self.assertIn("COH approves", html)
        self.assertNotIn("The Capitol approves", html)
        self.assertIn('name="use_cto"', html)
        self.assertNotIn('name="commutation"', html)

    def test_required_markers_for_completion(self):
        _, html = self.page(self.reg)
        self.assertIn('data-fk-field="leave_type" data-fk-label="6.A Type of leave" data-fk-id="id_leave_type" data-fk-required', html)
        self.assertIn('data-fk-field="number_of_days" data-fk-label="6.C Number of working days applied for" '
                      'data-fk-id="id_number_of_days" data-fk-missing="Enter the number of working days" data-fk-required', html)
        self.assertNotIn('data-fk-label="Justification" data-fk-id="id_justification" data-fk-required', html)

    def test_holidays_sent_for_the_working_days_suggestion(self):
        from employees.models import Holiday
        Holiday.objects.create(date=date(2027, 2, 25), name="Made-up holiday", kind=Holiday._meta.get_field("kind").choices[0][0],
                               created_by=self.reg.user)
        _, html = self.page(self.reg)
        self.assertIn('<script id="fk-holidays" type="application/json">', html)
        self.assertIn('"2027-02-25"', html)
        self.assertIn("leave_formkit.js", html)

    def test_server_errors_listed_with_links_and_nothing_saved(self):
        r, html = self.page(self.reg, {"leave_type": "", "number_of_days": ""})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(LeaveApplication.objects.count(), 0)
        self.assertIn('class="fk-errors"', html)
        self.assertIn("Nothing was submitted.", html)
        self.assertIn('href="#id_leave_type"', html)
        self.assertIn("jump('details', 'id_leave_type')", html)
        self.assertIn("jump('dates', 'id_number_of_days')", html)
        self.assertIn("start: 'details'", html)  # opens at the first section with an error

    def test_valid_post_still_files(self):
        vl = LeaveType.objects.get(code="VL")
        r, _ = self.page(self.reg, {"leave_type": vl.pk, "location": "PH", "start_date": "2027-02-01",
                                     "end_date": "2027-02-01", "number_of_days": "1", "commutation": "NOT_REQUESTED"})
        self.assertRedirects(r, reverse("leave:my_applications"), fetch_redirect_response=False)
        self.assertEqual(LeaveApplication.objects.count(), 1)

    def test_edit_shows_reference_status_and_filed(self):
        vl = LeaveType.objects.get(code="VL")
        a = LeaveApplication.objects.create(employee=self.reg, leave_type=vl, start_date=date(2027, 2, 1),
                                            end_date=date(2027, 2, 1), number_of_days=1, location="PH")
        self.client.force_login(self.reg.user)
        html = self.client.get(reverse("leave:leave_edit", args=[a.pk])).content.decode()
        self.assertIn(f"Leave application no. {a.pk}", html)
        self.assertIn("Edit leave application", html)
        self.assertIn("badge", html)

    @override_settings(FORMKIT_FORMS=())
    def test_switch_off_keeps_the_old_page(self):
        r, html = self.page(self.reg)
        self.assertTemplateUsed(r, "leave/leave_apply.html")
        self.assertNotIn('class="fk-nav"', html)


class SpecTests(TestCase):
    def test_error_summary_groups_by_section(self):
        from django import forms

        class F(forms.Form):
            a = forms.CharField()
            b = forms.CharField()

            def clean(self):
                raise forms.ValidationError("General problem.")

        spec = FormSpec("t", "T", sections=(Section("one", "One", fields=("a",)), Section("two", "Two", fields=("b",))))
        f = F({})
        f.is_valid()
        sections, general = error_summary(spec, f)
        self.assertEqual([len(s.errors) for s in sections], [1, 1])
        self.assertEqual(sections[0].errors[0][0], "id_a")
        self.assertEqual(general, ["General problem."])

    def test_certification_checked_on_the_server(self):
        spec = FormSpec("t", "T", certification="I certify that the information is true.")
        self.assertTrue(certification_error(spec, {}))
        self.assertEqual(certification_error(spec, {"fk_certify": "1"}), "")
        self.assertEqual(certification_error(FormSpec("t", "T"), {}), "")


@override_settings(FORMKIT_FORMS=("leave",))
class CompletionRingTests(TestCase):
    """Part D (owner 2026-12-13): the ring shows only on very long forms (4+ sections to fill in, or 15+
    required items, counted in the browser); it and the right pane read the same figures."""

    def test_long_flag_from_sections(self):
        from .spec import FormSpec, Section, formkit_context
        four = FormSpec(key="x", title="X", sections=tuple(Section(k, k) for k in "abcd") + (Section("r", "Review", review=True),))
        three = FormSpec(key="x", title="X", sections=tuple(Section(k, k) for k in "abc") + (Section("r", "Review", review=True),))
        self.assertTrue(formkit_context(four, None)["fk_long"])
        self.assertFalse(formkit_context(three, None)["fk_long"])    # the review step does not count

    def test_leave_keeps_the_bar_and_both_panes_share_the_figures(self):
        reg = make_employee("ringreg", "RG-1", date_hired=date(2018, 1, 1))
        self.client.force_login(reg.user)
        html = self.client.get(reverse("leave:leave_apply")).content.decode()
        self.assertIn("long: false", html)
        self.assertIn('class="fk-pie" x-show="long"', html)
        self.assertIn("done + ' of ' + total + ' required items'", html)                        # ring text
        self.assertIn("pct + '% (' + done + ' of ' + total + ' required items)'", html)         # right pane
        self.assertIn('aria-live="polite" x-text="announce"', html)                              # section-complete line

    def test_no_chart_library(self):
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        js = (root / "static/js/formkit.js").read_text()
        shell = (root / "formkit/templates/formkit/shell.html").read_text()
        for word in ("chart.js", "Chart(", "d3.", "cdn.", "https://"):
            self.assertNotIn(word, js + shell)
        self.assertIn("if (total >= 15) this.long = true;", js)
        self.assertIn("prefers-reduced-motion", (root / "static/css/formkit.css").read_text())


class ReviewStepAlwaysCurrentTests(TestCase):
    """Fix 2026-12-23: the review step kept the first date picked (Jan 23) after it was changed (Jan 19), because
    it redrew only when the completion % moved, and it dropped rows that share a label. The redraw itself runs in
    the browser; these checks keep the two causes from coming back."""

    def test_review_redraws_on_every_change_not_only_when_the_percent_moves(self):
        from django.contrib.staticfiles import finders
        with open(finders.find("js/formkit.js"), encoding="utf-8") as f:
            js = f.read()
        compute = js.split("    compute() {")[1].split("    clearError(")[0]
        self.assertIn("this.rev += 1;", compute)
        for name in ("missingList() {", "    review() {"):
            body = js.split(name)[1][:200]
            self.assertIn("void this.rev;", body)
        self.assertNotIn("void this.pct", js)

    def test_rows_sharing_a_label_are_all_listed(self):
        from django.template.loader import get_template
        with open(get_template("formkit/_review.html").origin.name, encoding="utf-8") as f:
            html = f.read()
        self.assertNotIn(':key="row.label"', html)
        self.assertNotIn(':key="m.fid"', html)


@override_settings(INCIDENTS_START_DATE=None)
class FormFirstLayoutTests(TestCase):
    """The wide form-first layout (owner 2026-12-24, CLAUDE.md §37): on for every form, look only."""

    def setUp(self):
        self.emp = make_employee("widereg", "WD-1", date_hired=date(2018, 1, 1))
        self.client.force_login(self.emp.user)
        self.incident = reverse("incidents:new")

    def html(self, url, *keys):
        with override_settings(FORMKIT_WIDE_FORMS=keys):
            return self.client.get(url).content.decode()

    def test_every_form_is_on_by_default(self):
        """Owner 2026-12-24: all forms before go-live, not in phases."""
        from django.conf import settings
        self.assertEqual(settings.FORMKIT_WIDE_FORMS, ("all",))
        on = self.client.get(self.incident).content.decode()
        self.assertIn('class="fk fk-formfirst"', on)
        self.assertIn('aria-controls="fk-side-body"', on)
        for url in ("leave:leave_apply", "exchange:exchange_apply", "cto:cto_apply"):
            self.assertIn("fk-formfirst", self.client.get(reverse(url)).content.decode(), url)

    def test_one_form_can_go_back_on_its_own(self):
        leave = reverse("leave:leave_apply")
        self.assertNotIn("fk-formfirst", self.html(leave, "all", "-leave"))
        self.assertIn("fk-formfirst", self.html(self.incident, "all", "-leave"))

    def test_leave_balance_shows_once_and_first_in_the_summary(self):
        leave = reverse("leave:leave_apply")
        for keys in ((), ("all",)):
            self.assertEqual(self.html(leave, *keys).count("<h3>My balance</h3>"), 1, keys)
        wide = self.html(leave, "all")
        self.assertLess(wide.index("<h3>My balance</h3>"), wide.index('<dl class="fk-facts">\n          <div><dt>Reference</dt>'))

    def test_same_fields_labels_and_required_marks_on_or_off(self):
        import re
        from formkit.testing import field_names

        def read(html):
            return (field_names(html), re.findall(r'data-fk-field="([^"]*)" data-fk-label="([^"]*)"', html),
                    html.count("data-fk-required"), re.findall(r'data-fk-section="([^"]*)"', html))
        for url, key in ((self.incident, "incident"), (reverse("leave:leave_apply"), "leave"),
                         (reverse("exchange:exchange_apply"), "exchange")):
            self.assertEqual(read(self.html(url)), read(self.html(url, key)), key)
            self.assertIn("fk-formfirst", self.html(url, key))

    def test_blank_setting_brings_the_earlier_layout_back(self):
        off = self.html(self.incident)
        self.assertNotIn("fk-formfirst", off)
        self.assertNotIn("fk-side-switch", off)
