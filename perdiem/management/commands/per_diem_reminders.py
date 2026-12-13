from django.core.management.base import BaseCommand
from django.utils import timezone

from perdiem.reminders import run


class Command(BaseCommand):
    help = "Per diem liquidation reminders and overdue notices (run daily)."

    def handle(self, *args, **options):
        self.stdout.write(f"Per diem notices sent: {run(timezone.localdate())}")
