"""Owner's license list (2026-12-13): the Professional Driver's License for drivers, and the PRC Certificate of
Registration for physicians, dentists, nurses, midwives, radiologic technologists, medical technologists,
pharmacists, social workers, nutritionist-dietitians, CPAs, civil and mechanical engineers.

Positions are linked by matching words in the Position titles that exist when this runs. HR Administrators check
and adjust the list on Licenses and Certificates -> Types and positions (new titles are linked there)."""

from django.db import migrations

DRIVER = ("driver",)
PRC = ("physician", "medical officer", "medical specialist", "chief of hospital", "dentist", "nurse", "midwi",
       "radiologic", "medical technologist", "pharmacist", "social worker", "social welfare officer",
       "nutritionist", "dietitian", "accountant", "civil engineer", "mechanical engineer")
NOT_PRC = ("nursing aide", "nursing attendant", "accounting clerk")


def _match(title, words, exclude=()):
    t = title.lower()
    return any(w in t for w in words) and not any(x in t for x in exclude)


def seed(apps, schema_editor):
    CredentialType = apps.get_model("licenses", "CredentialType")
    Position = apps.get_model("employees", "Position")
    titles = list(Position.objects.all())
    for name, issued_by, words, exclude in (
        ("Professional Driver's License", "Land Transportation Office (LTO)", DRIVER, ()),
        ("PRC Certificate of Registration (Professional ID)", "Professional Regulation Commission (PRC)", PRC,
         NOT_PRC),
    ):
        ctype, _ = CredentialType.objects.get_or_create(name=name, defaults={"kind": "LICENSE",
                                                                             "issued_by": issued_by})
        ctype.positions.add(*[p for p in titles if _match(p.title, words, exclude)])


class Migration(migrations.Migration):
    dependencies = [("licenses", "0001_initial"), ("employees", "0013_seed_positions_exchange_groups")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
