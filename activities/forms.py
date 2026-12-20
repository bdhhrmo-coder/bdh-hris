from datetime import timedelta

from django import forms

from employees.models import Employee
from orgstructure.models import Section, Unit

from .models import Activity, Venue

MAX_REPEAT_DAYS = 366


class ActivityForm(forms.ModelForm):
    """One form for a new activity and for changing one date of it. The invite
    lines (E2) are six plain lists: required / optional x sections, units and
    people. Someone picked in both is Required."""

    req_sections = forms.ModelMultipleChoiceField(Section.objects.none(), required=False,
                                                  widget=forms.CheckboxSelectMultiple, label="Sections")
    req_units = forms.ModelMultipleChoiceField(Unit.objects.none(), required=False,
                                               widget=forms.CheckboxSelectMultiple, label="Units")
    req_people = forms.ModelMultipleChoiceField(Employee.objects.none(), required=False, label="People",
                                                widget=forms.SelectMultiple(attrs={"size": 8}))
    opt_sections = forms.ModelMultipleChoiceField(Section.objects.none(), required=False,
                                                  widget=forms.CheckboxSelectMultiple, label="Sections")
    opt_units = forms.ModelMultipleChoiceField(Unit.objects.none(), required=False,
                                               widget=forms.CheckboxSelectMultiple, label="Units")
    opt_people = forms.ModelMultipleChoiceField(Employee.objects.none(), required=False, label="People",
                                                widget=forms.SelectMultiple(attrs={"size": 8}))

    class Meta:
        model = Activity
        fields = ["activity_type", "title", "details", "start_date", "start_time", "end_date", "end_time", "venue",
                  "other_venue", "hospital_wide", "repeat_rule", "repeat_until"]
        widgets = {
            "details": forms.Textarea(attrs={"rows": 3}),
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
            "repeat_until": forms.DateInput(attrs={"type": "date"}),
            "start_time": forms.TimeInput(attrs={"type": "time"}),
            "end_time": forms.TimeInput(attrs={"type": "time"}),
        }
        labels = {"repeat_rule": "Repeat", "repeat_until": "Repeat until"}

    def __init__(self, *args, editing=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.editing = editing
        sections = Section.objects.filter(is_active=True).order_by("name")
        units = Unit.objects.filter(is_active=True).select_related("section").order_by("section__name", "name")
        people = Employee.objects.filter(is_active=True, archived_at__isnull=True).order_by("surname", "first_name")
        for prefix in ("req", "opt"):
            self.fields[f"{prefix}_sections"].queryset = sections
            self.fields[f"{prefix}_units"].queryset = units
            self.fields[f"{prefix}_people"].queryset = people
        for f in ("req_sections", "opt_sections"):
            self.fields[f].label_from_instance = lambda s: s.display_name
        for f in ("req_units", "opt_units"):
            self.fields[f].label_from_instance = lambda u: u.name
        for f in ("req_people", "opt_people"):
            self.fields[f].label_from_instance = lambda e: e.full_name
        venue_qs = Venue.objects.filter(is_active=True)
        if self.instance.pk and self.instance.venue_id:
            venue_qs = Venue.objects.filter(pk=self.instance.venue_id) | venue_qs
        self.fields["venue"].queryset = venue_qs.distinct()
        self.fields["venue"].empty_label = "Other (type it below)"
        self.fields["end_date"].required = False
        self.fields["end_date"].help_text = "Blank = same day."
        if editing:
            # Repeats are set when the activity is created; a change touches one date only.
            del self.fields["repeat_rule"]
            del self.fields["repeat_until"]
            lines = list(self.instance.invites.all())
            for prefix, required in (("req", True), ("opt", False)):
                mine = [ln for ln in lines if ln.required == required]
                self.initial[f"{prefix}_sections"] = [ln.section_id for ln in mine if ln.section_id]
                self.initial[f"{prefix}_units"] = [ln.unit_id for ln in mine if ln.unit_id]
                self.initial[f"{prefix}_people"] = [ln.employee_id for ln in mine if ln.employee_id]

    @property
    def has_optional(self):
        """Open the Optional block when it holds something (or has an error)."""
        if self.is_bound:
            return any(self.data.getlist(f) for f in ("opt_sections", "opt_units", "opt_people"))
        return any(self.initial.get(f) for f in ("opt_sections", "opt_units", "opt_people"))

    def clean(self):
        c = super().clean()
        start, end = c.get("start_date"), c.get("end_date")
        if start and not end:
            c["end_date"] = end = start
        if start and end and end < start:
            self.add_error("end_date", "The end date can't be before the start date.")
        st, et = c.get("start_time"), c.get("end_time")
        if et and not st:
            self.add_error("start_time", "Give a start time, or leave both times blank for a whole-day activity.")
        if st and et and start and end and start == end and et <= st:
            self.add_error("end_time", "The end time must be after the start time.")
        if c.get("venue") and c.get("other_venue"):
            self.add_error("other_venue", "Pick a venue from the list or type one here, not both.")
        rule, until = c.get("repeat_rule"), c.get("repeat_until")
        if rule and not until:
            self.add_error("repeat_until", "Give the last date of the repeat.")
        if until and not rule:
            self.add_error("repeat_rule", "Choose how often it repeats, or clear the end date.")
        if rule and until and start:
            if until <= start:
                self.add_error("repeat_until", "The repeat must end after the first date.")
            elif until > start + timedelta(days=MAX_REPEAT_DAYS):
                self.add_error("repeat_until", "A repeat can run for up to one year. Encode a new one after that.")
            elif end and end != start and rule == Activity.REPEAT_WEEKLY and (end - start).days >= 7:
                self.add_error("repeat_rule", "An activity of a week or longer can't repeat every week.")
        has_invite = any(c.get(f) for f in ("req_sections", "req_units", "req_people",
                                            "opt_sections", "opt_units", "opt_people"))
        if not has_invite and not c.get("hospital_wide"):
            self.add_error(None, "Invite at least one section, unit or person, or tick Hospital-wide.")
        return c

    def invite_lines(self):
        """[{section, unit, employee, required}] with Required winning over
        Optional for the same target."""
        c = self.cleaned_data
        lines, seen = [], set()
        for prefix, required in (("req", True), ("opt", False)):
            for kind in ("sections", "units", "people"):
                for obj in c.get(f"{prefix}_{kind}") or []:
                    key = (kind, obj.pk)
                    if key in seen:
                        continue
                    seen.add(key)
                    lines.append({"section": obj.pk if kind == "sections" else None,
                                  "unit": obj.pk if kind == "units" else None,
                                  "employee": obj.pk if kind == "people" else None, "required": required})
        return lines


class CancelForm(forms.Form):
    reason = forms.CharField(max_length=255, widget=forms.TextInput(attrs={"placeholder": "Why it is cancelled"}))
    rest_of_series = forms.BooleanField(required=False, label="Also cancel the later dates of this series")


class VenueForm(forms.ModelForm):
    class Meta:
        model = Venue
        fields = ["name", "sort_order", "is_active"]
