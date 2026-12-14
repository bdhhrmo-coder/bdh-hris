"""Recruitment, Phase 1 (owner decisions D2, D4, D7 of 2026-12-14; CLAUDE.md §29).

Plantilla list: BDH's reference copy of the plantilla the Provincial HRMO keeps (D4). HR loads it from the
copies the Capitol sends (Excel) and keeps it current; every change is logged. Who holds an item is kept as
dated occupancy lines, never overwritten, so the vacancy date and history stay readable.

Recruitment request: BDH's request to fill a vacancy. A plantilla request goes up to the Capitol, where the
Governor is the appointing authority (D2); HR records what the Capitol did. A COSP request is decided inside
BDH. A vacancy on the list never authorizes anything by itself: only an approved request does.
"""

from django.conf import settings
from django.db import models
from django.db.models import Q


class PlantillaItem(models.Model):
    ACTIVE = "ACTIVE"
    ABOLISHED = "ABOLISHED"
    STATUS_CHOICES = [(ACTIVE, "Active"), (ABOLISHED, "Abolished")]

    item_no = models.CharField("Item No.", max_length=50, unique=True)
    position_title = models.CharField("Position title", max_length=150)
    # The shared Position record for the title (employees/positions.py), for later phases (QS per position).
    position_ref = models.ForeignKey("employees.Position", on_delete=models.PROTECT, null=True, blank=True,
                                     related_name="plantilla_items", editable=False)
    salary_grade = models.CharField("Salary grade", max_length=10, blank=True)
    section = models.ForeignKey("orgstructure.Section", on_delete=models.PROTECT, null=True, blank=True,
                                related_name="plantilla_items")
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=ACTIVE)
    remarks = models.CharField(max_length=255, blank=True)
    # First day with no holder; blank while someone holds it. Kept by recruitment/plantilla.py only.
    vacant_since = models.DateField("Vacant since", null=True, blank=True)
    as_of = models.DateField("Copy as of", null=True, blank=True,
                             help_text="Date of the Provincial HRMO copy this item was last loaded from.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["item_no"]

    def __str__(self):
        return f"{self.item_no} - {self.position_title}"

    def save(self, *args, **kwargs):
        from employees.positions import position_for

        self.position_ref = position_for(self.position_title)
        super().save(*args, **kwargs)

    @property
    def current(self):
        """The current occupancy line, or None (vacant)."""
        cached = getattr(self, "_current", "unset")
        if cached == "unset":
            cached = self.occupancies.filter(end_date__isnull=True).select_related("employee").first()
            self._current = cached
        return cached


class PlantillaOccupancy(models.Model):
    """Who held an item, from when to when. Never edited: a change closes the line and opens a new one."""

    item = models.ForeignKey(PlantillaItem, on_delete=models.PROTECT, related_name="occupancies")
    employee = models.ForeignKey("employees.Employee", on_delete=models.PROTECT, related_name="plantilla_lines")
    start_date = models.DateField(null=True, blank=True, help_text="Blank = before the list was loaded.")
    end_date = models.DateField(null=True, blank=True, help_text="Last day held. Blank = holds it now.")

    class Meta:
        ordering = ["item", "-start_date"]
        constraints = [
            models.UniqueConstraint(fields=["item"], condition=Q(end_date__isnull=True),
                                    name="one_current_holder_per_item"),
            models.UniqueConstraint(fields=["employee"], condition=Q(end_date__isnull=True),
                                    name="one_current_item_per_employee"),
        ]


class PlantillaChange(models.Model):
    """Log of every change to the list (Audit Log module "Recruitment")."""

    item = models.ForeignKey(PlantillaItem, on_delete=models.PROTECT, related_name="changes", null=True, blank=True)
    action = models.CharField(max_length=20)
    text = models.CharField(max_length=500)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    changed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-changed_at", "-pk"]

    LABELS = {"import": "Copy loaded", "add": "Item added", "edit": "Item changed", "holder": "Holder changed",
              "abolish": "Item abolished", "restore": "Item restored"}

    @property
    def label(self):
        return self.LABELS.get(self.action, self.action)


class RecruitmentRequest(models.Model):
    PLANTILLA = "PLANTILLA"
    COSP = "COSP"
    TRACK_CHOICES = [(PLANTILLA, "Plantilla item"), (COSP, "COSP")]

    SUBMITTED = "SUBMITTED"
    ENDORSED = "ENDORSED"
    RECOMMENDED = "RECOMMENDED"
    APPROVED = "APPROVED"
    FORWARDED = "FORWARDED"
    CAPITOL_APPROVED = "CAPITOL_APPROVED"
    RETURNED = "RETURNED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"
    STATUS_CHOICES = [
        (SUBMITTED, "Submitted"), (ENDORSED, "Endorsed by HR"), (RECOMMENDED, "Recommended by the AO"),
        (APPROVED, "Approved by the COH"), (FORWARDED, "Forwarded to the Capitol"),
        (CAPITOL_APPROVED, "Approved by the Capitol"), (RETURNED, "Returned"), (REJECTED, "Disapproved"),
        (CANCELLED, "Cancelled"),
    ]

    FUND_PGP = "PGP"
    FUND_LGU = "LGU"
    FUND_OTHER = "OTHER"
    FUNDING_CHOICES = [(FUND_PGP, "PGP (Provincial Government of Palawan)"), (FUND_LGU, "LGU (Local Government Unit)"),
                       (FUND_OTHER, "Other (state it in the justification)")]

    reference = models.CharField(max_length=20, unique=True)
    track = models.CharField(max_length=10, choices=TRACK_CHOICES)
    item = models.ForeignKey(PlantillaItem, on_delete=models.PROTECT, null=True, blank=True, related_name="requests")
    section = models.ForeignKey("orgstructure.Section", on_delete=models.PROTECT, null=True, blank=True,
                                related_name="+")
    position_title = models.CharField("Position", max_length=150)
    workers_needed = models.PositiveSmallIntegerField("Number needed", default=1)
    funding = models.CharField("Funding source", max_length=10, choices=FUNDING_CHOICES, blank=True)
    duration_months = models.PositiveSmallIntegerField("Contract length (months)", null=True, blank=True)
    duties = models.TextField("Main duties", blank=True)
    justification = models.TextField("Why the post must be filled")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=SUBMITTED)
    filed_by = models.ForeignKey("employees.Employee", on_delete=models.PROTECT, related_name="recruitment_requests")
    filed_at = models.DateTimeField(auto_now_add=True)
    # What HR recorded about the Capitol (plantilla only; D2: the Governor appoints).
    forwarded_on = models.DateField("Date forwarded to the Capitol", null=True, blank=True)
    forward_ref = models.CharField("Transmittal reference", max_length=120, blank=True)
    capitol_on = models.DateField("Date of the Capitol's action", null=True, blank=True)
    capitol_ref = models.CharField("Capitol reference", max_length=120, blank=True)

    class Meta:
        ordering = ["-filed_at", "-pk"]

    def __str__(self):
        return self.reference


class RecruitmentRequestAction(models.Model):
    request = models.ForeignKey(RecruitmentRequest, on_delete=models.CASCADE, related_name="actions")
    action = models.CharField(max_length=30)
    resulting_status = models.CharField(max_length=20, choices=RecruitmentRequest.STATUS_CHOICES)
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

    LABELS = {"file": "Filed", "resubmit": "Resubmitted", "endorse": "Endorsed (HR Administrator)",
              "recommend": "Recommended (AO)", "approve": "Approved (COH)", "return": "Returned",
              "reject": "Disapproved", "cancel": "Cancelled", "forward": "Forwarded to the Capitol (recorded by HR)",
              "capitol_approve": "Approved by the Capitol (recorded by HR)",
              "capitol_return": "Returned by the Capitol (recorded by HR)",
              "capitol_reject": "Disapproved by the Capitol (recorded by HR)"}

    @property
    def label(self):
        return self.LABELS.get(self.action, self.action.replace("_", " ").capitalize())
