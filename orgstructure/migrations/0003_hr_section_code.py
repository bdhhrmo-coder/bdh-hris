"""Part 1a (owner decision 2026-11-29): give the HR section the code "HRM" so
it shows as "HR" on screen (settings.SECTION_DISPLAY_LABELS). Only when the
section exists under its seeded name, has no code yet and "HRM" is unused.
Nothing else changes; the stored name stays."""

from django.db import migrations

NAME = "Human Resources Management Section"


def forwards(apps, schema_editor):
    Section = apps.get_model("orgstructure", "Section")
    if Section.objects.filter(code="HRM").exists():
        return
    Section.objects.filter(name=NAME, code__isnull=True).update(code="HRM")
    Section.objects.filter(name=NAME, code="").update(code="HRM")


class Migration(migrations.Migration):
    dependencies = [("orgstructure", "0002_seed_sections")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
