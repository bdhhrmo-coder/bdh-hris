"""
Job Order module, Phase 1 (owner plan of Dec 7, 2026, decisions 1-8; build go-ahead Dec 8, 2026).
Design: docs/plan-job-order.md. Form: BDH-ADM-AO-01F47 Revision 2 (approved, effective Jan 1, 2027).

Staff file job orders for GSU (installation, repair, maintenance) and ICTU (IT). The office head notes
(endorses) it, the AO approves, the GSU head or ICTU receives it and assigns ONE technician (decision 3 = B),
the technician records the work, and the requester confirms. The HRMS records, times, reminds and prints;
every approval stays a person's. No email (Phase 1 decision A).
"""

from django.conf import settings
from django.db import models


class ServiceType(models.Model):
    """The service list (started from the Admin Tracker's list, Dec 7, 2026). HR Administrator keeps it;
    lines are switched off, never deleted."""

    INSTALLATION = "INSTALLATION"
    REPAIR = "REPAIR"
    MAINTENANCE = "MAINTENANCE"
    IT = "IT"
    CATEGORY_CHOICES = [(INSTALLATION, "Installation"), (REPAIR, "Repair"), (MAINTENANCE, "Maintenance"),
                        (IT, "IT Service")]
    GSU = "GSU"
    ICTU = "ICTU"
    OFFICE_CHOICES = [(GSU, "GSU"), (ICTU, "ICTU")]
    # The IT boxes printed on 01F47 (Rev 2).
    BOX_CHOICES = [("HARDWARE", "Hardware Repair/ Replacement"), ("SOFTWARE", "Software Installation/ Update"),
                   ("NETWORK", "Network/ Wi-fi Troubleshooting"), ("ACCOUNT", "User Account/ Password Reset"),
                   ("BACKUP", "Data Backup/ Recovery"), ("PERIPHERALS", "Peripherals (Printer, Scanner)"),
                   ("CCTV", "CCTV Review"), ("OTHERS", "Others (specify)")]

    category = models.CharField(max_length=12, choices=CATEGORY_CHOICES)
    name = models.CharField(max_length=80)
    target_days = models.PositiveSmallIntegerField(null=True, blank=True,
                                                   help_text="Working days to complete. Blank = same day.")
    preventive = models.BooleanField(default=False, help_text="Preventive maintenance: due on its scheduled date.")
    receiving_office = models.CharField(max_length=4, choices=OFFICE_CHOICES)
    it_box = models.CharField(max_length=12, choices=BOX_CHOICES, blank=True)
    sensitive = models.BooleanField(default=False, help_text="Seen only by the requester, office head, ICTU, AO, COH.")
    needs_incident_ref = models.BooleanField(default=False, help_text="CCTV review: an incident reference is required.")
    active = models.BooleanField(default=True)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "pk"]
        constraints = [models.UniqueConstraint(fields=["category", "name"], name="jo_service_unique")]

    def __str__(self):
        return f"{self.get_category_display()} - {self.name}"

    @property
    def target_label(self):
        if self.preventive:
            return "On the scheduled date"
        if self.target_days is None:
            return "Same day"
        return f"{self.target_days} working day{'s' if self.target_days != 1 else ''}"


class PriorityTarget(models.Model):
    LOW, MEDIUM, HIGH, EMERGENCY = "LOW", "MEDIUM", "HIGH", "EMERGENCY"
    PRIORITY_CHOICES = [(LOW, "Low"), (MEDIUM, "Medium"), (HIGH, "High"), (EMERGENCY, "Emergency")]

    priority = models.CharField(max_length=10, choices=PRIORITY_CHOICES, unique=True)
    response_hours = models.PositiveSmallIntegerField()
    completion_hours = models.PositiveSmallIntegerField(null=True, blank=True)
    completion_days = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Working days.")

    class Meta:
        ordering = ["pk"]

    def __str__(self):
        return self.get_priority_display()

    @property
    def summary(self):
        if self.completion_days:
            return f"Respond {self.response_hours} h · done {self.completion_days} days"
        if self.response_hours == self.completion_hours:
            return f"Done within {self.completion_hours} h"
        return f"Respond {self.response_hours} h · done {self.completion_hours} h"


class SettingChange(models.Model):
    """Every change to the service list or priority targets (Audit Log module "Job Order")."""
    what = models.CharField(max_length=120)
    detail = models.CharField(max_length=255)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    changed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-changed_at"]


class PMScheduleLine(models.Model):
    """Preventive maintenance schedule (decision 6 = A). Kept by the GSU head (GSU lines) or ICTU (IT lines).
    The AO approves each new line and each change to what, where or how often (decision 8 = A); only an
    approved, active line creates job orders, on its date."""

    MONTHLY, QUARTERLY, SEMIANNUAL, YEARLY = "MONTHLY", "QUARTERLY", "SEMIANNUAL", "YEARLY"
    FREQUENCY_CHOICES = [(MONTHLY, "Monthly"), (QUARTERLY, "Quarterly"), (SEMIANNUAL, "Every 6 months"),
                         (YEARLY, "Yearly")]
    MONTHS = {MONTHLY: 1, QUARTERLY: 3, SEMIANNUAL: 6, YEARLY: 12}
    PENDING, APPROVED, RETURNED, OFF = "PENDING", "APPROVED", "RETURNED", "OFF"
    STATUS_CHOICES = [(PENDING, "Waiting for AO approval"), (APPROVED, "Approved"), (RETURNED, "Returned"),
                      (OFF, "Switched off")]

    what = models.CharField("Equipment or area", max_length=150)
    location = models.CharField(max_length=150)
    section = models.ForeignKey("orgstructure.Section", on_delete=models.PROTECT, related_name="+")
    unit = models.ForeignKey("orgstructure.Unit", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    service_type = models.ForeignKey(ServiceType, on_delete=models.PROTECT, related_name="pm_lines")
    frequency = models.CharField(max_length=10, choices=FREQUENCY_CHOICES)
    next_date = models.DateField()
    status = models.CharField(max_length=8, choices=STATUS_CHOICES, default=PENDING)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                    related_name="+")
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["next_date", "pk"]

    def __str__(self):
        return f"PM: {self.what} ({self.location})"

    @property
    def office(self):
        return self.unit or self.section

    @property
    def receiving_office(self):
        return self.service_type.receiving_office


class PMLineAction(models.Model):
    line = models.ForeignKey(PMScheduleLine, on_delete=models.CASCADE, related_name="actions")
    action = models.CharField(max_length=20)
    notes = models.CharField(max_length=255, blank=True)
    acted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    acted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["acted_at", "pk"]


class JobOrder(models.Model):
    FILED = "FILED"
    ENDORSED = "ENDORSED"
    APPROVED = "APPROVED"
    ASSIGNED = "ASSIGNED"
    IN_PROGRESS = "IN_PROGRESS"
    ON_HOLD = "ON_HOLD"
    DONE = "DONE"
    CLOSED = "CLOSED"
    RETURNED = "RETURNED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"
    STATUS_CHOICES = [
        (FILED, "Filed (for the office head)"), (ENDORSED, "Noted by the office head (for the AO)"),
        (APPROVED, "Approved (for GSU / ICTU)"), (ASSIGNED, "Assigned to a technician"),
        (IN_PROGRESS, "In progress"), (ON_HOLD, "On hold"), (DONE, "Done (for confirmation)"),
        (CLOSED, "Closed"), (RETURNED, "Returned"), (REJECTED, "Disapproved"), (CANCELLED, "Cancelled"),
    ]
    APPROVAL_STATUSES = (FILED, ENDORSED)
    WORK_STATUSES = (APPROVED, ASSIGNED, IN_PROGRESS, ON_HOLD)
    OPEN_STATUSES = (FILED, ENDORSED, APPROVED, ASSIGNED, IN_PROGRESS, ON_HOLD, DONE, RETURNED)
    STARTED_STATUSES = (IN_PROGRESS, ON_HOLD, DONE, CLOSED)

    reference = models.CharField(max_length=20, unique=True, editable=False)
    employee = models.ForeignKey("employees.Employee", on_delete=models.PROTECT, null=True, blank=True,
                                 related_name="job_orders", help_text="The requester (blank for a PM job order).")
    section = models.ForeignKey("orgstructure.Section", on_delete=models.PROTECT, related_name="+")
    unit = models.ForeignKey("orgstructure.Unit", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    service_type = models.ForeignKey(ServiceType, on_delete=models.PROTECT, related_name="job_orders")
    others_text = models.CharField("Others (specify)", max_length=120, blank=True)
    priority = models.CharField(max_length=10, choices=PriorityTarget.PRIORITY_CHOICES)
    requested_due_date = models.DateField(null=True, blank=True)
    location = models.CharField(max_length=150)
    equipment = models.CharField("Equipment / asset", max_length=150, blank=True)
    details = models.TextField("Details of work")
    incident_ref = models.CharField("Incident reference", max_length=80, blank=True)
    call_received_at = models.DateTimeField(null=True, blank=True,
                                            help_text="Emergency: when the technician on duty was phoned.")
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=FILED)
    pm_line = models.ForeignKey(PMScheduleLine, on_delete=models.PROTECT, null=True, blank=True,
                                related_name="job_orders")
    pm_scheduled_date = models.DateField(null=True, blank=True)

    technician = models.ForeignKey("employees.Employee", on_delete=models.PROTECT, null=True, blank=True,
                                   related_name="assigned_job_orders")
    work_notes = models.TextField("Technician notes", blank=True)
    materials = models.TextField("Materials used", blank=True)
    requisition_no = models.CharField("Requisition Slip no. (01F32)", max_length=40, blank=True)
    hold_reason = models.CharField(max_length=255, blank=True)

    filed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                 related_name="+")
    filed_at = models.DateTimeField(auto_now_add=True)
    endorsed_at = models.DateTimeField(null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    assigned_at = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    done_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    # Clocks (clocks.py). ARTA: from the office head's endorsement (decision 7 = A) to the AO's decision.
    arta_started_at = models.DateTimeField(null=True, blank=True)
    arta_due = models.DateField(null=True, blank=True)
    arta_extension_reason = models.CharField(max_length=255, blank=True)
    arta_suspension_reason = models.CharField(max_length=255, blank=True)
    work_clock_from = models.DateTimeField(null=True, blank=True)
    response_due_at = models.DateTimeField(null=True, blank=True)
    completion_due_at = models.DateTimeField(null=True, blank=True)
    held_seconds = models.PositiveIntegerField(default=0)
    on_hold_since = models.DateTimeField(null=True, blank=True)
    reclassified = models.BooleanField(default=False, help_text="Emergency, reclassified by the AO.")
    reopen_count = models.PositiveSmallIntegerField(default=0)
    escalated_at = models.DateTimeField(null=True, blank=True)
    reminders_sent = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["-filed_at"]
        indexes = [models.Index(fields=["status"])]

    def __str__(self):
        return f"{self.reference}: {self.service_type.name}"

    @property
    def office(self):
        return self.unit or self.section

    @property
    def is_it(self):
        return self.service_type.receiving_office == ServiceType.ICTU

    @property
    def is_emergency(self):
        return self.priority == PriorityTarget.EMERGENCY

    @property
    def emergency_path(self):
        """Filed as an Emergency (still so after the AO reclassifies it): work may run before approval."""
        return self.is_emergency or self.reclassified

    @property
    def is_pm(self):
        return self.pm_line_id is not None

    @property
    def approval_pending(self):
        """Emergency work runs before the approval steps are done (decision C7)."""
        return self.approved_at is None and self.status not in (self.REJECTED, self.CANCELLED, self.RETURNED)

    def may_view_transaction(self, acting_employee):
        from .access import can_view
        return can_view(acting_employee, self)

    def may_view_document(self, acting_employee):
        from .access import can_view
        return can_view(acting_employee, self)

    def may_upload_document(self, acting_employee):
        from .access import can_upload
        return can_upload(acting_employee, self)


class JobOrderHold(models.Model):
    job = models.ForeignKey(JobOrder, on_delete=models.CASCADE, related_name="holds")
    started_at = models.DateTimeField()
    ended_at = models.DateTimeField(null=True, blank=True)
    reason = models.CharField(max_length=255)

    class Meta:
        ordering = ["started_at"]


class JobOrderAction(models.Model):
    job = models.ForeignKey(JobOrder, on_delete=models.CASCADE, related_name="actions")
    action = models.CharField(max_length=30)
    resulting_status = models.CharField(max_length=12, choices=JobOrder.STATUS_CHOICES)
    notes = models.CharField(max_length=500, blank=True)
    acted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                 related_name="+")
    acted_at = models.DateTimeField(auto_now_add=True)
    # Part A (display only, accounts/processors.py).
    acting_capacity = models.CharField(max_length=10, blank=True, default="")
    acting_for = models.ForeignKey("employees.Employee", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")

    class Meta:
        ordering = ["acted_at", "pk"]

    LABELS = {"file": "Filed", "resubmit": "Resubmitted", "pm_create": "Created from the PM schedule",
              "endorse": "Noted (office head)", "approve": "Approved", "return": "Returned", "reject": "Disapproved",
              "cancel": "Cancelled", "extend": "ARTA time extended", "suspend_arta": "ARTA clock suspended",
              "assign": "Received and assigned", "reassign": "Reassigned", "priority": "Priority changed",
              "start": "Work started", "hold": "Put on hold", "resume": "Resumed", "done": "Done",
              "confirm": "Confirmed and closed", "reopen": "Reopened", "escalate": "Overdue: escalated"}

    @property
    def label(self):
        return self.LABELS.get(self.action, self.action.replace("_", " ").capitalize())
