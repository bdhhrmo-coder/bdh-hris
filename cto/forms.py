from decimal import Decimal

from django import forms

from employees.forms import EmployeePickerField
from employees.models import Employee

from .models import DAY_TYPE_CHOICES, CTOClaim, CTOUsageApplication

DATE = forms.DateInput(attrs={"type": "date"})


class ClaimStartForm(forms.Form):
    duty_type = forms.ChoiceField(choices=CTOClaim.DUTY_TYPE_CHOICES)


class ExceptionClaimForm(forms.Form):
    employee = EmployeePickerField(queryset=Employee.objects.filter(is_active=True).order_by("surname", "first_name"))
    duty_type = forms.ChoiceField(choices=CTOClaim.DUTY_TYPE_CHOICES)
    exception_reason = forms.CharField(widget=forms.Textarea(attrs={"rows": 2}))
    # CTO corrections (2026-12-09): optional, only to correct a documented error
    # behind a rejected carry-over decision.
    corrects_reason = forms.ModelChoiceField(
        queryset=None, required=False, label="Corrects a rejected carry-over decision (optional)",
        help_text="Only to correct a documented error. The rejection itself stays final.",
    )
    error_kind = forms.ChoiceField(choices=[("", "---------")] + CTOClaim.ERROR_KIND_CHOICES, required=False,
                                   label="Documented error")
    error_reference = forms.CharField(max_length=200, required=False, label="Where the error is documented")

    def __init__(self, *args, **kwargs):
        from .models import CTOCarryOverReason

        super().__init__(*args, **kwargs)
        self.fields["corrects_reason"].queryset = (CTOCarryOverReason.objects
                                                   .filter(status=CTOCarryOverReason.REJECTED)
                                                   .select_related("employee").order_by("-year"))
        self.fields["corrects_reason"].label_from_instance = (
            lambda r: f"{r.employee} - carry-over {r.year}, rejected {r.decided_at:%b %d, %Y}" if r.decided_at
            else f"{r.employee} - carry-over {r.year}, rejected")


class OTLineChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        from .claims import ot_day_type
        from .models import DAY_TYPE_CHOICES

        where = f"group request #{obj.batch_id}" if obj.batch_id else f"request #{obj.pk}"
        return f"{obj.start_date:%b %d, %Y} — {obj.hours_requested} h approved — {dict(DAY_TYPE_CHOICES)[ot_day_type(obj)]} ({where})"


class OTClaimLineForm(forms.Form):
    ot_line = OTLineChoiceField(queryset=None, label="Approved OT line")
    hours_worked = forms.DecimalField(max_digits=5, decimal_places=2, label="Actual hours (from DTR)")

    def __init__(self, *args, ot_lines, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["ot_line"].queryset = ot_lines


class ManualClaimLineForm(forms.Form):
    work_date = forms.DateField(widget=DATE)
    hours_worked = forms.DecimalField(max_digits=5, decimal_places=2)
    day_type = forms.ChoiceField(choices=DAY_TYPE_CHOICES)


class OpeningLineForm(forms.Form):
    days = forms.DecimalField(max_digits=6, decimal_places=2)
    date_earned = forms.DateField(widget=DATE)
    reason = forms.CharField(widget=forms.Textarea(attrs={"rows": 2}), help_text="Cite the paper record.")


class SeparationForm(forms.Form):
    employee = EmployeePickerField(queryset=Employee.objects.filter(is_active=True).order_by("surname", "first_name"))
    separation_status = forms.ChoiceField(
        choices=[("", "— none (clear) —")] + Employee.SEPARATION_STATUS_CHOICES, required=False
    )
    last_day_of_service = forms.DateField(widget=DATE, required=False)
    reason = forms.CharField(widget=forms.Textarea(attrs={"rows": 2}))


class SeparationDateForm(forms.Form):
    """Date of resignation, retirement, termination or death (employees/separation.py). Inactive and archived
    records are listed too: the date is often entered after the account is closed."""

    employee = EmployeePickerField(queryset=Employee.objects.order_by("surname", "first_name"))
    separation_date = forms.DateField(widget=DATE, required=False, help_text="Leave blank to clear a wrong date.")
    reason = forms.CharField(widget=forms.Textarea(attrs={"rows": 2}),
                             help_text="Say which it is (resignation, retirement, termination or death) and cite the document.")


class CTOUsageApplicationForm(forms.ModelForm):
    class Meta:
        model = CTOUsageApplication
        fields = ["start_date", "end_date", "number_of_days", "reason"]
        widgets = {"start_date": DATE, "end_date": DATE}

    def __init__(self, *args, employee=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.employee = employee

    def clean(self):
        cleaned = super().clean()
        start = cleaned.get("start_date")
        end = cleaned.get("end_date")
        number_of_days = cleaned.get("number_of_days")

        if start and end and end < start:
            self.add_error("end_date", "End date cannot be before the start date.")

        if number_of_days is not None and (number_of_days <= 0 or number_of_days % Decimal("0.5") != 0):
            self.add_error("number_of_days", "CTO must be used in half-day (0.5) or full-day (1.0+) blocks.")

        return cleaned
