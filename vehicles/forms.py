from datetime import timedelta

from django import forms
from django.utils import timezone

from joborders.forms import office_choices

from . import services
from .models import Driver, Vehicle, VehicleDowntime, VehicleRequest as V

DT = forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M")


class VehicleRequestForm(forms.Form):
    parent = forms.ChoiceField(label="This trip is for", required=False)
    office = forms.ChoiceField(label="Requesting office")
    purpose = forms.CharField(widget=forms.Textarea(attrs={"rows": 2}), required=False,
                              help_text="Blank = the purpose on the errand / Travel Order.")
    pickup = forms.CharField(label="Pick-up point", max_length=150, initial="BDH")
    destination = forms.CharField(max_length=255, required=False,
                                  help_text="Blank = the destination on the errand / Travel Order.")
    depart_at = forms.DateTimeField(label="Leave at", widget=DT, input_formats=["%Y-%m-%dT%H:%M"])
    return_by = forms.DateTimeField(label="Back by (estimate)", widget=DT, input_formats=["%Y-%m-%dT%H:%M"])
    other_passengers = forms.CharField(label="Other passengers or cargo", max_length=200, required=False,
                                       help_text="People not on the errand, or what is carried. No patient names.")

    def __init__(self, *args, employee=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.employee = employee
        self.parents = services.linkable_parents(employee) if employee else []
        self.fields["parent"].choices = [("", "No errand or Travel Order: no traveller (e.g. supplies, documents)")] + \
            [(k, lbl) for k, _, lbl in self.parents]
        self.fields["office"].choices = office_choices(employee) if employee else []

    def clean(self):
        data = super().clean()
        key = data.get("parent")
        parent = None
        if key:
            parent = next((obj for k, obj, _ in self.parents if k == key), None)
            if parent is None:
                self.add_error("parent", "Choose one of your approved errands or Travel Orders.")
        else:
            if not (data.get("purpose") or "").strip():
                self.add_error("purpose", "Say what the vehicle is for.")
            if not (data.get("destination") or "").strip():
                self.add_error("destination", "Where is the vehicle going?")
        data["parent_obj"] = parent
        dep, back = data.get("depart_at"), data.get("return_by")
        if dep and back and back <= dep:
            self.add_error("return_by", "Must be after the time you leave.")
        if dep and dep < timezone.now() - timedelta(hours=1):
            self.add_error("depart_at", "This time has passed.")
        if dep and parent is not None:
            _, first, last = services.parent_people_and_days(parent, timezone.localtime(dep).date())
            day = timezone.localtime(dep).date()
            if first and last and not (first <= day <= last):
                self.add_error("depart_at", f"The errand / Travel Order covers {services._span(first, last)}.")
        return data

    def request_fields(self):
        d = self.cleaned_data
        office = d["office"]
        from orgstructure.models import Section, Unit

        if office.startswith("u"):
            unit = Unit.objects.get(pk=int(office[1:]))
            section = unit.section
        else:
            unit, section = None, Section.objects.get(pk=int(office[1:]))
        return {"parent": d["parent_obj"], "section": section, "unit": unit, "purpose": d.get("purpose", "").strip(),
                "pickup": d["pickup"].strip(), "destination": (d.get("destination") or "").strip(),
                "depart_at": d["depart_at"], "return_by": d["return_by"],
                "other_passengers": d.get("other_passengers", "").strip()}

    @classmethod
    def initial_from(cls, vr):
        office = f"u{vr.unit_id}" if vr.unit_id else f"s{vr.section_id}"
        parent = f"r{vr.official_request_id}" if vr.official_request_id else (
            f"b{vr.official_batch_id}" if vr.official_batch_id else "")
        return {"parent": parent, "office": office, "purpose": vr.purpose, "pickup": vr.pickup,
                "destination": vr.destination, "depart_at": timezone.localtime(vr.depart_at),
                "return_by": timezone.localtime(vr.return_by), "other_passengers": vr.other_passengers}


class VehicleForm(forms.ModelForm):
    class Meta:
        model = Vehicle
        fields = ["name", "plate_no", "kind", "seats", "active"]


class DowntimeForm(forms.ModelForm):
    class Meta:
        model = VehicleDowntime
        fields = ["vehicle", "start_date", "end_date", "reason", "job_order_ref"]
        widgets = {"start_date": forms.DateInput(attrs={"type": "date"}),
                   "end_date": forms.DateInput(attrs={"type": "date"})}

    def clean(self):
        data = super().clean()
        if data.get("start_date") and data.get("end_date") and data["end_date"] < data["start_date"]:
            self.add_error("end_date", "Cannot be before the start.")
        return data


class DriverForm(forms.Form):
    employee = forms.ModelChoiceField(queryset=None, label="Add a driver", empty_label="Choose an employee")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from employees.models import Employee

        taken = Driver.objects.filter(active=True).values_list("employee_id", flat=True)
        self.fields["employee"].queryset = (Employee.objects.filter(is_active=True).exclude(pk__in=taken)
                                            .order_by("surname", "first_name"))


class ReturnForm(forms.Form):
    """The return (D5): time back, odometer, fuel, incident."""
    actual_back = forms.DateTimeField(label="Time back", widget=DT, input_formats=["%Y-%m-%dT%H:%M"])
    odometer_in = forms.IntegerField(label="Odometer in", min_value=0)
    fuel_litres = forms.DecimalField(label="Fuel (litres)", required=False, min_value=0, max_digits=6,
                                     decimal_places=2)
    fuel_ref = forms.CharField(label="Fuel slip no.", max_length=40, required=False)
    incident = forms.ChoiceField(choices=V.INCIDENT_CHOICES, initial=V.NONE, widget=forms.RadioSelect)
    incident_text = forms.CharField(label="What happened", max_length=500, required=False)
    incident_ref = forms.CharField(label="Report reference", max_length=80, required=False)


class AmbulanceForm(forms.Form):
    """Ambulance trip log (step veh-2, Nov 29 D1b-D1d). No patient name or details anywhere."""
    YES_NO = [("yes", "Yes, the ambulance went"), ("no", "No, the ambulance was not available")]

    unit = forms.ModelChoiceField(queryset=None, label="Requesting unit", empty_label="Choose the unit")
    received_at = forms.DateTimeField(label="Time the request was received", widget=DT,
                                      input_formats=["%Y-%m-%dT%H:%M"])
    destination = forms.CharField(label="Destination facility or barangay", max_length=255,
                                  help_text="e.g. ONP Puerto Princesa, or Brgy. Rio Tuba for a trip home. "
                                            "Never the patient's house address.")
    medical_purpose = forms.ChoiceField(label="Purpose", choices=V.MEDICAL_PURPOSE_CHOICES, widget=forms.RadioSelect)
    purpose = forms.CharField(label="Short note", max_length=200, required=False,
                              help_text="Required for \"Other\". Do not write the patient's name or condition.")
    available = forms.ChoiceField(label="Was the ambulance available?", choices=YES_NO, widget=forms.RadioSelect,
                                  initial="yes")
    unavailable_handling = forms.ChoiceField(label="How it was handled", choices=[("", "Choose")] +
                                             V.HANDLING_CHOICES, required=False)
    vehicle = forms.ModelChoiceField(queryset=Vehicle.objects.none(), label="Ambulance", required=False,
                                     empty_label="Choose the ambulance")
    driver = forms.ModelChoiceField(queryset=None, label="Driver", required=False, empty_label="Choose the driver")
    actual_out = forms.DateTimeField(label="Time out", widget=DT, input_formats=["%Y-%m-%dT%H:%M"], required=False)
    odometer_out = forms.IntegerField(label="Odometer out", min_value=0, required=False)
    actual_back = forms.DateTimeField(label="Time back", widget=DT, input_formats=["%Y-%m-%dT%H:%M"], required=False,
                                      help_text="Blank if the ambulance is still out; record the return later.")
    odometer_in = forms.IntegerField(label="Odometer in", min_value=0, required=False)
    fuel_litres = forms.DecimalField(label="Fuel (litres)", required=False, min_value=0, max_digits=6,
                                     decimal_places=2)
    fuel_ref = forms.CharField(label="Fuel slip no.", max_length=40, required=False)
    incident = forms.ChoiceField(choices=V.INCIDENT_CHOICES, initial=V.NONE, widget=forms.RadioSelect, required=False)
    incident_text = forms.CharField(label="What happened", max_length=500, required=False)
    incident_ref = forms.CharField(label="Report reference", max_length=80, required=False)

    def __init__(self, *args, employee=None, **kwargs):
        super().__init__(*args, **kwargs)
        from employees.models import Employee

        from . import access

        self.fields["unit"].queryset = access.ambulance_units(employee)
        self.fields["unit"].label_from_instance = lambda u: f"{u.name} ({u.section.display_name})"
        self.fields["vehicle"].queryset = Vehicle.objects.filter(kind=Vehicle.AMBULANCE, active=True)
        self.fields["driver"].queryset = Employee.objects.filter(
            pk__in=[d.pk for d in access.drivers()]).order_by("surname", "first_name")
        self.fields["driver"].label_from_instance = lambda e: e.full_name
        self.fields["unavailable_handling"].widget.attrs["x-ref"] = "handling"
        units = list(self.fields["unit"].queryset[:2])
        if len(units) == 1:
            self.fields["unit"].initial = units[0].pk
        if employee is not None and "driver" not in self.initial and \
                self.fields["driver"].queryset.filter(pk=employee.pk).exists():
            self.fields["driver"].initial = employee.pk

    def clean(self):
        data = super().clean()
        data["available"] = data.get("available") == "yes"
        if data["available"]:
            for k in ("vehicle", "driver", "actual_out", "odometer_out"):
                if data.get(k) in (None, ""):
                    self.add_error(k, "Required when the ambulance went.")
            back, odo_in = data.get("actual_back"), data.get("odometer_in")
            if (back is None) != (odo_in is None):
                self.add_error("odometer_in" if back else "actual_back",
                               "Enter both the time back and the odometer in, or neither.")
        elif not data.get("unavailable_handling"):
            self.add_error("unavailable_handling", "Say how the request was handled.")
        data["incident"] = data.get("incident") or V.NONE
        return data
