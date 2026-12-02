"""Round 1 issue 4 (owner Decision 4A, 2026-12-02): on Dec 1 each year, tell the HR Administrators how many
Regular staff with 10+ VL days have taken fewer than 5 Forced Leave days. Nothing is deducted: HR decides.
Runs daily (DEPLOYMENT.md §8a); acts only on Dec 1, or any day with --now."""

from django.core.management.base import BaseCommand
from django.utils import timezone

from accounts.models import RoleAssignment
from leave.forced import shortfall_list
from leave.permissions import employees_with_role
from notifications.services import notify


class Command(BaseCommand):
    help = "Dec 1: tell HR Administrators about Forced Leave not yet taken (list only; nothing deducted)."

    def add_arguments(self, parser):
        parser.add_argument("--now", action="store_true", help="Run today even if it is not Dec 1.")

    def handle(self, *args, **opts):
        today = timezone.localdate()
        if not opts["now"] and (today.month, today.day) != (12, 1):
            self.stdout.write("Not Dec 1. Nothing done.")
            return
        short = shortfall_list(today.year, today)
        if short:
            notify(list(employees_with_role(RoleAssignment.HR_ADMINISTRATOR)),
                   f"Forced Leave: {len(short)} Regular employee(s) with 10+ VL days have taken fewer than 5 days "
                   f"this year. Nothing is deducted automatically; see the Leave Balance Report.",
                   "/dashboard/reports/leave-balances/?forced_short=1")
        self.stdout.write(f"{len(short)} employee(s) listed.")
