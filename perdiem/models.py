"""
Per Diem and Liquidation tracker (plan of 2026-11-29, F1-F6; CLAUDE.md §27).

One record per traveller on a Travel Order with Per Diem (an
OfficialRequest line). A plain tracker: HR records the release and the
liquidation with their reference numbers; a refund or an additional release
is a remark with its reference. No running balance, no Accounting access,
no "unliquidated advance" rule. Liquidation is due 5 working days after the trip.
"""

from django.conf import settings
from django.db import models


class PerDiemRecord(models.Model):
    trip = models.OneToOneField("official_requests.OfficialRequest", on_delete=models.PROTECT,
                                related_name="per_diem")
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    released_on = models.DateField()
    release_ref = models.CharField("Release reference no.", max_length=100)
    due_on = models.DateField("Liquidation due")
    description = models.TextField("Description / details", blank=True)
    liquidated_on = models.DateField(null=True, blank=True)
    liquidation_ref = models.CharField("Liquidation reference no.", max_length=100, blank=True)
    entered_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    entered_at = models.DateTimeField(auto_now_add=True)
    reminder_sent_on = models.DateField(null=True, blank=True)
    overdue_notice_on = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["due_on", "id"]

    @property
    def employee(self):
        return self.trip.employee

    def __str__(self):
        return f"Per diem of {self.trip.employee} ({self.release_ref})"


class PerDiemAction(models.Model):
    """Log: release recorded, liquidation recorded, remark (refund / additional release), details edited."""

    record = models.ForeignKey(PerDiemRecord, on_delete=models.CASCADE, related_name="actions")
    action = models.CharField(max_length=20)
    notes = models.TextField(blank=True)
    acted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    acted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["acted_at", "id"]
