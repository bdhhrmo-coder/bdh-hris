"""Speed check on THIS computer, in one go. Test PC only, never the live server (deploy/windows/server_check.ps1 runs it).

    .venv\\Scripts\\python scripts\\load_check.py [--admin-user postgres] [--users 30 60] [--seconds 60]

It makes its own database (hris_loadtest_check) with 200 made-up staff, starts its own copy of the system on port
8099, and measures: opening pages, filing, approving, searching, printing and reports with many people at once;
five people printing together; the database's answer time; processor and memory; and simultaneous clicks
(loadtest/race.py). Then it stops that copy and removes only the database it made. The usual database is not touched.
"""
import argparse
import getpass
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from bdh_hris.envfile import load_env_file  # noqa: E402

load_env_file(ROOT / ".env")
DB, PORT, PY = "hris_loadtest_check", "8099", sys.executable


def cpu_times():
    """(busy, total) of the whole computer since it started."""
    if os.name == "nt":
        import ctypes

        t = [ctypes.c_ulonglong() for _ in range(3)]
        ctypes.windll.kernel32.GetSystemTimes(*[ctypes.byref(x) for x in t])
        idle, kernel, user = (x.value for x in t)  # Windows counts idle inside kernel
        return kernel + user - idle, kernel + user
    v = [int(x) for x in open("/proc/stat").readline().split()[1:9]]
    return sum(v) - v[3] - v[4], sum(v)


def memory_used():
    """Percent of the computer's memory in use."""
    if os.name == "nt":
        import ctypes

        class M(ctypes.Structure):
            _fields_ = [("size", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(f"x{i}", ctypes.c_ulonglong) for i in range(7)]

        m = M()
        m.size = ctypes.sizeof(M)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return m.load
    d = {k: int(v.split()[0]) for k, v in (x.split(":") for x in open("/proc/meminfo"))}
    return round(100 * (1 - d["MemAvailable"] / d["MemTotal"]))


class Watch:
    """Processor and memory every 2 seconds while something runs."""
    def __enter__(self):
        self.on, self.cpu, self.mem = True, [], []
        self.t = threading.Thread(target=self.run)
        self.t.start()
        return self

    def run(self):
        b, t = cpu_times()
        while self.on:
            time.sleep(2)
            b2, t2 = cpu_times()
            self.cpu.append(100 * (b2 - b) / max(1, t2 - t))
            self.mem.append(memory_used())
            b, t = b2, t2

    def __exit__(self, *x):
        self.on = False
        self.t.join()
        print(f"Processor: average {sum(self.cpu) / len(self.cpu):.0f}%, highest {max(self.cpu):.0f}%. "
              f"Memory in use: highest {max(self.mem)}%.", flush=True)


def db_speed():
    import django

    django.setup()
    from django.db import connection

    from leave.models import LeaveApplication
    from notifications.models import Notification

    times = []
    for i in range(1, 201):
        t = time.perf_counter()
        list(LeaveApplication.objects.filter(status="SUBMITTED")[:50])
        list(Notification.objects.filter(recipient_id=i).order_by("-created_at")[:20])
        times.append((time.perf_counter() - t) * 500)  # two searches: milliseconds each
    times.sort()
    with connection.cursor() as c:
        c.execute("SHOW max_connections")
        most = c.fetchone()[0]
    print(f"Database answer time: typical {times[100]:.1f} ms, 95 of 100 within {times[190]:.1f} ms. "
          f"Connections allowed: {most}.", flush=True)


def printing(base, n=5):
    """n people print a CSC Form No. 6 at the same moment while another person keeps opening Home."""
    from http.cookiejar import CookieJar
    from urllib.parse import urlencode
    from urllib.request import HTTPCookieProcessor

    from leave.models import LeaveApplication

    pks = list(LeaveApplication.objects.filter(route="REGULAR").values_list("pk", flat=True)[:n])

    def login(name):
        o = build_opener(HTTPCookieProcessor(CookieJar()), ProxyHandler({}))
        token = re.search(r'csrfmiddlewaretoken" value="([^"]+)', o.open(base + "/hris/login/").read().decode())[1]
        o.open(base + "/hris/login/", urlencode({"csrfmiddlewaretoken": token, "username": name, "password": "Load-test-2026"}).encode())
        return o

    people, other, took, good, home = [login("load.hrproc1") for _ in pks], login("load.emp010"), [], [], []

    def one(o, pk):
        t = time.time()
        good.append(o.open(f"{base}/leave/{pk}/print/csc-form-6/", timeout=180).read().startswith(b"%PDF"))
        took.append(time.time() - t)

    ts = [threading.Thread(target=one, args=x) for x in zip(people, pks)]
    [t.start() for t in ts]
    while any(t.is_alive() for t in ts):
        t = time.time()
        other.open(base + "/hris/home/", timeout=180).read()
        home.append(time.time() - t)
        time.sleep(.2)
    ok = len(good) == n and all(good)
    print(f"{n} people printing together: {'all got their PDF' if ok else f'PROBLEM: only {sum(good)} of {n} got a PDF'}, slowest "
          f"{max(took or [0]):.1f} s. Another person's Home page meanwhile: slowest {max(home or [0]):.1f} s.", flush=True)
    return ok


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--admin-user")
    p.add_argument("--users", type=int, nargs="*", default=[30, 60])
    p.add_argument("--seconds", type=int, default=60)
    a = p.parse_args()
    user = os.environ.get("BDH_HRIS_DB_USER", "bdh_hris")
    if not os.environ.get("BDH_HRIS_DB_NAME"):
        sys.exit("BDH_HRIS_DB_NAME is not set in .env: this check needs PostgreSQL.")
    if os.environ.get("BDH_HRIS_TEST_SYSTEM") != "1":
        sys.exit("Refused: this is not marked as a test system (BDH_HRIS_TEST_SYSTEM=1 in .env). Never run it on the live server.")
    admin = {"user": a.admin_user or user, "password": getpass.getpass(f"Database password of {a.admin_user}: ")
             if a.admin_user else os.environ.get("BDH_HRIS_DB_PASSWORD", ""),
             "host": os.environ.get("BDH_HRIS_DB_HOST", "localhost"), "port": os.environ.get("BDH_HRIS_DB_PORT", "5432")}
    import psycopg2

    def server_sql(*statements):
        con = psycopg2.connect(dbname="postgres", **admin)
        con.autocommit = True
        try:
            with con.cursor() as c:
                for s in statements:
                    c.execute(s)
        finally:
            con.close()

    try:
        server_sql(f'CREATE DATABASE {DB} OWNER "{user}" TEMPLATE template0 ENCODING \'UTF8\'')
    except psycopg2.Error as e:
        sys.exit(f"Could not create {DB}: {str(e).strip()}\n(If the user may not create databases, add --admin-user postgres. "
                 f"If it already exists from an interrupted run, remove {DB} by hand first.)")
    media = tempfile.mkdtemp(prefix="kaagapay-loadtest-")
    os.environ.update(BDH_HRIS_DB_NAME=DB, BDH_HRIS_PORT=PORT, BDH_HRIS_HOST="127.0.0.1", BDH_HRIS_DEBUG="0", BDH_HRIS_ALLOWED_HOSTS="*",
                      BDH_HRIS_MEDIA_ROOT=media, DJANGO_SETTINGS_MODULE="bdh_hris.settings", BDH_HRIS_JOB_ORDER_START="",
                      BDH_HRIS_VEHICLES_START="", BDH_HRIS_INCIDENTS_START="", BDH_HRIS_PERFORMANCE_START="",
                      BDH_HRIS_OUT_ON_PASS_START="", PYTHONIOENCODING="utf-8")
    base, server, ok = f"http://127.0.0.1:{PORT}", None, True
    log = open(Path(media) / "server.log", "w+", encoding="utf-8", errors="replace")
    try:
        for args in (["manage.py", "migrate", "-v0"], ["loadtest/seed.py"]):
            subprocess.run([PY, *args], cwd=ROOT, check=True)
        server = subprocess.Popen([PY, "serve.py"], cwd=ROOT, stdout=log, stderr=log)
        for _ in range(100):
            try:
                build_opener(ProxyHandler({})).open(base + "/hris/login/", timeout=2)
                break
            except Exception:  # noqa: BLE001 - still starting
                time.sleep(.5)
        else:
            sys.exit("FAILED: the system did not start.")
        log.flush()
        print(re.search(r"\(\d+ threads\)|$", Path(log.name).read_text(encoding="utf-8", errors="replace"))[0] or "(threads not shown)", flush=True)
        db_speed()
        ok = printing(base) and ok
        for n in a.users:
            print(f"\n--- {n} people working at the same time", flush=True)
            with Watch():
                r = subprocess.run([PY, "loadtest/run.py", base, "--users", str(n), "--seconds", str(a.seconds)], cwd=ROOT,
                                   capture_output=True, text=True, encoding="utf-8", errors="replace")
            print(r.stdout or r.stderr, flush=True)
            within, failed = re.search(r"95 of 100 within ([\d.]+) s", r.stdout), re.search(r"Errors: (\d+) of (\d+)", r.stdout)
            good = bool(within and failed) and float(within[1]) <= 5 and int(failed[1]) <= int(failed[2]) / 200
            print(f"{'PASS' if good else 'NOT PASSED'} for {n} people (pass = 95 of 100 pages within 5 s, errors under 0.5%)", flush=True)
            ok = ok and good
        print("\n--- Two people, or two clicks, at the same second", flush=True)
        r = subprocess.run([PY, "loadtest/race.py"], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        print(r.stdout, flush=True)
        ok = ok and r.returncode == 0
        log.flush()
        lines = [x for x in Path(log.name).read_text(encoding="utf-8", errors="replace").splitlines() if " ERROR " in x]
        print(f"Errors in the system's log during the test: {len(lines)}", *lines[:5], sep="\n")
    finally:
        if server:
            server.terminate()
            server.wait()
        log.close()
        from django.db import connections

        connections.close_all()
        try:
            server_sql(f"DROP DATABASE IF EXISTS {DB}")
        except psycopg2.Error as e:
            print(f"Please remove the database {DB} by hand: {str(e).strip()}")
    print("\nLOAD CHECK:", "PASSED" if ok else "NOT PASSED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
