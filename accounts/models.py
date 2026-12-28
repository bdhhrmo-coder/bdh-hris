from django.conf import settings
from django.db import models


def _instruction_path(instance, filename):
    from documents.models import secure_upload_path

    return secure_upload_path(instance, filename).replace("secure_documents/", "oic_instructions/", 1)


class RoleAssignment(models.Model):
    """
    Ties an Employee to a Role. An employee can hold more than one role at
    once (e.g. HR Processor + Supervisor), so this is a separate table
    rather than a single field on Employee (CLAUDE.md Section 3).

    OIC coverage is ad-hoc delegated authority triggered by a Supervisor,
    not a separate role — it is represented here as an assignment of the
    SUPERVISOR/ADMINISTRATIVE_OFFICER/CHIEF_OF_HOSPITAL role with
    is_oic=True and delegated_by set, scoped to a section/unit.
    """

    EMPLOYEE = "EMPLOYEE"
    SUPERVISOR = "SUPERVISOR"
    HR_PROCESSOR = "HR_PROCESSOR"
    HR_ADMINISTRATOR = "HR_ADMINISTRATOR"
    ADMINISTRATIVE_OFFICER = "ADMINISTRATIVE_OFFICER"
    CHIEF_OF_HOSPITAL = "CHIEF_OF_HOSPITAL"
    SYSTEM_ADMINISTRATOR = "SYSTEM_ADMINISTRATOR"
    # ICTU Staff (2026-10-06, project owner): validates attendance
    # corrections whose reason is a biometric/system problem (Offline,
    # Failed Attempt, Wrong Button/Invalid Entry), as on the Missed Log
    # Justification Form, BDH-ADM-AO-01F10. No other approval authority.
    ICTU_STAFF = "ICTU_STAFF"
    # Dispatcher (Vehicles, owner plan 2026-11-29 B2/G1; built 2026-12-12): assigns a vehicle and a driver
    # to approved vehicle requests and records trips. The main dispatcher plus one named backup. No other
    # approval authority; no scope.
    DISPATCHER = "DISPATCHER"
    # HRMPSB secretariat (Recruitment, owner decision D7, 2026-12-14): prepares the board's papers. In Phase 1
    # it only reads the plantilla list and the recruitment requests; board work comes in a later phase. No scope.
    HRMPSB_SECRETARIAT = "HRMPSB_SECRETARIAT"
    # Incident Reports (AO-10; owner decision 2026-12-24): the PSO and one alternate receive, classify and close
    # incident reports; PSC members read them. Neither gives any other access. No scope.
    PATIENT_SAFETY_OFFICER = "PATIENT_SAFETY_OFFICER"
    PATIENT_SAFETY_COMMITTEE = "PATIENT_SAFETY_COMMITTEE"

    ROLE_CHOICES = [
        (EMPLOYEE, "Employee"),
        (SUPERVISOR, "Supervisor"),
        (HR_PROCESSOR, "HR Processor"),
        (HR_ADMINISTRATOR, "HR Administrator"),
        (ADMINISTRATIVE_OFFICER, "Administrative Officer (AO)"),
        (CHIEF_OF_HOSPITAL, "Chief of Hospital (COH)"),
        (SYSTEM_ADMINISTRATOR, "System Administrator"),
        (ICTU_STAFF, "ICTU Staff"),
        (DISPATCHER, "Dispatcher (Vehicles)"),
        (HRMPSB_SECRETARIAT, "HRMPSB Secretariat (Recruitment)"),
        (PATIENT_SAFETY_OFFICER, "Patient Safety Officer (Incident Reports)"),
        (PATIENT_SAFETY_COMMITTEE, "Patient Safety Committee (Incident Reports)"),
    ]

    # Roles that can hold ad-hoc OIC delegation, per CLAUDE.md / confirmed
    # Phase 1 decision: OIC extends to Supervisor, AO, and COH.
    OIC_ELIGIBLE_ROLES = {SUPERVISOR, ADMINISTRATIVE_OFFICER, CHIEF_OF_HOSPITAL}

    employee = models.ForeignKey(
        "employees.Employee", on_delete=models.CASCADE, related_name="role_assignments"
    )
    role = models.CharField(max_length=30, choices=ROLE_CHOICES)

    # Scope for Supervisor-type roles (a Supervisor may oversee a section,
    # or a unit within Nursing Service). Left blank for hospital-wide roles
    # such as HR Administrator, AO, COH, System Administrator.
    section = models.ForeignKey(
        "orgstructure.Section", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    unit = models.ForeignKey(
        "orgstructure.Unit", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    is_oic = models.BooleanField(
        default=False,
        help_text="True if this is ad-hoc OIC (Officer-in-Charge) delegated authority, "
        "not a permanent assignment.",
    )
    delegated_by = models.ForeignKey(
        "employees.Employee",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="delegations_made",
        help_text="Supervisor who triggered this OIC delegation. Required when is_oic is True.",
    )

    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(
        null=True, blank=True, help_text="Leave blank for an ongoing/permanent assignment."
    )
    is_active = models.BooleanField(default=True)

    # Batch 7: who entered an OIC designation, and who ended it early (the
    # OIC screen, accounts/oic.py). Shown in the Audit Log.
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    ended_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    ended_at = models.DateTimeField(null=True, blank=True)

    # Owner decision 2026-11-16 (Option B): the HR Administrator may designate
    # an OIC for an approver who cannot do it themself. A reason and the
    # written instruction (PDF/JPG/PNG) are required; blank on every
    # designation the approver made on their own.
    designated_by_hr = models.ForeignKey(
        "employees.Employee", on_delete=models.PROTECT, null=True, blank=True, related_name="+",
        help_text="HR Administrator who designated this OIC on the approver's behalf.",
    )
    designation_reason = models.TextField(blank=True)
    # Pilot Item 5 (owner decision 2026-11-24): the signed written designation's reference number.
    designation_reference = models.CharField("Reference no. of the signed designation", max_length=100, blank=True)
    instruction = models.FileField(upload_to=_instruction_path, max_length=300, blank=True)
    instruction_name = models.CharField(max_length=255, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["employee", "role"]

    def __str__(self):
        label = dict(self.ROLE_CHOICES).get(self.role, self.role)
        if self.is_oic:
            label = f"{label} (OIC)"
        return f"{self.employee} — {label}"

    @staticmethod
    def in_force_q(on_date=None):
        """Q filter: active, and on_date (default today) within start/end dates."""
        from django.db.models import Q
        from django.utils import timezone

        day = on_date or timezone.localdate()
        return (
            Q(is_active=True)
            & (Q(start_date__isnull=True) | Q(start_date__lte=day))
            & (Q(end_date__isnull=True) | Q(end_date__gte=day))
        )

    @property
    def scope_label(self):
        label = dict(self.ROLE_CHOICES).get(self.role, self.role)
        area = self.unit or self.section
        return f"{label} — {area}" if area else label

    def clean(self):
        from django.core.exceptions import ValidationError

        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValidationError("The end date cannot be before the start date.")

        if self.is_oic and self.role not in self.OIC_ELIGIBLE_ROLES:
            raise ValidationError(
                "OIC delegation is only applicable to Supervisor, Administrative Officer, "
                "or Chief of Hospital roles."
            )
        if self.is_oic and not self.delegated_by_id:
            raise ValidationError("An OIC assignment must record who delegated it.")


class UserPreference(models.Model):
    """Per-user display choices (Part 1c, owner plan 2026-11-29). Display only;
    nothing else reads it."""

    LIGHT, DARK, DEVICE = "light", "dark", "device"
    THEMES = [(LIGHT, "Light"), (DARK, "Dark"), (DEVICE, "Same as my device")]

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="ui_preference")
    theme = models.CharField(max_length=10, choices=THEMES, default=LIGHT)

    def __str__(self):
        return f"{self.user}: {self.get_theme_display()}"
