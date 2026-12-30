"""Prints how many rows every table has (only reads). Used by deploy/windows/server_check.ps1 to see whether running
the daily jobs a second time adds anything."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from bdh_hris.envfile import load_env_file  # noqa: E402

load_env_file(ROOT / ".env")
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "bdh_hris.settings")
import django  # noqa: E402

django.setup()
from django.apps import apps  # noqa: E402

for m in apps.get_models():
    print(m._meta.db_table, m._default_manager.count())
