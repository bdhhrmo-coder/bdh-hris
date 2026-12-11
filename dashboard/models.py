"""
Executive Dashboard v2 storage (owner decision 2026-12-11: the full brief).

The figures themselves are still computed from the module records when a page
loads (dashboard/measures/). These tables only hold what people set or decide,
and what must be kept:

  DashboardSetting   targets, SLA days and thresholds, one row per change
  SectionGroup       Clinical / Non-clinical tag per section (WF-03)
  MinimumStaffing    minimum staff per unit/section and shift (WF-08)
  SnapshotMonth      a month whose figures were saved, and whether it is locked
  Snapshot           one saved figure per measure, month and section
  ActionItem         a Management Action Center item, opened by a rule
  ActionNote         every change to an item (owner, due date, status, note)
  AccessLog          append-only, hash-chained log of dashboard use

Nothing here changes an existing table.
"""

import hashlib
import json

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import models

USER = settings.AUTH_USER_MODEL


class DashboardSetting(models.Model):
    """A target, SLA or threshold. A change adds a row; the row with the latest
    effective_from on or before a day is the one in force (same pattern as
    performance.PMSetting)."""

    key = models.CharField(max_length=60)
    value = models.CharField(max_length=40)
    effective_from = models.DateField()
    approval_ref = models.CharField("Approval reference", max_length=120, blank=True)
    entered_by = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    entered_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["key", "-effective_from", "-pk"]
        indexes = [models.Index(fields=["key", "effective_from"])]

    def __str__(self):
        return f"{self.key} = {self.value} from {self.effective_from}"


class SectionGroup(models.Model):
    CLINICAL, NON_CLINICAL = "CLINICAL", "NON_CLINICAL"
    GROUPS = [(CLINICAL, "Clinical"), (NON_CLINICAL, "Non-clinical")]

    section = models.OneToOneField("orgstructure.Section", on_delete=models.CASCADE, related_name="+")
    group = models.CharField(max_length=12, choices=GROUPS)
    set_by = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    set_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.section} - {self.get_group_display()}"


class MinimumStaffing(models.Model):
    section = models.ForeignKey("orgstructure.Section", on_delete=models.CASCADE, related_name="+")
    unit = models.ForeignKey("orgstructure.Unit", on_delete=models.CASCADE, null=True, blank=True, related_name="+")
    shift = models.ForeignKey("schedules.ShiftCode", on_delete=models.CASCADE, related_name="+")
    minimum = models.PositiveSmallIntegerField()
    effective_from = models.DateField()
    approval_ref = models.CharField("Approval reference", max_length=120, blank=True)
    set_by = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    set_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["section__name", "unit__name", "shift__sort_order", "-effective_from", "-pk"]

    def __str__(self):
        where = self.unit or self.section
        return f"{where} {self.shift.code}: {self.minimum}"


class SnapshotMonth(models.Model):
    year = models.PositiveSmallIntegerField()
    month = models.PositiveSmallIntegerField()
    computed_at = models.DateTimeField()
    locked_at = models.DateTimeField(null=True, blank=True)
    locked_by = models.ForeignKey(USER, on_delete=models.PROTECT, null=True, blank=True, related_name="+")

    class Meta:
        unique_together = [("year", "month")]
        ordering = ["-year", "-month"]

    @property
    def is_locked(self):
        return self.locked_at is not None

    def __str__(self):
        return f"{self.year}-{self.month:02d}{' (locked)' if self.is_locked else ''}"


class Snapshot(models.Model):
    snapshot_month = models.ForeignKey(SnapshotMonth, on_delete=models.PROTECT, related_name="figures")
    measure = models.CharField(max_length=10)
    section = models.ForeignKey("orgstructure.Section", on_delete=models.PROTECT, null=True, blank=True,
                                related_name="+")
    value = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    count = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    base = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    status = models.CharField(max_length=10)
    note = models.CharField(max_length=200, blank=True)

    class Meta:
        unique_together = [("snapshot_month", "measure", "section")]

    def save(self, *args, **kwargs):
        if self.snapshot_month.is_locked:
            raise PermissionDenied("This month is locked. Its figures cannot change.")
        super().save(*args, **kwargs)


class ActionItem(models.Model):
    OPEN, ASSIGNED, IN_PROGRESS, RESOLVED, CLOSED = "OPEN", "ASSIGNED", "IN_PROGRESS", "RESOLVED", "CLOSED"
    STATUSES = [(OPEN, "Open"), (ASSIGNED, "Assigned"), (IN_PROGRESS, "In progress"),
                (RESOLVED, "Resolved"), (CLOSED, "Closed")]
    LIVE = {OPEN, ASSIGNED, IN_PROGRESS}

    ACT, WATCH = "ACT", "WATCH"
    SEVERITIES = [(ACT, "Act now"), (WATCH, "Watch")]

    key = models.CharField(max_length=120, unique=True, help_text="Rule + record, so one cause is one item.")
    rule = models.CharField(max_length=40)
    domain = models.CharField(max_length=20)
    severity = models.CharField(max_length=5, choices=SEVERITIES)
    title = models.CharField(max_length=200)
    detail = models.CharField(max_length=255, blank=True)
    link = models.CharField(max_length=255, blank=True)
    section = models.ForeignKey("orgstructure.Section", on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="+")
    status = models.CharField(max_length=12, choices=STATUSES, default=OPEN)
    owner = models.ForeignKey("employees.Employee", on_delete=models.PROTECT, null=True, blank=True,
                              related_name="+")
    due_date = models.DateField(null=True, blank=True)
    age_days = models.IntegerField(null=True, blank=True,
                                   help_text="Working days at the current step (request items), for sorting.")
    over_by = models.IntegerField(null=True, blank=True, help_text="Working days past the step target, if any.")
    first_seen = models.DateTimeField()
    last_seen = models.DateTimeField()
    cause_gone_at = models.DateTimeField(null=True, blank=True,
                                         help_text="When the rule stopped firing (resolved automatically).")
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey(USER, on_delete=models.PROTECT, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["status", "severity", "first_seen"]
        indexes = [models.Index(fields=["status", "domain"])]

    def __str__(self):
        return self.title


class ActionNote(models.Model):
    item = models.ForeignKey(ActionItem, on_delete=models.CASCADE, related_name="notes")
    note = models.CharField(max_length=500)
    change = models.CharField(max_length=200, blank=True, help_text="What changed, e.g. 'Owner: J. Cruz'.")
    by = models.ForeignKey(USER, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["at", "pk"]


class AccessLog(models.Model):
    """Append-only. Each row's hash covers its own fields and the previous
    row's hash, so an edited or deleted row breaks the chain (verify_chain)."""

    VIEW, LIST, EXPORT, SETTING, ACTION, SNAPSHOT = "VIEW", "LIST", "EXPORT", "SETTING", "ACTION", "SNAPSHOT"
    KINDS = [(VIEW, "Page viewed"), (LIST, "Record list opened"), (EXPORT, "Export"),
             (SETTING, "Setting changed"), (ACTION, "Action Center change"), (SNAPSHOT, "Snapshot")]

    user = models.ForeignKey(USER, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    kind = models.CharField(max_length=8, choices=KINDS)
    page = models.CharField(max_length=120)
    detail = models.CharField(max_length=500, blank=True)
    at = models.DateTimeField()
    prev_hash = models.CharField(max_length=64)
    row_hash = models.CharField(max_length=64)

    class Meta:
        ordering = ["pk"]

    def payload(self):
        return json.dumps([self.user_id, self.kind, self.page, self.detail, self.at.isoformat(), self.prev_hash],
                          separators=(",", ":"))

    def compute_hash(self):
        return hashlib.sha256(self.payload().encode("utf-8")).hexdigest()

    def save(self, *args, **kwargs):
        if self.pk:
            raise PermissionDenied("Access log rows cannot be changed.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionDenied("Access log rows cannot be deleted.")
