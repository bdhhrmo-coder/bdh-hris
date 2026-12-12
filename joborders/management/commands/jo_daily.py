from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = ("Job Orders, daily (DEPLOYMENT.md 8a): create the preventive maintenance job orders that are due, tell "
            "the AO and GSU / ICTU about overdue work, and remind offices to confirm work marked done.")

    def handle(self, *args, **options):
        from joborders.availability import in_use, start_date

        if not in_use():  # before the Job Order start date: nothing is created or sent
            self.stdout.write(f"Job Orders are not yet in use (start {start_date():%b %d, %Y}). Nothing done.")
            return
        from joborders import pm, services

        made = pm.generate_due()
        late = services.escalate_overdue()
        reminded = services.confirmation_reminders()
        self.stdout.write(f"{len(made)} PM job order(s) created, {late} overdue notice(s), "
                          f"{reminded} confirmation reminder(s).")
