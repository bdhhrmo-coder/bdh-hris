"""Made-up data for a load test: 200 staff and about one year of records.

    python loadtest/seed.py        (an EMPTY database whose name contains "loadtest")

Every name is invented (Staff 001 ...). Password of every account: Load-test-2026. Refuses any other database.
Usernames: load.coh, load.ao, load.hradmin, load.hrproc1, load.ictu, load.sysadmin, load.chiefnurse,
load.sup02 ... (section and unit heads) and load.emp001 ... (ordinary staff).
"""
import os
import random
import sys
from datetime import date, datetime, time, timedelta
from decimal import Decimal

import django

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "bdh_hris.settings")
django.setup()

from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import User
from django.db import connection, transaction
from django.utils import timezone

from accounts.models import RoleAssignment as R
from attendance.models import AttendanceCorrectionLine, AttendanceCorrectionRequest as AC, AttendanceRecord
from attendance.models import AttendanceCorrectionRequestAction as ACAct
from cto.models import CTOClaim, CTOClaimAction, CTOClaimLine, CTOUsageApplication as CU, CTOUsageApplicationAction as CUAct
from employees.models import Employee
from exchange.models import DutyExchangeRequest as EX, DutyExchangeRequestAction as EXAct
from joborders.models import JobOrder, ServiceType
from leave.models import LeaveApplication as LA, LeaveApplicationAction as LAAct, LeaveCreditTransaction, LeaveType
from notifications.models import Notification
from official_requests.models import OfficialRequest as OR, OfficialRequestAction as ORAct
from orgstructure.models import Section, Unit
from schedules.models import DutySchedule, ScheduleCell, ScheduleRow, ShiftCode

if "loadtest" not in str(connection.settings_dict["NAME"]):
    raise SystemExit("Refused: the database name must contain 'loadtest'. Never run this on the live server.")
if Employee.objects.exists():
    raise SystemExit("Refused: this database already has employees.")

transaction.set_autocommit(False)  # all or nothing: a failed run leaves the database empty
rnd = random.Random(2027)
today = timezone.localdate()
PW = make_password("Load-test-2026")
STAFF = 200


def back_date(model, rows, field, whens):
    """Set an auto_now_add date on rows just created."""
    for r, w in zip(rows, whens):
        setattr(r, field, w)
    model.objects.bulk_update(rows, [field], batch_size=2000)


def at(d, h=9):
    return timezone.make_aware(datetime.combine(d, time(h, rnd.randrange(60))))


n = 0


def person(username, position, section=None, unit=None, role=None, scope=None, cosp=False):
    global n
    n += 1
    u = User.objects.create(username=username, password=PW)
    e = Employee.objects.create(user=u, employee_id=f"LOAD-{n:04d}", surname=f"Staff {n:03d}", first_name="Test",
                                position=position, must_change_password=False, date_hired=date(2020, 1, 6),
                                employment_status="COSP" if cosp else "REGULAR")
    if section:
        e.sections.add(section)
    if unit:
        e.units.add(unit)
    if role:
        R.objects.create(employee=e, role=role, section=scope if isinstance(scope, Section) else None,
                         unit=scope if isinstance(scope, Unit) else None)
    return e


sections = {s.name: s for s in Section.objects.all()}
nursing = sections["Nursing Service Section"]
hrs = sections["Human Resources Management Section"]
units = list(Unit.objects.filter(section=nursing))
person("load.coh", "Chief of Hospital I", role=R.CHIEF_OF_HOSPITAL)
person("load.ao", "Administrative Officer V", role=R.ADMINISTRATIVE_OFFICER)
person("load.hradmin", "Administrative Officer IV", hrs, role=R.HR_ADMINISTRATOR)
person("load.hrproc1", "Administrative Aide VI", hrs, role=R.HR_PROCESSOR)
person("load.hrproc2", "Administrative Aide IV", hrs, role=R.HR_PROCESSOR)
person("load.ictu", "Computer Programmer I", hrs, role=R.ICTU_STAFF)
person("load.sysadmin", "Computer Programmer II", hrs, role=R.SYSTEM_ADMINISTRATOR)
person("load.chiefnurse", "Nurse II/ Chief Nurse", nursing, role=R.SUPERVISOR, scope=nursing)
k = 1
for unit in units:
    k += 1
    person(f"load.sup{k:02d}", "Nurse III", nursing, unit, R.SUPERVISOR, unit)
for s in sections.values():
    if s != nursing:
        k += 1
        person(f"load.sup{k:02d}", "Section Head", s, None, R.SUPERVISOR, s)
others = [s for s in sections.values() if s != nursing]
i = 0
while n < STAFF:
    i += 1
    if rnd.random() < 0.55:
        person(f"load.emp{i:03d}", "Nurse I", nursing, units[i % len(units)], cosp=rnd.random() < 0.5)
    else:
        person(f"load.emp{i:03d}", "Administrative Aide III", others[i % len(others)], cosp=rnd.random() < 0.5)

staff = list(Employee.objects.select_related("user").prefetch_related("sections", "units"))
hr_user = User.objects.get(username="load.hrproc1")
year_ago = today - timedelta(days=365)

# Requests: one year already finished, plus the ones waiting now (about 100, five working days of filing).
LIVE = [("SUBMITTED", 4), ("ENDORSED_BY_UNIT_HEAD", 1), ("ENDORSED_BY_SUPERVISOR", 2), ("PROCESSED_BY_HR", 2),
        ("RECOMMENDED_BY_AO", 1)]
live_status = [s for s, w in LIVE for _ in range(w)]
filers = [e for e in staff if not e.role_assignments.exists()]
types = {t.code: t for t in LeaveType.objects.all()}
regular_types = [t for t in types.values() if t.applicable_to in ("REGULAR", "BOTH")]
cosp_types = [t for t in types.values() if t.applicable_to in ("COSP", "BOTH")]


def spread(done, live):
    """[(status, filed date)]: finished ones across the year, live ones in the last week."""
    return ([("APPROVED", year_ago + timedelta(days=rnd.randrange(355))) for _ in range(done)]
            + [(live_status[j % len(live_status)], today - timedelta(days=rnd.randrange(7))) for j in range(live)])


def with_actions(model, act, fk, rows, plan, when_field, steps=("submit", "endorse", "process", "recommend", "approve")):
    model.objects.bulk_create(rows, batch_size=2000)
    back_date(model, rows, when_field, [at(d) for _, d in plan])
    order = ["SUBMITTED", "ENDORSED_BY_SUPERVISOR", "PROCESSED_BY_HR", "RECOMMENDED_BY_AO", "APPROVED"]
    acts, whens = [], []
    for r, (status, d) in zip(rows, plan):
        upto = order.index(status) if status in order else 1
        for j in range(upto + 1):
            res = status if j == upto else order[j]
            owner = getattr(r, "employee", None) or getattr(r, "employee_a", None)
            acts.append(act(**{fk: r}, action=steps[j], resulting_status=res,
                            acted_by=owner.user if j == 0 else hr_user))
            whens.append(at(d + timedelta(days=j)))
    act.objects.bulk_create(acts, batch_size=2000)
    back_date(act, acts, "acted_at", whens)


plan, rows = spread(1800, 40), []
for status, d in plan:
    e = rnd.choice(filers)
    cosp = e.employment_status == "COSP"
    start = d + timedelta(days=rnd.randrange(3, 20))
    days = rnd.choice([1, 1, 2, 3])
    rows.append(LA(employee=e, leave_type=rnd.choice(cosp_types if cosp else regular_types), start_date=start,
                   end_date=start + timedelta(days=days - 1), number_of_days=Decimal(days), justification="Made-up",
                   status=status, route="COSP" if cosp else "REGULAR"))
with_actions(LA, LAAct, "application", rows, plan, "submitted_at")

plan, rows = spread(500, 20), []
for status, d in plan:
    start = d + timedelta(days=rnd.randrange(3, 20))
    rows.append(CU(employee=rnd.choice(filers), start_date=start, end_date=start, number_of_days=Decimal(1),
                   reason="Made-up", status=status))
with_actions(CU, CUAct, "application", rows, plan, "submitted_at")

plan, rows = spread(300, 12), []
nurses = [e for e in filers if e.units.all()]
for status, d in plan:
    a, b = rnd.sample(nurses, 2)
    rows.append(EX(employee_a=a, employee_b=b, date_a=d + timedelta(days=8), date_b=d + timedelta(days=9),
                   reason="Made-up", status=status, consented_at=at(d)))
with_actions(EX, EXAct, "request", rows, plan, "filed_at")

plan, rows = spread(900, 20), []
for status, d in plan:
    e = rnd.choice(filers)
    rows.append(OR(request_type=rnd.choice(["TRAVEL", "OFFICIAL_BUSINESS"]), employee=e, start_date=d + timedelta(days=4),
                   end_date=d + timedelta(days=4), destination="Made-up town", purpose="Made-up", status=status))
with_actions(OR, ORAct, "request", rows, plan, "submitted_at")

plan = [("APPROVED", d) for _, d in spread(1200, 0)] + [("SUBMITTED" if j % 2 else "VALIDATED", today) for j in range(20)]
rows = []
for j, (status, d) in enumerate(plan):
    e = rnd.choice(filers)
    rows.append(AC(correction_type="FORMAL", employee=e, validator="ICTU" if j % 2 else "HR", status=status,
                   filed_by=e.user))
AC.objects.bulk_create(rows, batch_size=2000)
back_date(AC, rows, "submitted_at", [at(d) for _, d in plan])
AttendanceCorrectionLine.objects.bulk_create([
    AttendanceCorrectionLine(request=r, date=d, time_in=time(8), time_out=time(17), reason_category="OFFLINE",
                             reason="Made-up") for r, (_, d) in zip(rows, plan)])
acts, whens = [], []
for r, (status, d) in zip(rows, plan):
    done = {"SUBMITTED": 1, "VALIDATED": 2, "APPROVED": 3}[status]
    for j, (a, res) in enumerate([("submit", "SUBMITTED"), ("validate", "VALIDATED"), ("approve", "APPROVED")][:done]):
        acts.append(ACAct(request=r, action=a, resulting_status=res, acted_by=hr_user if j else r.filed_by))
        whens.append(at(d + timedelta(days=j)))
ACAct.objects.bulk_create(acts, batch_size=2000)
back_date(ACAct, acts, "acted_at", whens)

# CTO claims: 1,200 credited lines, 15 waiting.
claims = []
for j in range(415):
    e = rnd.choice(filers)
    claims.append(CTOClaim(employee=e, filed_by=e.user, route="OT", status="APPROVED" if j < 400 else "PENDING",
                           current_step="" if j < 400 else rnd.choice(["SUPERVISOR", "HR", "AO", "COH"])))
CTOClaim.objects.bulk_create(claims)
lines = []
for c in claims:
    for _ in range(3):
        w = today - timedelta(days=rnd.randrange(10, 330))
        done = c.status == "APPROVED"
        lines.append(CTOClaimLine(claim=c, work_date=w, hours_worked=Decimal(4), day_type="WEEKDAY", shift_hours_used=8, multiplier_applied=Decimal(1),
                                  credited_hours=Decimal(4), credited_days=Decimal("0.5"),
                                  state="CREDITED" if done else "PENDING", effective_date=w if done else None,
                                  year_earned=w.year if done else None,
                                  use_deadline=date(today.year + 1, 12, 15) if done else None))
CTOClaimLine.objects.bulk_create(lines)
acts, whens = [], []
for c in claims:
    done = c.status == "APPROVED"
    d = today - timedelta(days=rnd.randrange(10, 330) if done else rnd.randrange(7))
    for j, (a, step) in enumerate([("submit", ""), ("approve", "SUPERVISOR"), ("approve", "HR"), ("approve", "AO"),
                                   ("approve", "COH")][:5 if done else 1]):
        acts.append(CTOClaimAction(claim=c, action=a, step=step, acted_by=hr_user if j else c.filed_by))
        whens.append(at(d + timedelta(days=j)))
CTOClaimAction.objects.bulk_create(acts, batch_size=2000)
back_date(CTOClaimAction, acts, "acted_at", whens)

# Leave credits: monthly lines.
tx = []
for e in staff:
    for t in ([types["VL"], types["SL"]] if e.employment_status == "REGULAR" and "VL" in types else cosp_types[:1]):
        for m in range(12):
            tx.append(LeaveCreditTransaction(employee=e, leave_type=t, transaction_type="EARNED", days=Decimal("1.25"),
                                             transaction_date=year_ago + timedelta(days=30 * m), created_by=hr_user))
LeaveCreditTransaction.objects.bulk_create(tx, batch_size=2000)

# Attendance: every employee, every day of the year (73,000 lines).
AttendanceRecord.objects.bulk_create([
    AttendanceRecord(employee=e, date=year_ago + timedelta(days=d), time_in=time(8), time_out=time(17),
                     source="BIOMETRIC", recorded_by=hr_user) for e in staff for d in range(365)], batch_size=5000)

# Notifications: 150 each (30,000), 10 unread.
notes = [Notification(recipient=e, message="Made-up: your request was approved.", url="/leave/mine/", is_read=j >= 10)
         for e in staff for j in range(150)]
Notification.objects.bulk_create(notes, batch_size=5000)
back_date(Notification, notes, "created_at", [at(today - timedelta(days=j * 2)) for _ in staff for j in range(150)])

# Duty schedules: 14 months for every section and unit.
code = ShiftCode.objects.filter(is_duty=True).first()
areas = [("section", s) for s in others] + [("unit", u) for u in units]
y, m = today.year - 1, today.month
for _ in range(14):
    first = date(y, m, 1)
    nxt = date(y + (m == 12), m % 12 + 1, 1)
    for kind, area in areas:
        sch = DutySchedule.objects.create(**{kind: area}, year=y, month=m, status="RECORDED", prepared_by=hr_user,
                                          preparer_role="HR", cutoff_date=first - timedelta(days=10), recorded_at=at(first))
        rws = ScheduleRow.objects.bulk_create([ScheduleRow(schedule=sch, employee=e, designation=e.position)
                                               for e in area.employees.all()])
        ScheduleCell.objects.bulk_create([ScheduleCell(row=r, date=first + timedelta(days=d), shift=code)
                                          for r in rws for d in range((nxt - first).days)], batch_size=5000)
    y, m = nxt.year, nxt.month

# Job orders: 600 closed, 15 waiting.
st = list(ServiceType.objects.filter(preventive=False, sensitive=False))
JobOrder.objects.bulk_create([
    JobOrder(reference=f"JO-LOAD-{j:04d}", employee=e, section=(e.sections.first() or nursing), service_type=rnd.choice(st),
             priority="MEDIUM", location="Made-up room", details="Made-up", filed_by=e.user,
             status="CLOSED" if j < 600 else "SUBMITTED")
    for j in range(615) for e in [rnd.choice(filers)]], batch_size=2000)

transaction.commit()
transaction.set_autocommit(True)
with connection.cursor() as c:
    if connection.vendor == "postgresql":
        c.execute("ANALYZE")
print("Seeded:", Employee.objects.count(), "staff,", LA.objects.count(), "leave,", AttendanceRecord.objects.count(),
      "attendance lines,", ScheduleCell.objects.count(), "schedule days,", Notification.objects.count(), "notifications")
