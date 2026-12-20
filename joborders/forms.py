from django import forms
from django.utils import timezone

from .models import JobOrder, PMScheduleLine, PriorityTarget, ServiceType


def office_choices(employee):
    """The filer's own sections and units ("Your own section or unit")."""
    out = []
    for s in employee.sections.filter(is_active=True).order_by("name"):
        out.append((f"s{s.pk}", s.display_name if hasattr(s, "display_name") else s.name))
        for u in employee.units.filter(section=s).order_by("name"):
            out.append((f"u{u.pk}", f"{u.name} ({s.display_name if hasattr(s, 'display_name') else s.name})"))
    return out


class JobOrderForm(forms.Form):
    office = forms.ChoiceField(label="Office")
    category = forms.ChoiceField(label="Type of Service", choices=ServiceType.CATEGORY_CHOICES,
                                 widget=forms.RadioSelect)
    service_type = forms.ModelChoiceField(label="Service", queryset=ServiceType.objects.none(),
                                          empty_label="Choose a service")
    others_text = forms.CharField(label="Others (specify)", max_length=120, required=False)
    incident_ref = forms.CharField(label="Incident reference", max_length=80, required=False,
                                   help_text="Required for a CCTV review.")
    priority = forms.ChoiceField(label="Priority", choices=PriorityTarget.PRIORITY_CHOICES, widget=forms.RadioSelect)
    call_received_at = forms.DateTimeField(
        label="Time you phoned the technician on duty", required=False,
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}),
        help_text="Emergency only. Leave blank if you are filing right after the call.")
    requested_due_date = forms.DateField(label="Requested due date", required=False,
                                         widget=forms.DateInput(attrs={"type": "date"}))
    location = forms.CharField(max_length=150)
    equipment = forms.CharField(label="Equipment / asset", max_length=150, required=False)
    details = forms.CharField(label="Details of work", widget=forms.Textarea(attrs={"rows": 3}))

    def __init__(self, *args, employee=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.employee = employee
        self.fields["office"].choices = office_choices(employee) if employee else []
        # Preventive maintenance comes from the PM schedule (decision 6 = A), not from this form.
        self.fields["service_type"].queryset = ServiceType.objects.filter(active=True, preventive=False)

    def clean(self):
        data = super().clean()
        st, cat = data.get("service_type"), data.get("category")
        if st and cat and st.category != cat:
            self.add_error("service_type", "Choose a service of the type you picked.")
        if st and st.it_box == "OTHERS" and not (data.get("others_text") or "").strip():
            self.add_error("others_text", "Please say what the IT concern is.")
        if st and st.needs_incident_ref:
            if not (data.get("incident_ref") or "").strip():
                self.add_error("incident_ref", "A CCTV review needs an incident reference.")
            if data.get("priority") == PriorityTarget.EMERGENCY:
                self.add_error("priority", "A CCTV review always goes through AO approval; it cannot be an "
                                           "Emergency.")
        call = data.get("call_received_at")
        if call and call > timezone.now():
            self.add_error("call_received_at", "The call time cannot be in the future.")
        rdd = data.get("requested_due_date")
        if rdd and rdd < timezone.localdate():
            self.add_error("requested_due_date", "The requested due date cannot be in the past.")
        return data

    def job_fields(self):
        from orgstructure.models import Section, Unit

        d = self.cleaned_data
        office = d["office"]
        if office.startswith("u"):
            unit = Unit.objects.get(pk=int(office[1:]))
            section, unit = unit.section, unit
        else:
            section, unit = Section.objects.get(pk=int(office[1:])), None
        out = dict(section=section, unit=unit, service_type=d["service_type"], priority=d["priority"],
                   requested_due_date=d.get("requested_due_date"), location=d["location"].strip(),
                   equipment=(d.get("equipment") or "").strip(), details=d["details"].strip(),
                   others_text=(d.get("others_text") or "").strip() if d["service_type"].it_box == "OTHERS" else "",
                   incident_ref=(d.get("incident_ref") or "").strip() if d["service_type"].needs_incident_ref else "")
        out["call_received_at"] = (d.get("call_received_at") or None) if d["priority"] == PriorityTarget.EMERGENCY \
            else None
        return out

    @classmethod
    def initial_from(cls, job):
        return dict(office=f"u{job.unit_id}" if job.unit_id else f"s{job.section_id}",
                    category=job.service_type.category, service_type=job.service_type_id, priority=job.priority,
                    requested_due_date=job.requested_due_date, location=job.location, equipment=job.equipment,
                    details=job.details, others_text=job.others_text, incident_ref=job.incident_ref)


class PMLineForm(forms.ModelForm):
    office = forms.ChoiceField(label="Office where it is")

    class Meta:
        model = PMScheduleLine
        fields = ["what", "location", "service_type", "frequency", "next_date"]
        widgets = {"next_date": forms.DateInput(attrs={"type": "date"})}
        labels = {"service_type": "Service"}

    def __init__(self, *args, offices=(), **kwargs):
        super().__init__(*args, **kwargs)
        from orgstructure.models import Section

        choices = []
        for s in Section.objects.filter(is_active=True).order_by("name"):
            choices.append((f"s{s.pk}", str(s)))
            for u in s.units.all().order_by("name") if hasattr(s, "units") else []:
                choices.append((f"u{u.pk}", f"{u.name} ({s})"))
        self.fields["office"].choices = choices
        qs = ServiceType.objects.filter(active=True)
        qs = qs.filter(receiving_office__in=offices).filter(category__in=[ServiceType.MAINTENANCE, ServiceType.IT])
        self.fields["service_type"].queryset = qs
        if self.instance.pk:
            self.initial["office"] = f"u{self.instance.unit_id}" if self.instance.unit_id else f"s{self.instance.section_id}"

    def line_data(self):
        from orgstructure.models import Section, Unit

        d = dict(self.cleaned_data)
        office = d.pop("office")
        if office.startswith("u"):
            unit = Unit.objects.get(pk=int(office[1:]))
            d["section"], d["unit"] = unit.section, unit
        else:
            d["section"], d["unit"] = Section.objects.get(pk=int(office[1:])), None
        return d
