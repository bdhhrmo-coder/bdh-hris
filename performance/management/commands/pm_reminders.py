from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Performance Management, daily: rater reminders and development-plan check-in reminders."

    def handle(self, *args, **options):
        from performance.monitoring import send_reminders
        from performance.availability import in_use, start_date

        if not in_use():  # before the Performance start date (owner decision 2026-12-02)
            self.stdout.write(f"Performance is not yet in use (starts {start_date():%b %d, %Y}). Nothing done.")
            return

        forms, checks = send_reminders()
        self.stdout.write(f"{forms} rater reminder(s), {checks} check-in reminder(s).")
