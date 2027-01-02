from django.contrib import admin

from .models import Notification


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ["recipient", "message", "is_read", "created_at"]
    list_filter = ["is_read", "created_at"]
    search_fields = ["recipient__surname", "recipient__first_name", "message"]
    autocomplete_fields = ["recipient"]

    def get_queryset(self, request):
        """Notices about incident reports are left out: they would show who reported (CLAUDE.md §36)."""
        return super().get_queryset(request).exclude(url__startswith="/incidents/")
