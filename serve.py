"""
Production entry point for BDH HRIS (CLAUDE.md §2: Waitress, run as a
Windows Service via NSSM — see deploy/windows/install_service.ps1).

This is a plain script, not a Django management command, on purpose: NSSM
just needs one executable + one argument to supervise, and a script that
only imports Waitress and the WSGI app is the smallest thing that can break.

Usage (from the project's virtualenv):

    python serve.py

Configuration is via the same BDH_HRIS_* environment variables as the rest
of the app (see .env.example). This script loads .env itself (see
bdh_hris/envfile.py) - it does not rely on NSSM's AppEnvironmentExtra or
any other launcher to have already put them in the environment. A real
environment variable set before launch always wins over .env, so an
operator can still override one value for a single run without editing
the file. Beyond the BDH_HRIS_* settings shared with the rest of the app,
this script also reads:

    BDH_HRIS_HOST     interface to bind to (default 0.0.0.0 - all interfaces
                       on the hospital LAN; the server has no public NIC)
    BDH_HRIS_PORT     TCP port to listen on (default 8000)
    BDH_HRIS_THREADS  Waitress worker threads (default 8 - plenty for ~200
                       staff on an internal admin app; raise only if IT
                       observes the app queueing requests under load)

Before running this for the first time, or after a code update, run the
usual Django release steps first (see DEPLOYMENT.md):

    python manage.py migrate
    python manage.py collectstatic --noinput
"""

import logging
import os
from pathlib import Path

from waitress import serve

from bdh_hris.envfile import load_env_file

load_env_file(Path(__file__).resolve().parent / ".env")

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "bdh_hris.settings")

from django.conf import settings  # noqa: E402

from bdh_hris.wsgi import application  # noqa: E402 (must follow the env var above)

if __name__ == "__main__":
    host = os.environ.get("BDH_HRIS_HOST", "0.0.0.0")
    port = int(os.environ.get("BDH_HRIS_PORT", "8000"))
    threads = int(os.environ.get("BDH_HRIS_THREADS", "8"))

    # logs\service-stderr.log: every line gets a date and time, so an error can be matched to what a person reports
    # (address of the page and where it failed; never what was typed). The queue notes are normal at busy moments.
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("waitress.queue").setLevel(logging.ERROR)
    if settings.SECRET_KEY.startswith("django-insecure"):
        logging.warning("BDH_HRIS_SECRET_KEY is not set in .env: set one before real use (DEPLOYMENT.md).")

    print(f"BDH HRMS: serving on http://{host}:{port} ({threads} threads)", flush=True)  # flush: the line shows in service-stdout.log at once
    serve(application, host=host, port=port, threads=threads)
