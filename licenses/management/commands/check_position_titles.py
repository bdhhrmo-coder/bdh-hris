"""python manage.py check_position_titles  (fix-r5 item 5)

Read-only. Lists position titles that look duplicated or typed in capitals, with how many staff hold each,
so HR can tidy them on the employee records. Prints titles and counts only; no names. Changes nothing."""
from django.core.management.base import BaseCommand

from licenses.positions_check import suspicious_titles


class Command(BaseCommand):
    help = "List position titles that look duplicated or typed in capitals (read-only)."

    def handle(self, *args, **opts):
        found = suspicious_titles()
        if not found:
            self.stdout.write("No position titles to check.")
            return
        for kind, titles, n in found:
            self.stdout.write(f"{kind}: " + " | ".join(titles) + f"  ({n} staff)")
        self.stdout.write(f"{len(found)} item(s) to check. Nothing was changed.")
