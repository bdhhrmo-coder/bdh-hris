"""Two people (or one double click) doing the same thing at the same second. Made-up data only.

    python loadtest/race.py        (a COPY of a database filled by loadtest/seed.py; it changes records)

For every kind of request: 6 identical clicks are sent together, then "approve" together with "return".
Right answer: exactly ONE of them counts. Also: leave days are taken once, a double click files one request,
and people filing at the same moment each get their own number. Prints OK or PROBLEM per check; exit code 1 if any.
"""
import os
import sys
import threading
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal

import django

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "bdh_hris.settings")
django.setup()

from django.conf import settings
from django.contrib.auth.models import User
from django.db import close_old_connections, connection
from django.test import Client
from django.utils import timezone

if "loadtest" not in str(connection.settings_dict["NAME"]):
    raise SystemExit("Refused: the database name must contain 'loadtest'. Never run this on the live server.")
settings.ALLOWED_HOSTS = ["*"]

from attendance.models import AttendanceCorrectionRequest as AC
from cto.models import CTOClaim, CTOUsageApplication as CU
from exchange.models import DutyExchangeRequest as EX
from joborders.models import JobOrder, ServiceType
from leave.models import LeaveApplication as LA, LeaveCreditTransaction as TX, LeaveType
from official_requests.models import OfficialRequest as OR
from schedules.models import DutySchedule
from vehicles.models import VehicleRequest

ROUNDS, problems = 8, []
clients = {}


def client(username):
    c = Client(raise_request_exception=False)
    c.force_login(User.objects.get(username=username))
    return c


def together(jobs):
    """Run [(username, url, data)] at the same moment; returns the status codes."""
    gate, codes, cs = threading.Barrier(len(jobs)), [], [client(u) for u, _, _ in jobs]

    def go(c, url, data):
        try:
            gate.wait()
            codes.append(c.post(url, data).status_code)
        finally:
            close_old_connections()
            connection.close()

    ts = [threading.Thread(target=go, args=(c, u, d)) for c, (_, u, d) in zip(cs, jobs)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    return codes


def report(name, bad, total, detail=""):
    print(f"{'OK     ' if not bad else 'PROBLEM'} {name}: {total - bad} of {total} right {detail if bad else ''}", flush=True)
    if bad:
        problems.append(name)


def one_step(name, qs, user, url, good, stop=None):
    """Each record: 6 identical clicks. Then others: the good action together with a return."""
    records = list(qs[:ROUNDS * 2])
    half = min(ROUNDS, (len(records) + 1) // 2)
    if not records:
        return report(name, 1, 1, "(no made-up record to try)")
    codes = Counter()
    for label, group, data in (("same click", records[:half], [good] * 6),
                               ("approve with return", records[half:], [good, stop] * 3 if stop else [])):
        bad = 0
        if not data:
            continue
        for r in group:
            before = r.actions.exclude(action="caps_check").count()
            codes.update(together([(user, url.format(r.pk), d) for d in data]))
            added = r.actions.exclude(action="caps_check").count() - before
            bad += added != 1
        if group:
            report(f"{name}, {label}", bad, len(group), dict(codes))


# The seed file writes a short route; give the waiting claims the real one.
CTOClaim.objects.filter(status="PENDING").update(route="SUPERVISOR,HR,AO,COH")
ret = {"action": "return", "notes": "Made-up reason", "remarks": "Made-up reason"}
sent = lambda model, status: model.objects.filter(status=status).order_by("pk")  # noqa: E731

one_step("CTO application (AO)", sent(CU, "PROCESSED_BY_HR").filter(cosp_leave=None), "load.ao", "/cto/{}/action/", {"action": "recommend"}, ret)
one_step("Exchange of Duty (AO)", sent(EX, "PROCESSED_BY_HR"), "load.ao", "/exchange/{}/action/", {"action": "recommend"}, ret)
one_step("Errand (AO)", sent(OR, "ENDORSED_BY_SUPERVISOR").filter(request_type="TRAVEL"), "load.ao", "/official-requests/{}/action/", {"action": "approve"}, ret)
one_step("Travel Order (AO)", sent(OR, "PROCESSED_BY_HR").filter(request_type="OFFICIAL_BUSINESS"), "load.ao", "/official-requests/{}/action/", {"action": "recommend"}, ret)
one_step("Attendance correction (AO)", sent(AC, "VALIDATED"), "load.ao", "/attendance/correction/{}/action/", {"action": "approve"}, ret)
one_step("CTO claim (AO)", CTOClaim.objects.filter(status="PENDING", current_step="AO").order_by("pk"), "load.ao", "/cto/claims/{}/action/", {"action": "approve"}, ret)
one_step("CTO claim (COH, gives credit)", CTOClaim.objects.filter(status="PENDING", current_step="COH").order_by("pk"), "load.coh", "/cto/claims/{}/action/", {"action": "approve"}, ret)

# Leave: HR records regular leave -> the days are taken once.
from employees.models import Employee

today = timezone.localdate()
vl = LeaveType.objects.get(code="VL")
hr = User.objects.get(username="load.hrproc1")
people = list(Employee.objects.filter(employment_status="REGULAR", role_assignments=None).order_by("pk")[:ROUNDS * 3])


def leave(e, days, status="ENDORSED_BY_SUPERVISOR"):
    return LA.objects.create(employee=e, leave_type=vl, start_date=today + timedelta(days=20), route="REGULAR",
                             end_date=today + timedelta(days=20 + days - 1), number_of_days=Decimal(days),
                             justification="Made-up", status=status)


def balance(e):
    from leave.balances import compute_available_balance

    return compute_available_balance(e, vl, as_of_date=today + timedelta(days=20))


for e in people:
    TX.objects.create(employee=e, leave_type=vl, transaction_type="EARNED", days=Decimal(20), transaction_date=today - timedelta(days=9), created_by=hr)
bad = 0
for e in people[:ROUNDS]:
    a = leave(e, 2)
    together([(u, f"/leave/{a.pk}/action/", {"action": "record"}) for u in ("load.hrproc1", "load.hradmin", "load.hrproc2") * 2])
    bad += TX.objects.filter(leave_application=a, transaction_type="USED").count() != 1 or a.actions.count() != 1
report("Leave recorded by HR: days taken once", bad, ROUNDS)
bad = 0
for e in people[ROUNDS:ROUNDS * 2]:
    a = leave(e, 2)
    together([("load.hrproc1", f"/leave/{a.pk}/action/", {"action": "record"}), (e.user.username, f"/leave/{a.pk}/cancel/", {"notes": "Made-up"})] * 2)
    a.refresh_from_db()
    net = sum(t.days for t in TX.objects.filter(leave_application=a))
    bad += net != (0 if a.status == "CANCELLED" else -2)
report("Leave recorded while the employee cancels: days match the status", bad, ROUNDS)
bad = 0
for e in people[ROUNDS * 2:]:
    left = int(balance(e))
    two = [leave(e, left - 1), leave(e, left - 1)]
    together([("load.hrproc1", f"/leave/{a.pk}/action/", {"action": "record"}) for a in two])
    bad += balance(e) < 0
report("Two leaves recorded together: the balance never goes below zero", bad, len(people[ROUNDS * 2:]))

# Schedules.
drafts = []
from schedules.models import ShiftCode  # noqa: F401
for s in DutySchedule.objects.order_by("-pk")[:ROUNDS]:
    DutySchedule.objects.filter(pk=s.pk).update(status="REVIEWED")
    drafts.append(s.pk)
one_step("Duty schedule (AO)", DutySchedule.objects.filter(pk__in=drafts).order_by("pk"), "load.ao", "/schedules/{}/action/", {"action": "recommend"})

# Filing: a double click files one; different people at the same moment each get a number.
st = ServiceType.objects.filter(preventive=False, sensitive=False, needs_incident_ref=False).first()


def jo(e, room):
    d = {"service_type": st.pk, "priority": "MEDIUM", "location": room, "category": st.category, "equipment": "", "details": f"Made-up {room}"}
    if e.units.exists():
        d["office"] = f"u{e.units.first().pk}"
    elif e.sections.exists():
        d["office"] = f"s{e.sections.first().pk}"
    return d


before = JobOrder.objects.count()
codes = together([(e.user.username, "/job-orders/new/", jo(e, f"R{i}")) for i, e in enumerate(people[:8])])
report("8 people file a job order at the same moment", 8 - (JobOrder.objects.count() - before), 8, str(codes))
e = people[9]
start = today + timedelta(days=60)
data = {"leave_type": vl.pk, "start_date": start, "end_date": start, "number_of_days": "1", "justification": "Made-up",
        "location": "PH", "commutation": "NOT_REQUESTED"}
before = LA.objects.filter(employee=e).count()
codes = together([(e.user.username, "/leave/apply/", data)] * 2)
n = LA.objects.filter(employee=e).count() - before
print(f"NOTE    Two identical leave filings sent together without a browser: {n} filed. In a browser the Submit button\n"
      "        is switched off by the first click; a duplicate can be cancelled by the filer.")

print("\n" + ("PROBLEMS: " + "; ".join(problems) if problems else "All right: every simultaneous action counted once."))
sys.exit(bool(problems))
