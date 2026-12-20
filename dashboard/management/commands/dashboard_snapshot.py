from datetime import date

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from dashboard import access_log, snapshots
from dashboard.models import AccessLog


class Command(BaseCommand):
    help = "Save the dashboard figures of a finished month (default: the month just ended)."

    def add_arguments(self, parser):
        parser.add_argument("year", nargs="?", type=int)
        parser.add_argument("month", nargs="?", type=int)

    def handle(self, *args, year=None, month=None, **opts):
        if year is None:
            first = timezone.localdate().replace(day=1)
            prev = date.fromordinal(first.toordinal() - 1)
            year, month = prev.year, prev.month
        if not month or not 1 <= month <= 12:
            raise CommandError("Give a year and a month (1-12), or nothing for the month just ended.")
        try:
            sm, n = snapshots.take(year, month)
        except ValueError as e:
            raise CommandError(str(e))
        access_log.write(None, AccessLog.SNAPSHOT, "dashboard_snapshot", f"{year}-{month:02d}: {n} figures saved")
        self.stdout.write(f"Saved {n} figures for {year}-{month:02d}.")
