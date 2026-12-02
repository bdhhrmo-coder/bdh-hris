"""Round 1 issue 4 (owner Decision 3A, 2026-12-02): Special Privilege Leave = 3 days a calendar year,
not carried over (CSC MC No. 41, s. 1998, Sec. 21), not charged to VL. Was seeded UNTRACKED (leave 0002)."""

from django.db import migrations


def forwards(apps, schema_editor):
    LeaveType = apps.get_model("leave", "LeaveType")
    LeaveType.objects.filter(code="SPL").update(balance_tracking="ANNUAL_CAP", annual_fixed_days="3",
                                                is_cumulative=False)


def backwards(apps, schema_editor):
    LeaveType = apps.get_model("leave", "LeaveType")
    LeaveType.objects.filter(code="SPL").update(balance_tracking="UNTRACKED", annual_fixed_days=None)


class Migration(migrations.Migration):
    dependencies = [("leave", "0008_action_acting_capacity")]
    operations = [migrations.RunPython(forwards, backwards)]
