"""HR Documents (owner plan and decisions D1-D10, 2026-12-06; docs/plan-2026-12-06-hr-documents.md).

Three tables: the document (stays the same across revisions), its revisions (one file each, never overwritten)
and a log that feeds the Audit Log (module "HR Documents"). The HRMS records and publishes; approval happens
outside it (HR types the approval reference). Nothing here is ever deleted. No employee-specific record is
stored here: only standing documents and blank forms.
"""

import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q


def hrdoc_upload_path(instance, filename):
    """Random name in its own folder (CLAUDE.md §10); the uploaded name is kept only as `original_name`."""
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    return f"hr_documents/{uuid.uuid4().hex}.{ext}" if ext else f"hr_documents/{uuid.uuid4().hex}"


# Forms the HRMS already handles: the library row sends staff to the page instead of offering a file.
ONLINE_PAGES = {
    "LEAVE": ("Leave", "leave:leave_apply"),
    "CTO": ("CTO", "cto:my_cto"),
    "EXCHANGE": ("Exchange of Duty", "exchange:exchange_apply"),
    "ATTENDANCE": ("Attendance correction", "attendance:formal_correction_apply"),
    "OFFICIAL": ("Official Business / Errand / OT", "official_requests:request_apply"),
    "OUT_ON_PASS": ("Out-on-Pass", "outonpass:mine"),
    "SCHEDULE": ("Duty Schedule", "schedules:mine"),
    "PERFORMANCE": ("Performance", "performance:tasks"),
}


class HRDocument(models.Model):
    POLICY, MANUAL, FORM, TEMPLATE = "POLICY", "MANUAL", "FORM", "TEMPLATE"
    KIND_CHOICES = [(POLICY, "Policy"), (MANUAL, "Manual"), (FORM, "Form"), (TEMPLATE, "Template")]
    POLICY_KINDS = (POLICY, MANUAL)          # tab 1, PDF only
    FORM_KINDS = (FORM, TEMPLATE)            # tab 2, PDF / DOCX / XLSX

    ALL, SUPERVISORS, HR_MGMT = "ALL", "SUPERVISORS", "HR_MGMT"
    VISIBILITY_CHOICES = [
        (ALL, "All staff"),
        (SUPERVISORS, "Supervisors and management"),
        (HR_MGMT, "HR and management"),
    ]

    title = models.CharField(max_length=255)
    kind = models.CharField(max_length=10, choices=KIND_CHOICES)
    code = models.CharField("Document code (as printed)", max_length=60, blank=True,
                            help_text="Exactly as printed. Not unique: one base code can cover several documents.")
    category = models.CharField(max_length=60)        # from settings.HR_DOCUMENT_CATEGORIES (D10)
    owner = models.CharField("Kept by", max_length=80)  # from settings.HR_DOCUMENT_OWNERS
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="children",
                               verbose_name="Belongs to (policy or manual)")
    visibility = models.CharField("Visible to", max_length=12, choices=VISIBILITY_CHOICES)
    online_page = models.CharField("Filed in the HRMS", max_length=20, blank=True,
                                   choices=[(k, v[0]) for k, v in ONLINE_PAGES.items()])
    retired_on = models.DateField(null=True, blank=True)
    retired_reason = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["title"]

    def __str__(self):
        return f"{self.code} {self.title}".strip() if self.code else self.title

    @property
    def is_policy_kind(self):
        return self.kind in self.POLICY_KINDS

    @property
    def online_label(self):
        return ONLINE_PAGES.get(self.online_page, ("", ""))[0]

    @property
    def online_url_name(self):
        return ONLINE_PAGES.get(self.online_page, ("", ""))[1]


class HRDocumentRevision(models.Model):
    DRAFT, PUBLISHED, WITHDRAWN = "DRAFT", "PUBLISHED", "WITHDRAWN"
    STATUS_CHOICES = [(DRAFT, "Draft"), (PUBLISHED, "Published"), (WITHDRAWN, "Withdrawn")]
    PDF, DOCX, XLSX = "PDF", "DOCX", "XLSX"
    TYPE_CHOICES = [(PDF, "PDF"), (DOCX, "DOCX"), (XLSX, "XLSX")]

    document = models.ForeignKey(HRDocument, on_delete=models.PROTECT, related_name="revisions")
    revision = models.CharField("Revision (as printed)", max_length=20)
    effective_date = models.DateField(null=True, blank=True)
    approved_by = models.CharField("Approved by (position)", max_length=120, blank=True)
    approval_reference = models.CharField(max_length=200, blank=True)
    change_note = models.CharField("What changed", max_length=300, blank=True)
    file = models.FileField(upload_to=hrdoc_upload_path, max_length=300, blank=True)
    file_type = models.CharField(max_length=5, choices=TYPE_CHOICES, blank=True)
    file_size = models.PositiveBigIntegerField(default=0)
    original_name = models.CharField(max_length=255, blank=True)
    sha256 = models.CharField(max_length=64, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=DRAFT)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    uploaded_at = models.DateTimeField(auto_now_add=True)
    published_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+")
    published_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-uploaded_at"]
        constraints = [
            # A revision label is used once per document; a withdrawn draft frees its label again.
            models.UniqueConstraint(fields=["document", "revision"], condition=~Q(status="WITHDRAWN"),
                                    name="hrdoc_one_live_revision_label"),
        ]

    def __str__(self):
        return f"{self.document} Rev {self.revision}"


class HRDocumentAction(models.Model):
    """Every change, for the Audit Log. Reading and downloading are never logged (owner, 2026-12-06)."""

    ACTIONS = [("add", "Added"), ("edit", "Details edited"), ("upload", "Revision uploaded"),
               ("publish", "Published"), ("withdraw", "Draft withdrawn"), ("retire", "Retired"),
               ("restore", "Restored"), ("visibility", "Visibility changed")]

    document = models.ForeignKey(HRDocument, on_delete=models.PROTECT, related_name="actions")
    revision = models.ForeignKey(HRDocumentRevision, null=True, blank=True, on_delete=models.PROTECT,
                                 related_name="actions")
    action = models.CharField(max_length=12, choices=ACTIONS)
    acted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    acted_at = models.DateTimeField(auto_now_add=True)
    note = models.TextField(blank=True)

    class Meta:
        ordering = ["-acted_at", "-pk"]
