"""Form drafts (Part C, owner decisions 2026-12-13).

A draft is the typed values of a form not yet submitted, kept on the server for its owner only. It lives
in this one table, outside every module: no request record, no reference number, no route, no notice, so
it can never be counted as pending in balances, queues, reports or Home. Submitting runs the module's own
form and checks as before; on success the draft is deleted. Files are never kept in a draft."""

from django.conf import settings
from django.db import models
from django.utils import timezone


class FormDraft(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="form_drafts")
    form_key = models.CharField(max_length=40)
    title = models.CharField(max_length=120)
    url = models.CharField(max_length=255, help_text="Path of the form page (Continue opens it).")
    data = models.JSONField(default=dict)
    version = models.PositiveIntegerField(default=1, help_text="Raised on every save (two-window check).")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-updated_at"]
        indexes = [models.Index(fields=["owner", "-updated_at"])]

    def __str__(self):
        return f"Draft: {self.title}"
