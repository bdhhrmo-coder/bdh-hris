"""Service list and priority targets from the Admin Tracker (owner, Dec 7, 2026: start from it; IT goes to
ICTU, preventive maintenance follows the AO-approved schedule). HR Administrator may change them later."""

from django.db import migrations

SERVICES = [
    ("INSTALLATION", "General", 3, False, "GSU", "", False, False),
    ("INSTALLATION", "Equipment", 5, False, "GSU", "", False, False),
    ("INSTALLATION", "Furniture and Fixtures", 5, False, "GSU", "", False, False),
    ("REPAIR", "Electrical", 1, False, "GSU", "", False, False),
    ("REPAIR", "Plumbing", 1, False, "GSU", "", False, False),
    ("REPAIR", "Air-Conditioning", 2, False, "GSU", "", False, False),
    ("REPAIR", "Carpentry/Masonry", 3, False, "GSU", "", False, False),
    ("REPAIR", "Medical Equipment", 2, False, "GSU", "", False, False),
    ("REPAIR", "General", 3, False, "GSU", "", False, False),
    ("MAINTENANCE", "Preventive", None, True, "GSU", "", False, False),
    ("MAINTENANCE", "Building and Grounds", 3, False, "GSU", "", False, False),
    ("MAINTENANCE", "General", 3, False, "GSU", "", False, False),
    ("IT", "Hardware Repair/Replacement", 2, False, "ICTU", "HARDWARE", False, False),
    ("IT", "Software Installation/Update", 1, False, "ICTU", "SOFTWARE", False, False),
    ("IT", "Network/Wi-Fi Troubleshooting", None, False, "ICTU", "NETWORK", False, False),
    ("IT", "User Account/Password Reset", None, False, "ICTU", "ACCOUNT", True, False),
    ("IT", "Data Backup/Recovery", 1, False, "ICTU", "BACKUP", False, False),
    ("IT", "Peripherals (Printer, Scanner)", 2, False, "ICTU", "PERIPHERALS", False, False),
    ("IT", "CCTV Review", 3, False, "ICTU", "CCTV", True, True),
    ("IT", "Others", 3, False, "ICTU", "OTHERS", False, False),
]
PRIORITIES = [("LOW", 48, None, 10), ("MEDIUM", 48, None, 5), ("HIGH", 24, 24, None), ("EMERGENCY", 4, 4, None)]


def seed(apps, schema_editor):
    S = apps.get_model("joborders", "ServiceType")
    P = apps.get_model("joborders", "PriorityTarget")
    if not S.objects.exists():
        for i, (cat, name, days, prev, office, box, sens, inc) in enumerate(SERVICES, 1):
            S.objects.create(category=cat, name=name, target_days=days, preventive=prev, receiving_office=office,
                             it_box=box, sensitive=sens, needs_incident_ref=inc, order=i)
    if not P.objects.exists():
        for pr, resp, hours, days in PRIORITIES:
            P.objects.create(priority=pr, response_hours=resp, completion_hours=hours, completion_days=days)


class Migration(migrations.Migration):
    dependencies = [("joborders", "0001_initial")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
