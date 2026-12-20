"""Read-only check after a backup restore (plan section 6; ICTU): every HR Documents revision that has a file
must find it on disk with the same size and fingerprint. Run: python manage.py check_hr_documents
Prints the problems and ends with exit code 1 if there are any. Changes nothing."""

import hashlib
import os

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from hrdocs.models import HRDocumentRevision


class Command(BaseCommand):
    help = "Check that every HR Documents file is present and unchanged (read-only)."

    def handle(self, *args, **options):
        problems, checked = [], 0
        known = set()
        for rev in HRDocumentRevision.objects.exclude(file="").select_related("document"):
            checked += 1
            known.add(os.path.normpath(rev.file.name))
            path = os.path.join(settings.MEDIA_ROOT, rev.file.name)
            label = f"revision id {rev.pk} ({rev.document.code or 'no code'} Rev {rev.revision})"
            if not os.path.exists(path):
                problems.append(f"MISSING  {label}: {rev.file.name}")
                continue
            if os.path.getsize(path) != rev.file_size:
                problems.append(f"SIZE     {label}: expected {rev.file_size}, found {os.path.getsize(path)}")
            h = hashlib.sha256()
            with open(path, "rb") as f:
                for chunk in iter(lambda: f.read(1024 * 1024), b""):
                    h.update(chunk)
            if rev.sha256 and h.hexdigest() != rev.sha256:
                problems.append(f"CHANGED  {label}: the file's fingerprint does not match")
        folder = os.path.join(settings.MEDIA_ROOT, "hr_documents")
        extra = []
        if os.path.isdir(folder):
            extra = [n for n in os.listdir(folder) if os.path.normpath(f"hr_documents/{n}") not in known]
        for line in problems:
            self.stdout.write(line)
        self.stdout.write(f"Checked {checked} file(s); {len(problems)} problem(s); "
                          f"{len(extra)} file(s) in the folder not used by any revision (left as they are).")
        if problems:
            raise CommandError("HR Documents files are missing or changed. Restore the files and the database "
                               "from the same night.")
        self.stdout.write(self.style.SUCCESS("OK"))
