"""Round 1 issue 4 (2026-12-02): READ-ONLY list of Forced Leave whose days were never taken from VL (recorded
before the fix, when Forced Leave had no balance of its own). Employee ID, dates and days only.
Nothing is changed; HR decides whether to adjust VL by hand."""

from django.core.management.base import BaseCommand
from django.db.models import Sum

from leave.models import LeaveApplication, LeaveCreditTransaction


class Command(BaseCommand):
    help = "List counted Forced Leave whose days were not taken from VL (read-only)."

    def handle(self, *args, **opts):
        count = 0
        apps = (LeaveApplication.objects.filter(LeaveApplication.counted_q(), leave_type__code="MANDATORY")
                .select_related("employee").order_by("employee__employee_id", "start_date"))
        for app in apps:
            net = LeaveCreditTransaction.objects.filter(leave_application=app, leave_type__code="VL").aggregate(
                t=Sum("days"))["t"] or 0
            if net < 0:
                continue
            count += 1
            self.stdout.write(f"{app.employee.employee_id}\t{app.start_date} to {app.end_date}\t"
                              f"{app.number_of_days} day(s) not taken from VL")
        self.stdout.write(f"{count} application(s).")
