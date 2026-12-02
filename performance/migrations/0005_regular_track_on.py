"""Owner decision 2026-12-01: include the regular-staff track. BDH manages its
people under its internal performance-management policy, aligned with CSC
rules; no CSC Field Office / PHRMO confirmation is needed. Adds a dated row
(settings are append-only), effective the day this migration runs; HR can set
it back to 0 with an approval reference."""

from django.db import migrations
from django.utils import timezone


def forwards(apps, schema_editor):
    PMSetting = apps.get_model("performance", "PMSetting")
    PMSetting.objects.create(key="regular_track_enabled", value="1", effective_from=timezone.localdate(),
                             approval_ref="Owner decision 2026-12-01 (regular-staff track included)")


def backwards(apps, schema_editor):
    PMSetting = apps.get_model("performance", "PMSetting")
    PMSetting.objects.filter(key="regular_track_enabled",
                             approval_ref="Owner decision 2026-12-01 (regular-staff track included)").delete()


class Migration(migrations.Migration):
    dependencies = [("performance", "0004_final_decision_mr")]
    operations = [migrations.RunPython(forwards, backwards)]
