"""Daily: delete form drafts untouched for FORMKIT_DRAFT_DAYS (15) calendar days (Part C, owner 2026-12-13)."""

from django.core.management.base import BaseCommand

from formkit.drafts import keep_days, purge


class Command(BaseCommand):
    help = "Delete form drafts not changed for FORMKIT_DRAFT_DAYS calendar days."

    def handle(self, *args, **options):
        n = purge()
        self.stdout.write(f"{n} draft(s) older than {keep_days()} days deleted.")
