from django.core.management.base import BaseCommand

from licenses.reminders import run


class Command(BaseCommand):
    help = "License and Certificate Register: reminders before a line lapses (run daily)."

    def handle(self, *args, **options):
        self.stdout.write(f"{run()} reminder(s) sent.")
