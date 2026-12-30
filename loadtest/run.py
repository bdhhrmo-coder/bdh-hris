"""Load test: many people using the system at the same time. Needs only Python (no extra packages).

    python loadtest/run.py http://127.0.0.1:8000 --users 60 --seconds 60

Works only on a system filled by loadtest/seed.py (it signs in as load.*); NEVER run it on the live server.
Each made-up person signs in, opens Home (and the parts that load after it), then keeps working, with a pause of
3 to 10 seconds between steps (--pause 0 = no pause, a stress test). Out of 100 steps about 12 file or approve
something and 3 print a PDF or a report (--pages-only = open pages only). It ADDS and CHANGES made-up requests.
"""
import argparse
import random
import re
import threading
import time
from collections import defaultdict
from datetime import date, timedelta
from http.cookiejar import CookieJar
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, HTTPRedirectHandler, ProxyHandler, Request, build_opener

PASSWORD = "Load-test-2026"
PDF = (200,)
HOME = ["/hris/home/", "/hris/home/my-requests/", "/hris/home/calendar/"]
STAFF = ["/leave/mine/", "/leave/apply/", "/cto/mine/", "/schedules/mine/", "/notifications/", "/attendance/mine/",
         "/official-requests/mine/"]
APPROVER = ["/leave/queue/", "/cto/queue/", "/exchange/queue/", "/official-requests/queue/", "/attendance/correction/queue/"]
# (username, pages): approvers first, then ordinary staff.
SPECIAL = [("load.coh", APPROVER + ["/dashboard/", "/hris/home/role/ao_coh/"]),
           ("load.ao", APPROVER + ["/hris/home/role/ao_coh/"]),
           ("load.hradmin", APPROVER + ["/hris/home/role/hr_admin/", "/employees/", "/employees/?q=Staff+05", "/audit-log/"]),
           ("load.hrproc1", APPROVER + ["/hris/home/role/hr_proc/"]), ("load.hrproc2", APPROVER),
           ("load.chiefnurse", APPROVER + ["/hris/home/role/supervisor/"])] + [
           (f"load.sup{i:02d}", APPROVER + ["/hris/home/role/supervisor/"]) for i in range(2, 19)]


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def main():
    p = argparse.ArgumentParser()
    p.add_argument("url")
    p.add_argument("--users", type=int, default=60)
    p.add_argument("--seconds", type=int, default=60)
    p.add_argument("--pause", type=float, nargs="*", default=[3, 10])
    p.add_argument("--ramp", type=float, default=15, help="seconds over which everybody signs in")
    p.add_argument("--pages-only", action="store_true")
    a = p.parse_args()
    base, times, errors, lock = a.url.rstrip("/"), defaultdict(list), defaultdict(int), threading.Lock()
    pause = (a.pause * 2)[:2] if a.pause else [0, 0]
    stop = time.time() + a.ramp + a.seconds
    n_special = min(len(SPECIAL), max(1, a.users // 4))  # one in four is an approver, as in BDH
    people = SPECIAL[:n_special] + [(f"load.emp{i:03d}", STAFF) for i in range(1, a.users - n_special + 1)]

    def one(k, username, pages):
        rnd = random.Random(k)
        opener = build_opener(HTTPCookieProcessor(CookieJar()), NoRedirect(), ProxyHandler({}))

        def get(path, data=None, label=None, ok=None):
            t = time.time()
            try:
                with opener.open(Request(base + path, data=data, headers={"Referer": base + path}), timeout=120) as r:
                    raw = r.read()
                    body, code = raw.decode("utf-8", "replace"), r.status
                    if ok == PDF and not raw.startswith(b"%PDF"):
                        code = "not a PDF"
            except HTTPError as e:
                body, code = "", e.code
            except Exception as e:  # noqa: BLE001 - counted and reported
                body, code = "", type(e).__name__
            with lock:
                times[label or path].append(time.time() - t)
                if code not in (ok or ((200,) if data is None else (302,))):
                    errors[f"{label or path}: {code}"] += 1
            return body

        def csrf(html):
            m = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', html)
            return m[1] if m else ""

        def post(path, html, label, **fields):
            # 403 = someone else acted on it first; the system refused the second one, which is right.
            get(path, urlencode({"csrfmiddlewaretoken": csrf(html), **fields}).encode(), label, ok=(302, 403))

        def file_leave():
            html = get("/leave/apply/")
            day = (date.today() + timedelta(days=rnd.randrange(20, 300))).isoformat()
            kind = re.search(r'<option value="(\d+)"[^>]*>\s*(?:Vacation Leave|COSP Leave)', html)
            if kind:
                post("/leave/apply/", html, "file a leave", leave_type=kind[1], start_date=day, end_date=day,
                     number_of_days="1", justification="Made-up", location="PH", commutation="NOT_REQUESTED")

        def file_job_order():
            html = get("/job-orders/new/")
            office = re.search(r'<option value="([us]\d+)"', html) or re.search(r'value="([us]\d+)"', html)
            if office:
                get("/job-orders/new/", urlencode({
                    "csrfmiddlewaretoken": csrf(html), "office": office[1], "category": "REPAIR", "service_type": repair(html),
                    "priority": "MEDIUM", "location": f"Room {rnd.randrange(999)}", "details": "Made-up",
                    "continue_anyway": "1"}).encode(), "file a job order")

        def repair(html):
            m = re.search(r'<option value="(\d+)" data-cat="REPAIR"', html)
            return m[1] if m else ""

        def approve():
            html = get(rnd.choice(APPROVER[:4]))
            steps = [(path, m) for path, form in re.findall(r'<form method="post" action="(/[a-z-]+/\d+/action/)"(.*?)</form>', html, re.S)
                     for m in re.findall(r'name="action" value="([a-z_]+)"', form)[:1] if m not in ("return", "reject")]
            if steps:
                path, action = rnd.choice(steps)
                post(path, html, "approve or process", action=action)

        def print_one():
            if username.startswith(("load.coh", "load.ao", "load.hr")):  # the report is for HR, the AO and the COH
                get("/dashboard/reports/leave-balances/?format=" + rnd.choice(["pdf", "excel"]), label="report (PDF or Excel)")
                return
            html = get("/leave/mine/")
            links = re.findall(r'href="(/leave/\d+/print/[a-z0-9-]+/)"', html)
            if links:
                get(rnd.choice(links), label="print a leave form", ok=PDF)

        approver = username.startswith(("load.coh", "load.ao", "load.hr", "load.chief", "load.sup"))
        time.sleep(a.ramp * k / max(1, a.users))
        token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', get("/hris/login/", label="login page"))
        if not token:
            return
        get("/hris/login/", urlencode({"csrfmiddlewaretoken": token[1], "username": username,
                                       "password": PASSWORD}).encode(), "sign in")
        for path in HOME:
            get(path)
        while time.time() < stop:
            time.sleep(rnd.uniform(*pause))
            chance = 1 if a.pages_only else rnd.random()
            if chance < .03:
                print_one()
                continue
            if chance < .15:
                approve() if approver else rnd.choice([file_leave, file_leave, file_job_order])()
                continue
            for path in ([rnd.choice(pages)] if rnd.random() < 0.7 else HOME):
                get(path)

    threads = [threading.Thread(target=one, args=(k, *who), daemon=True) for k, who in enumerate(people)]
    start = time.time()
    [t.start() for t in threads]
    [t.join(timeout=max(1, stop + 130 - time.time())) for t in threads]
    took = time.time() - start
    every = sorted(t for v in times.values() for t in v)

    def pick(v, q):
        return v[min(len(v) - 1, int(len(v) * q))]

    print(f"{'Page':40}{'Opened':>8}{'Typical':>9}{'95 of 100':>11}{'Slowest':>9}   (seconds)")
    for path, v in sorted(times.items(), key=lambda x: -pick(sorted(x[1]), .95)):
        v.sort()
        print(f"{path:40}{len(v):8}{pick(v, .5):9.2f}{pick(v, .95):11.2f}{v[-1]:9.2f}")
    print(f"\n{a.users} people, {len(every)} pages in {took:.0f} s ({len(every) / took:.1f} a second). Typical "
          f"{pick(every, .5):.2f} s; average {sum(every) / len(every):.2f} s; 95 of 100 within {pick(every, .95):.2f} s; "
          f"99 of 100 within {pick(every, .99):.2f} s; slowest {every[-1]:.2f} s.")
    bad = sum(errors.values())
    print(f"Errors: {bad} of {len(every)} ({100 * bad / len(every):.2f}%)", dict(errors) or "")


if __name__ == "__main__":
    main()
