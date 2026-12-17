# Demo data (made-up only)

For trying a test branch on a personal computer. Every name is invented; no real BDH data.

    python3 -m venv venv && source venv/bin/activate
    pip install -r requirements.txt
    export BDH_HRIS_DEBUG=1 BDH_HRIS_TEST_SYSTEM=1 BDH_HRIS_DASHBOARD_V2=1 BDH_HRIS_JOB_ORDER_START= BDH_HRIS_VEHICLES_START=
    python manage.py migrate
    python manage.py shell < demo/seed.py
    python manage.py shell < demo/pdseed.py
    python manage.py runserver

Open http://127.0.0.1:8000 and sign in as demo.hradmin (or demo.ao, demo.coh, demo.labstaff ...), password Demo-pass-2026.
Uses a local db.sqlite3 (no BDH_HRIS_DB_NAME set). Delete db.sqlite3 to start over.
