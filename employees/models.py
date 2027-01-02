from django.conf import settings
from django.db import models


class Employee(models.Model):
    """
    Employee master record (CLAUDE.md Section 5). Every system login belongs
    to an Employee — including the System Administrator — so there is no
    User-without-Employee case.

    Field-level edit permissions (enforced in employees/forms.py and
    employees/views.py, not here):
      - employee_id and is_active: System Administrator only.
      - separation_date: HR or the System Administrator (owner 2026-12-23, employees/separation.py).
      - Every other field: HR Administrator (or authorized HR Processor),
        EXCEPT an HR Administrator may not edit their own record — it is
        read-only to them, per CLAUDE.md 6.4 (closes the self-approval
        bypass). Another HR Administrator must make the edit.
    """

    SEX_MALE = "M"
    SEX_FEMALE = "F"
    SEX_CHOICES = [(SEX_MALE, "Male"), (SEX_FEMALE, "Female")]

    CIVIL_STATUS_CHOICES = [
        ("SINGLE", "Single"),
        ("MARRIED", "Married"),
        ("WIDOWED", "Widowed"),
        ("SEPARATED", "Separated"),
        ("DIVORCED", "Divorced"),
    ]

    EMPLOYMENT_STATUS_REGULAR = "REGULAR"
    EMPLOYMENT_STATUS_COSP = "COSP"
    EMPLOYMENT_STATUS_CHOICES = [
        (EMPLOYMENT_STATUS_REGULAR, "Regular"),
        (EMPLOYMENT_STATUS_COSP, "COSP"),
    ]

    # --- Login link -----------------------------------------------------
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="employee",
        null=True,
        blank=True,
        help_text="System login account for this employee.",
    )

    # --- 5.1 Personal Information (PDS-aligned, CS Form No. 212) --------
    surname = models.CharField(max_length=100)
    first_name = models.CharField(max_length=100)
    middle_name = models.CharField(max_length=100, blank=True)
    name_extension = models.CharField(max_length=10, blank=True, help_text="Jr., Sr., III, etc.")

    date_of_birth = models.DateField(null=True, blank=True)
    sex_at_birth = models.CharField(max_length=1, choices=SEX_CHOICES, blank=True)
    civil_status = models.CharField(max_length=10, choices=CIVIL_STATUS_CHOICES, blank=True)

    sss_number = models.CharField("SSS Number", max_length=20, blank=True)
    pagibig_number = models.CharField("Pag-IBIG Number", max_length=20, blank=True)
    philhealth_number = models.CharField("PhilHealth Number", max_length=20, blank=True)
    tin_number = models.CharField("TIN", max_length=20, blank=True)
    gsis_number = models.CharField("GSIS Number", max_length=20, blank=True)

    residential_address = models.TextField(blank=True)
    permanent_address = models.TextField(blank=True)

    # Self-service editable (subject to Administrator approval) per 6.4:
    telephone_mobile = models.CharField("Telephone/Mobile", max_length=50, blank=True)
    email = models.EmailField(blank=True)

    # --- 5.3 Government/Employment Information ---------------------------
    employee_id = models.CharField(
        max_length=20, unique=True, help_text="System Administrator only."
    )
    # PALMIRA biometric ID (owner request 2026-11-03). Kept now so the PALMIRA
    # PDF reader built after the pilot can match each printed block to an
    # employee by this ID, never by name (CLAUDE.md §9). Optional; unique when
    # filled; kept as text so leading zeros stay.
    biometric_id = models.CharField(
        "Biometric ID", max_length=30, blank=True,
        help_text="The ID this employee has in PALMIRA (the biometric system), as printed on its report.",
    )
    position = models.CharField(max_length=150, blank=True)
    # The position record for this title (owner decision 2026-11-26): kept in
    # step with `position` on every save (employees/positions.py), so the
    # Exchange of Duty rule compares records, not typed text.
    position_ref = models.ForeignKey("Position", on_delete=models.PROTECT, null=True, blank=True,
                                     related_name="employees", editable=False)
    item_plantilla_no = models.CharField("Item/Plantilla No.", max_length=50, blank=True)
    salary_grade = models.CharField(max_length=10, blank=True)
    # Pilot Item 3 (owner request 2026-11-24): the actual monthly salary printed on CSC Form No. 6.
    # Entered and seen on screen by the HR Administrator only; its edit history never shows the amounts.
    monthly_salary = models.DecimalField("Monthly salary", max_digits=12, decimal_places=2, null=True, blank=True)
    appointment_type = models.CharField(max_length=100, blank=True)
    employment_status = models.CharField(
        max_length=10, choices=EMPLOYMENT_STATUS_CHOICES, default=EMPLOYMENT_STATUS_REGULAR
    )
    # Who funds a COSP contract (dashboard, 2026-10-06). Blank for regular staff.
    COSP_UNDER_PGP = "PGP"
    COSP_UNDER_LGU = "LGU"
    # PGSS security personnel are recorded as COSP (owner decision 2026-11-14,
    # Option A): they follow the COSP Out-on-Pass allowance; this marks them
    # so the slip and the monthly report can show "PGSS (Security)".
    COSP_UNDER_PGSS = "PGSS"
    COSP_UNDER_CHOICES = [
        (COSP_UNDER_PGP, "PGP (Provincial Government of Palawan)"),
        (COSP_UNDER_LGU, "LGU (Local Government Unit)"),
        (COSP_UNDER_PGSS, "PGSS (Security)"),
    ]
    cosp_under = models.CharField(
        "COSP under", max_length=5, choices=COSP_UNDER_CHOICES, blank=True,
        help_text="For COSP employees only: whether the contract is under the PGP or the LGU.",
    )
    date_of_appointment = models.DateField(null=True, blank=True)
    date_hired = models.DateField(null=True, blank=True)
    original_appointment_date = models.DateField(null=True, blank=True)

    SHIFT_8_HOUR = 8
    SHIFT_12_HOUR = 12
    SHIFT_HOURS_CHOICES = [
        (SHIFT_8_HOUR, "8-hour shift"),
        (SHIFT_12_HOUR, "12-hour shift"),
    ]
    shift_hours = models.PositiveSmallIntegerField(
        choices=SHIFT_HOURS_CHOICES,
        default=SHIFT_8_HOUR,
        help_text="Defines this employee's CTO 'day' length (a CTO day = one shift) and "
        "the half-day/full-day blocks their CTO can be used in. Added for the CTO engine "
        "(Phase 5) — confirmed 2026-09-27 that 8-hour and 12-hour shift staff need "
        "separate conversions.",
    )

    sections = models.ManyToManyField(
        "orgstructure.Section",
        blank=True,
        related_name="employees",
        help_text="An employee may be attached to more than one section (e.g. float staff).",
    )
    units = models.ManyToManyField(
        "orgstructure.Unit", blank=True, related_name="employees"
    )

    is_active = models.BooleanField(
        default=True, help_text="System Administrator only. Controls login/account status."
    )
    separation_date = models.DateField(
        null=True,
        blank=True,
        help_text="Date of resignation, retirement, termination, or death. Set by HR or the System "
        "Administrator. Saving it does not close the login or archive the record.",
    )

    # Archive (Batch 3 Item 5, owner decisions 2026-10-07): a SOFT delete by
    # an HR Administrator, with a required reason. The record and all its
    # history stay in the database (retention / audit trail); it is hidden
    # from lists, pickers and dashboard counts and the person can't log in.
    # Undo/Restore puts it back exactly, including the earlier is_active.
    archived_at = models.DateTimeField(null=True, blank=True)
    archived_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+",
    )
    archive_reason = models.CharField(max_length=255, blank=True)
    active_before_archive = models.BooleanField(
        null=True, blank=True, help_text="is_active as it was when archived, so Undo/Restore puts it back exactly.",
    )

    must_change_password = models.BooleanField(
        default=False,
        help_text="Set when the account gets a temporary password (e.g. from the employee import). "
        "The person must choose a new password at their next login before using the system.",
    )

    # CTO separation status (CLAUDE.md §7.1, decided 2026-11-01). Set by HR
    # (Processor or Administrator) and audit-logged in EmployeeEditHistory.
    # Separate from separation_date above, the actual date the person left
    # (record-retention anchor).
    SEPARATION_NOT_RENEWING = "NOT_RENEWING"
    SEPARATION_RESIGNED = "RESIGNED"
    SEPARATION_RETIRED = "RETIRED"
    SEPARATION_STATUS_CHOICES = [
        (SEPARATION_NOT_RENEWING, "Not renewing (COSP)"),
        (SEPARATION_RESIGNED, "Resigned"),
        (SEPARATION_RETIRED, "Retired (Regular)"),
    ]
    separation_status = models.CharField(max_length=15, choices=SEPARATION_STATUS_CHOICES, blank=True)
    last_day_of_service = models.DateField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        # Every employee list, dropdown and report is alphabetical by name:
        # Surname, First Name, then Middle Name; Employee ID breaks exact ties
        # so two people with the same name always appear in the same order.
        # Applied by the database on every query, so new and edited records
        # fall into place automatically (owner request, 2026-10-06).
        ordering = ["surname", "first_name", "middle_name", "employee_id"]
        constraints = [
            models.UniqueConstraint(fields=["biometric_id"], condition=~models.Q(biometric_id=""),
                                    name="unique_biometric_id_when_filled",
                                    violation_error_message="Another employee already has this Biometric ID."),
        ]

    def save(self, *args, **kwargs):
        from .positions import position_for

        self.position_ref = position_for(self.position)
        update_fields = kwargs.get("update_fields")
        if update_fields is not None and "position" in update_fields:
            kwargs["update_fields"] = set(update_fields) | {"position_ref"}
        super().save(*args, **kwargs)

    def __str__(self):
        full = f"{self.surname}, {self.first_name}"
        if self.middle_name:
            full += f" {self.middle_name[0]}."
        return f"{full} ({self.employee_id})"

    @property
    def full_name(self):
        parts = [self.surname + ",", self.first_name, self.middle_name, self.name_extension]
        return " ".join(p for p in parts if p)

    # --- Role helpers -----------------------------------------------------
    def active_role_assignments(self, on_date=None, viewing=False):
        """
        Role assignments in force on `on_date` (default: today).

        Batch 7 (owner, 2026-10-13), OIC rules:
          - an assignment counts only between its start_date and end_date
            (blank = no limit), so an OIC starts and ends on its own dates;
          - while an OIC designation made BY this employee is in force, this
            employee's own assignment for the same role and the same
            section/unit is set aside: the absent approver cannot act in the
            area handed to the OIC (Phase 1 decision).
          - viewing=True keeps that assignment for VIEW-ONLY checks (owner,
            2026-10-13): the absent approver can still open records,
            reports and the dashboard of that area, but cannot act on it.
        """
        from accounts.models import RoleAssignment

        qs = self.role_assignments.filter(RoleAssignment.in_force_q(on_date))
        if viewing:
            return qs
        handed_over = list(
            RoleAssignment.objects.filter(RoleAssignment.in_force_q(on_date), is_oic=True, delegated_by=self)
            .values_list("role", "section_id", "unit_id")
        )
        if handed_over:
            keep_out = [
                ra.pk for ra in qs.filter(is_oic=False)
                if (ra.role, ra.section_id, ra.unit_id) in handed_over
            ]
            qs = qs.exclude(pk__in=keep_out)
        return qs

    def has_role(self, role_code, viewing=False):
        """viewing=True: for view-only checks (see active_role_assignments)."""
        return bool(self.role_lines(role_code, viewing=viewing))

    def role_lines(self, role_code=None, viewing=False):
        """active_role_assignments() for today as a list, optionally of one role. While a page is being shown
        the role table is read once for the whole page (accounts/page_cache.py); same rules either way."""
        from accounts import page_cache

        if not page_cache.is_on():
            qs = self.active_role_assignments(viewing=viewing)
            return list(qs if role_code is None else qs.filter(role=role_code))
        all_lines, handed_over = page_cache.roles_today()
        lines = [ra for ra in all_lines.get(self.pk, []) if role_code is None or ra.role == role_code]
        if not viewing and self.pk in handed_over:
            lines = [ra for ra in lines
                     if ra.is_oic or (ra.role, ra.section_id, ra.unit_id) not in handed_over[self.pk]]
        return lines

    def is_system_administrator(self):
        from accounts.models import RoleAssignment

        return self.has_role(RoleAssignment.SYSTEM_ADMINISTRATOR)

    def is_hr_administrator(self):
        from accounts.models import RoleAssignment

        return self.has_role(RoleAssignment.HR_ADMINISTRATOR)


class ExchangeGroup(models.Model):
    """Positions that may exchange duty with each other (owner decision
    2026-11-26). Kept by the HR Administrator on HR Administration ->
    Positions and Exchange Groups."""

    name = models.CharField(max_length=60, unique=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Position(models.Model):
    """One position title used in the HRIS. Created automatically from the
    titles typed on employee records (employees/positions.py)."""

    title = models.CharField(max_length=150)
    title_key = models.CharField(max_length=150, unique=True, editable=False,
                                 help_text="The title in lower case with single spaces, for matching.")
    exchange_group = models.ForeignKey(ExchangeGroup, on_delete=models.PROTECT, null=True, blank=True,
                                       related_name="positions")

    class Meta:
        ordering = ["title"]

    def __str__(self):
        return self.title


class PositionGroupChange(models.Model):
    """Every change of a position's Exchange group (Audit Log)."""

    position = models.ForeignKey(Position, on_delete=models.CASCADE, related_name="group_changes")
    old_group = models.CharField(max_length=60, blank=True)
    new_group = models.CharField(max_length=60, blank=True)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    changed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["changed_at", "pk"]


class EducationHistory(models.Model):
    """One-to-many education record per employee (CLAUDE.md 5.2)."""

    employee = models.ForeignKey(
        Employee, on_delete=models.CASCADE, related_name="education_history"
    )
    # Fixed levels (CS Form 212 / PDS, with Graduate Studies split into
    # Master's and Doctorate - owner decision 2026-10-06) so "highest
    # educational attainment" can be ranked. Listed lowest to highest.
    ELEMENTARY = "ELEMENTARY"
    SECONDARY = "SECONDARY"
    VOCATIONAL = "VOCATIONAL"
    COLLEGE = "COLLEGE"
    MASTERS = "MASTERS"
    DOCTORATE = "DOCTORATE"
    LEVEL_CHOICES = [
        (ELEMENTARY, "Elementary"),
        (SECONDARY, "Secondary"),
        (VOCATIONAL, "Vocational/Trade Course"),
        (COLLEGE, "College"),
        (MASTERS, "Graduate Studies - Master's"),
        (DOCTORATE, "Graduate Studies - Doctorate"),
    ]
    LEVEL_RANK = {code: rank for rank, (code, _) in enumerate(LEVEL_CHOICES)}

    education_level = models.CharField(max_length=100, choices=LEVEL_CHOICES)
    school = models.CharField(max_length=200)
    degree_course = models.CharField(max_length=200, blank=True)
    units_earned = models.CharField(max_length=100, blank=True)

    class Meta:
        verbose_name_plural = "Education history"
        ordering = ["employee", "id"]

    def __str__(self):
        return f"{self.employee} — {self.education_level} @ {self.school}"


class EmployeeEditHistory(models.Model):
    """
    Audit trail for edits made to an Employee record, scoped to this screen
    only (explicit go-ahead per CLAUDE.md Section 13 — this is NOT the
    hospital-wide RA 10173 audit log, which remains deferred).

    One row per changed field per save, so the before/after values are
    unambiguous even when several fields change in the same edit. All rows
    from the same edit share edited_at (down to the second) and reason.
    """

    employee = models.ForeignKey(
        Employee, on_delete=models.CASCADE, related_name="edit_history"
    )
    field_name = models.CharField(max_length=100)
    field_label = models.CharField(max_length=150, blank=True)
    old_value = models.TextField(blank=True)
    new_value = models.TextField(blank=True)
    reason = models.TextField(help_text="Required. Why this change was made.")
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="employee_edits_made"
    )
    edited_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name_plural = "Employee edit history"
        ordering = ["-edited_at", "field_name"]

    def __str__(self):
        return f"{self.employee} — {self.field_label or self.field_name} @ {self.edited_at:%Y-%m-%d %H:%M}"


class EmployeeProfileEditRequest(models.Model):
    """
    Self-service profile edit request (CLAUDE.md §6.4). An employee may
    request a change to their own contact information, address, or civil
    status, but it does NOT take effect immediately — it sits here as
    PENDING until an HR Administrator approves or rejects it. Approving
    applies the change to the Employee record and logs it to
    EmployeeEditHistory like any other edit.

    Deliberately narrow to the four self-service fields named in §6.4 —
    this is not a general-purpose edit-request system.
    """

    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    STATUS_CHOICES = [(PENDING, "Pending"), (APPROVED, "Approved"), (REJECTED, "Rejected")]

    SELF_SERVICE_FIELDS = [
        ("telephone_mobile", "Telephone/Mobile"),
        ("email", "Email"),
        ("residential_address", "Residential address"),
        ("permanent_address", "Permanent address"),
        ("civil_status", "Civil status"),
    ]
    SELF_SERVICE_FIELD_NAMES = [name for name, _ in SELF_SERVICE_FIELDS]

    employee = models.ForeignKey(
        Employee, on_delete=models.CASCADE, related_name="profile_edit_requests"
    )
    field_name = models.CharField(max_length=50, choices=SELF_SERVICE_FIELDS)
    old_value = models.TextField(blank=True)
    requested_value = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=PENDING)

    requested_at = models.DateTimeField(auto_now_add=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="profile_requests_reviewed",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-requested_at"]

    def __str__(self):
        label = dict(self.SELF_SERVICE_FIELDS).get(self.field_name, self.field_name)
        return f"{self.employee} — {label} ({self.get_status_display()})"


# -- Performance Management prerequisites, HRIS-wide (owner decisions N3, N4,
# 2026-11-22; rebuilt 2026-11-26). See employees/holidays.py and history.py.

class Holiday(models.Model):
    """A non-working day, kept by the HR Administrator. Used for working-day
    counts (Performance Management windows); leave and CTO do not use it."""

    REGULAR = "REGULAR"
    SPECIAL = "SPECIAL"
    LOCAL = "LOCAL"
    KIND_CHOICES = [(REGULAR, "Regular holiday"), (SPECIAL, "Special non-working day"), (LOCAL, "Local holiday")]

    date = models.DateField()
    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default=REGULAR)
    basis_ref = models.CharField("Basis (proclamation or ordinance no.)", max_length=120, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    voided_at = models.DateTimeField(null=True, blank=True)
    voided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                  related_name="+")
    void_reason = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["date"]
        constraints = [models.UniqueConstraint(fields=["date"], condition=models.Q(voided_at__isnull=True),
                                               name="one_active_holiday_per_date")]

    def __str__(self):
        return f"{self.date:%b %d, %Y} {self.name}"


class PersonnelActionType(models.Model):
    """HR-kept list of personnel actions for the assignment history."""

    name = models.CharField(max_length=60, unique=True)
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "name"]

    def __str__(self):
        return self.name


class AssignmentLine(models.Model):
    """One dated line of where an employee works and under what personnel
    action. The verified lines with no end date are the employee's current
    sections and units (employees/history.py sync_membership)."""

    PENDING = "PENDING"
    VERIFIED = "VERIFIED"
    REJECTED = "REJECTED"
    STATUS_CHOICES = [(PENDING, "Waiting for verification"), (VERIFIED, "Verified"), (REJECTED, "Not verified")]

    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name="assignment_lines")
    section = models.ForeignKey("orgstructure.Section", on_delete=models.PROTECT, related_name="+")
    unit = models.ForeignKey("orgstructure.Unit", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    position = models.CharField(max_length=150, blank=True)
    employment_status = models.CharField(max_length=10, blank=True)
    action_type = models.ForeignKey(PersonnelActionType, on_delete=models.PROTECT, related_name="lines")
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True, help_text="Blank = current.")
    reference = models.CharField("Reference (appointment, office order or contract no.)", max_length=120,
                                 blank=True)
    remarks = models.TextField(blank=True)
    is_opening = models.BooleanField(default=False)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=PENDING)
    encoded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    encoded_at = models.DateTimeField(auto_now_add=True)
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                    related_name="+")
    verified_at = models.DateTimeField(null=True, blank=True)
    # A request to close the line (end date), verified like a new line.
    close_on = models.DateField(null=True, blank=True)
    close_reason = models.CharField(max_length=255, blank=True)
    close_requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True,
                                           blank=True, related_name="+")

    class Meta:
        ordering = ["employee", "-effective_from", "pk"]

    def __str__(self):
        return f"{self.employee}: {self.area} from {self.effective_from}"

    @property
    def area(self):
        return str(self.unit) if self.unit_id else self.section.name

    @property
    def is_current(self):
        return self.status == self.VERIFIED and self.effective_to is None


class AssignmentAction(models.Model):
    line = models.ForeignKey(AssignmentLine, on_delete=models.CASCADE, related_name="actions")
    action = models.CharField(max_length=20)
    notes = models.CharField(max_length=255, blank=True)
    acted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    acted_at = models.DateTimeField(auto_now_add=True)

    LABELS = {"encode": "Line encoded", "verify": "Line verified", "reject": "Line not verified",
              "close_request": "Closing requested", "close_verify": "Closing verified",
              "close_reject": "Closing not verified", "opening": "Opening line loaded"}

    class Meta:
        ordering = ["acted_at", "pk"]

    @property
    def label(self):
        return self.LABELS.get(self.action, self.action)


def photo_upload_path(instance, filename):
    """Part 1d: random name in its own folder; the original name is never kept."""
    import uuid

    return f"photos/{uuid.uuid4().hex}.jpg"


class EmployeePhoto(models.Model):
    """Optional profile photo (Part 1d, owner plan 2026-11-29). See employees/photos.py."""

    employee = models.OneToOneField(Employee, on_delete=models.CASCADE, related_name="photo")
    file = models.FileField(upload_to=photo_upload_path, max_length=200)
    uploaded_at = models.DateTimeField(auto_now=True)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")

    def __str__(self):
        return f"Photo of {self.employee}"
