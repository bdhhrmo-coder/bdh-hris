"""Proves that a backup can really be restored, without touching the real database.

    .venv\\Scripts\\python scripts\\restore_test.py                        (makes a fresh backup, then tests it)
    .venv\\Scripts\\python scripts\\restore_test.py --file D:\\...\\x.sql    (tests that backup file)
    ... --admin-user postgres    (when the system's own database user may not create databases; asks for the password)

It restores the file into a NEW, empty database named <database>_restoretest, counts the rows of every table there
and in the real database, prints any difference, then removes only the database it made. The real database is only
read. A fresh backup must match exactly when nobody is using the system.
"""
import argparse
import getpass
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from bdh_hris.envfile import load_env_file  # noqa: E402

load_env_file(ROOT / ".env")
E = os.environ


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--file")
    p.add_argument("--admin-user")
    a = p.parse_args()
    db, user = E.get("BDH_HRIS_DB_NAME"), E.get("BDH_HRIS_DB_USER", "bdh_hris")
    if not db:
        sys.exit("BDH_HRIS_DB_NAME is not set in .env.")
    host, port, password = E.get("BDH_HRIS_DB_HOST", "localhost"), E.get("BDH_HRIS_DB_PORT", "5432"), E.get("BDH_HRIS_DB_PASSWORD", "")
    admin = a.admin_user or user
    admin_pw = getpass.getpass(f"Database password of {admin}: ") if a.admin_user else password
    dump = Path(E.get("BDH_HRIS_PG_DUMP_PATH", "pg_dump"))
    psql = str(dump.with_name("psql" + dump.suffix)) if dump.parent != Path(".") else "psql"
    scratch = f"{db}_restoretest"

    def sql(name, text, who=None, pw=None):
        r = subprocess.run([psql, "-X", "-A", "-t", "-v", "ON_ERROR_STOP=1", "-h", host, "-p", port, "-U", who or user, "-d", name,
                            "-c", text], env={**E, "PGPASSWORD": pw if pw is not None else password}, capture_output=True, text=True)
        if r.returncode:
            raise SystemExit(f"FAILED: {r.stderr.strip()}")
        return r.stdout.strip()

    if a.file:
        source = Path(a.file)
    else:
        if subprocess.run([sys.executable, str(ROOT / "scripts" / "backup_db.py")]).returncode:
            sys.exit("FAILED: the backup itself failed.")
        source = max(Path(E.get("BDH_HRIS_BACKUP_DIR", ROOT / "backups")).glob("hris_backup_*.sql"), key=lambda f: f.stat().st_mtime)
    if not source.is_file():
        sys.exit(f"FAILED: {source} was not found.")

    if sql("template1", f"SELECT 1 FROM pg_database WHERE datname = '{scratch}'", admin, admin_pw):
        sys.exit(f"Stopped: a database named {scratch} already exists. Check it and remove it by hand first.")
    sql("template1", f'CREATE DATABASE "{scratch}" OWNER "{user}" TEMPLATE template0 ENCODING \'UTF8\'', admin, admin_pw)
    try:
        start = time.time()
        r = subprocess.run([psql, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-h", host, "-p", port, "-U", user, "-d", scratch, "-f", str(source)],
                           env={**E, "PGPASSWORD": password}, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        if r.returncode:
            sys.exit(f"FAILED: the restore stopped: {r.stderr.strip()[:500]}")
        took = time.time() - start
        tables = sql(db, "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1").splitlines()
        count = " UNION ALL ".join(f"SELECT '{t}', count(*) FROM \"{t}\"" for t in tables) + " ORDER BY 1"
        real, copy = (dict(x.split("|") for x in sql(name, count).splitlines()) for name in (db, scratch))
        differ = [f"  {t}: real {real[t]}, restored {copy.get(t, 'missing')}" for t in tables if real[t] != copy.get(t)]
        print(f"Restored {source.name} in {took:.0f} s: {len(tables)} tables, {sum(map(int, copy.values())):,} rows.")
        if differ:
            print("DIFFERENT (normal only if people used the system after the backup):", *differ, sep="\n")
            return 1
        print("OK: every table has the same number of rows as the real database.")
        return 0
    finally:
        sql("template1", f'DROP DATABASE IF EXISTS "{scratch}"', admin, admin_pw)


if __name__ == "__main__":
    sys.exit(main())
