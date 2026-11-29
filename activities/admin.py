from django.contrib import admin

from .models import Venue


@admin.register(Venue)
class VenueAdmin(admin.ModelAdmin):
    """Venues are kept by HR on the Venues page; listed here read-only for the
    System Administrator."""
    list_display = ("name", "is_active", "sort_order")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
