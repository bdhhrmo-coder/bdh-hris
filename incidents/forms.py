"""Incident report forms. Field names, limits and lists follow F01 and F02 (incidents/models.py)."""

from datetime import datetime

from django import forms
from django.utils import timezone

from employees.forms import EmployeePickerField
from employees.headcount import current_staff
from orgstructure.models import Section, Unit

from . import rules
from .models import CATEGORIES, NOTIFIED, PERSONS, REPORTER_HARM, IncidentFocal, IncidentReport as IR

PERSON_LABELS = {"None": "None (near miss/ property/ service)"}
HARM_LABELS = {
    "Near miss": "Near miss: did not reach the person",
    "No harm": "No harm: reached the person without harm",
    "Mild": "Mild: minor harm, minimal or no treatment",
    "Moderate": "Moderate: added treatment or longer stay, recovery expected",
    "Severe": "Severe: life-saving or major intervention, or permanent harm",
    "Death": "Death",
}


def area_choices():
    out = [("", "Choose the unit or area")]
    for s in Section.objects.filter(is_active=True).prefetch_related("units"):
        out.append((f"s{s.pk}", str(s)))
        out += [(f"u{u.pk}", str(u)) for u in s.units.all() if u.is_active]
    return out


def _date():
    return forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


def _time():
    return forms.TimeInput(attrs={"type": "time"}, format="%H:%M")


class PartsForm(forms.ModelForm):
    """Parts A to C, shared by the online report, the paper report and the PSO's correction."""

    area = forms.ChoiceField(label="Unit/ area where it happened")
    types = forms.MultipleChoiceField(label="Type of incident (tick all that apply)",
                                      choices=[(c, c) for c in CATEGORIES], widget=forms.CheckboxSelectMultiple)

    class Meta:
        model = IR
        fields = ["occurred_on", "occurred_time", "place", "person", "patient_case_no", "patient_age", "patient_sex",
                  "person_role", "person_unit", "other_type", "what_happened", "immediate_action", "initial_harm",
                  "item_kept", "item_kept_text"]
        widgets = {"occurred_on": _date(), "occurred_time": _time(),
                   "person": forms.RadioSelect(attrs={"x-model": "person"}),
                   "initial_harm": forms.RadioSelect(attrs={"x-model": "harm"})}

    # What a correction may change, and so what its log line can name.
    SAVED = Meta.fields + ["section", "unit", "types", "notified"]
    time_required = True

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        r = self.instance
        self.fields["area"].choices = area_choices()
        self.fields["person"].choices = [(p, PERSON_LABELS.get(p, p)) for p in PERSONS]
        self.fields["initial_harm"].choices = [(h, HARM_LABELS[h]) for h in REPORTER_HARM]
        self.fields["occurred_time"].required = self.time_required
        self.fields["patient_sex"] = forms.ChoiceField(
            label="Sex", required=False, choices=[("", "Choose"), ("Male", "Male"), ("Female", "Female")])
        self.fields["item_kept"] = forms.ChoiceField(
            label="Equipment/ device/ medication kept?", widget=forms.RadioSelect(attrs={"x-model": "kept"}),
            choices=[(IR.YES, "Yes"), (IR.NO, "No"), (IR.NA, "Not applicable")])
        for name in ("what_happened", "immediate_action"):
            self.fields[name] = forms.CharField(label=self.fields[name].label, max_length=4000,
                                                widget=forms.Textarea(attrs={"rows": 5}))
        for key, label in NOTIFIED:
            told = r.notified if r.pk else {}
            self.fields[f"told_{key}"] = forms.BooleanField(label=label, required=False, initial=key in told)
            self.fields[f"time_{key}"] = forms.TimeField(label=f"Time {label} was told", required=False,
                                                         initial=rules.parse_time(told.get(key)), widget=_time())
        if r.pk:
            self.initial["area"] = f"u{r.unit_id}" if r.unit_id else f"s{r.section_id}"
            self.initial["types"] = r.types_list

    @property
    def told_rows(self):
        return [(self[f"told_{k}"], self[f"time_{k}"]) for k, _ in NOTIFIED]

    def received(self):
        return self.instance.received_on or timezone.localdate()

    def clean(self):
        d = super().clean()
        happened, at = d.get("occurred_on"), d.get("occurred_time")
        if happened:
            now = timezone.localtime()
            if happened > now.date() or (at and datetime.combine(happened, at) > now.replace(tzinfo=None)):
                self.add_error("occurred_on", "The incident cannot be in the future.")
            elif self.received() and happened > self.received():
                self.add_error("occurred_on", "The date of incident cannot be after the date received.")
        if "Other" in d.get("types", []):
            if not d.get("other_type"):
                self.add_error("other_type", "Type what the other incident was.")
        else:
            d["other_type"] = ""
        # Keep only what belongs to the person ticked.
        person = d.get("person")
        if person != "Patient":
            d["patient_case_no"] = d["patient_age"] = d["patient_sex"] = ""
        if person in ("Patient", "None"):
            d["person_role"] = d["person_unit"] = ""
        elif person and not d.get("person_role"):
            self.add_error("person_role", "Type the position or relationship. Do not type the name.")
        if d.get("item_kept") == IR.YES:
            if not d.get("item_kept_text"):
                self.add_error("item_kept_text", "Type what was kept and where.")
        else:
            d["item_kept_text"] = ""
        return d

    def _post_clean(self):
        super()._post_clean()
        d, r = self.cleaned_data, self.instance
        if d.get("area"):
            kind, pk = d["area"][0], int(d["area"][1:])
            r.unit = Unit.objects.get(pk=pk) if kind == "u" else None
            r.section = r.unit.section if r.unit else Section.objects.get(pk=pk)
        r.types = IR.pack_types(d.get("types", []))
        r.notified = {k: d[f"time_{k}"].strftime("%H:%M") if d.get(f"time_{k}") else ""
                      for k, _ in NOTIFIED if d.get(f"told_{k}")}


class ReportForm(PartsForm):
    class Meta(PartsForm.Meta):
        fields = PartsForm.Meta.fields + ["pso_only"]


class PaperForm(PartsForm):
    """A paper F01 typed by the PSO, exactly as written."""

    time_required = False
    reporter = EmployeePickerField(label="Reporter", required=False, queryset=None,
                                   help_text="Leave blank if the report is anonymous.")

    class Meta(PartsForm.Meta):
        fields = ["received_on"] + PartsForm.Meta.fields + ["pso_only", "head_comments"]
        widgets = PartsForm.Meta.widgets | {"received_on": _date(), "head_comments": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["reporter"].queryset = current_staff()

    def received(self):
        return self.cleaned_data.get("received_on")

    def clean_received_on(self):
        value = self.cleaned_data["received_on"]
        if value > timezone.localdate():
            raise forms.ValidationError("The date received cannot be in the future.")
        return value


class CorrectForm(PartsForm):
    time_required = False


class ClassifyForm(forms.ModelForm):
    """Part F and the F02 columns kept by the Patient Safety Officer."""

    class Meta:
        model = IR
        fields = ["status", "category", "description", "harm", "severity", "sentinel", "disclosed", "system_cause",
                  "sir_no", "external", "review_result", "roa_ref", "remarks", "closed_on", "feedback"]
        widgets = {"closed_on": _date(), "status": forms.Select(attrs={"x-model": "status"}),
                   "harm": forms.Select(attrs={"x-model": "harm"}),
                   "review_result": forms.Textarea(attrs={"rows": 3}), "remarks": forms.Textarea(attrs={"rows": 2}),
                   "feedback": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.was_closed = self.instance.status == IR.CLOSED
        labels = dict(IR.STATUS_CHOICES)
        self.fields["status"].choices = [(s, labels[s]) for s in IR.LOG_STATUSES]
        self.fields["severity"] = forms.TypedChoiceField(
            label="A01 Severity (1-5)", required=False, coerce=int, empty_value=None,
            choices=[("", "Not rated yet")] + [(n, str(n)) for n in range(1, 6)])
        self.fields["system_cause"] = forms.ChoiceField(
            label="System cause found?", required=False,
            choices=[("", "Not known yet"), (IR.YES, "Yes"), (IR.NO, "No")])

    def clean(self):
        d = super().clean()
        if d.get("status") != IR.CLOSED:
            d["closed_on"] = None
        elif d.get("closed_on"):
            if d["closed_on"] < self.instance.received_on:
                self.add_error("closed_on", "The date closed cannot be before the date received.")
            elif d["closed_on"] > timezone.localdate():
                self.add_error("closed_on", "The date closed cannot be in the future.")
        return d

    def _post_clean(self):
        super()._post_clean()
        if self.cleaned_data.get("status") == IR.CLOSED and not self.errors:
            missing = rules.missing_to_close(self.instance)
            if missing:
                self.add_error(None, "To close this report, fill in " + ", ".join(missing) + ".")


class FocalForm(forms.Form):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        now = dict(IncidentFocal.objects.values_list("kind", "employee"))
        for kind, label in IncidentFocal.KIND_CHOICES:
            self.fields[kind] = EmployeePickerField(label=label, required=False, queryset=current_staff(),
                                                    initial=now.get(kind))
