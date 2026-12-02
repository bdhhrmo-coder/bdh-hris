from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Performance Management, daily: rater reminders and development-plan check-in reminders."

    def handle(self, *args, **options):
        from performance.monitoring import send_reminders
        from performance.availability import in_use, start_date

        if not in_use():  # before the Performance start date (owner decision 2026-12-02)
            self.stdout.write(f"Performance is not yet in use (starts {start_date():%b %d, %Y}). Nothing done.")
            return

        from performance.raters import peers_ready_reminders

        forms, checks = send_reminders()
        ready = peers_ready_reminders()  # Round 1 Decision 5A: peers ready to pick
        self.stdout.write(f"{forms} rater reminder(s), {checks} check-in reminder(s), "
                          f"{ready} peers-to-pick notice(s).")
