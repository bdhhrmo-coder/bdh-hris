from datetime import date

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from accounts.page_cache import page_cache
from dashboard import access_log, snapshots
from dashboard.models import AccessLog, SnapshotMonth


class Command(BaseCommand):
    help = "Save the dashboard figures of a finished month (default: the month just ended)."

    def add_arguments(self, parser):
        parser.add_argument("year", nargs="?", type=int)
        parser.add_argument("month", nargs="?", type=int)
        parser.add_argument("--if-missing", action="store_true",
                            help="For the daily job: do nothing if that month is already saved, or the new "
                                 "Dashboard is off. A server that was off on the 1st catches up the next day.")

    def handle(self, *args, year=None, month=None, if_missing=False, **opts):
        if if_missing and not settings.DASHBOARD_V2:
            self.stdout.write("The new Dashboard is off; nothing to save.")
            return
        if year is None:
            first = timezone.localdate().replace(day=1)
            prev = date.fromordinal(first.toordinal() - 1)
            year, month = prev.year, prev.month
        if not month or not 1 <= month <= 12:
            raise CommandError("Give a year and a month (1-12), or nothing for the month just ended.")
        if if_missing and SnapshotMonth.objects.filter(year=year, month=month).exists():
            self.stdout.write(f"{year}-{month:02d} is already saved; nothing to do.")
            return
        try:
            with page_cache():  # it only reads until the figures are saved, so roles are read once
                sm, n = snapshots.take(year, month)
        except ValueError as e:
            raise CommandError(str(e))
        access_log.write(None, AccessLog.SNAPSHOT, "dashboard_snapshot", f"{year}-{month:02d}: {n} figures saved")
        self.stdout.write(f"Saved {n} figures for {year}-{month:02d}.")
