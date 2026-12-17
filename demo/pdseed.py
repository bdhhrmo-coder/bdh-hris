from datetime import date, timedelta
from decimal import Decimal
from employees.models import Employee
from official_requests.models import OfficialRequest as OR
from perdiem.models import PerDiemRecord, PerDiemAction
from perdiem import rules
from django.contrib.auth import get_user_model
U = get_user_model()
lab = U.objects.get(username="demo.labstaff").employee
hr = U.objects.get(username="demo.hrproc")
st = sorted(rules.TRIP_STATUSES)[0] if not hasattr(OR, "FORWARDED_TO_CAPITOL") else OR.FORWARDED_TO_CAPITOL
t1 = OR.objects.create(request_type=OR.OFFICIAL_BUSINESS, employee=lab, start_date=date(2026,12,7), end_date=date(2026,12,9), destination="Made-up City", purpose="Made-up training", status=st, expenses_authorized=OR.PER_DIEM)
t2 = OR.objects.create(request_type=OR.OFFICIAL_BUSINESS, employee=lab, start_date=date(2026,12,21), end_date=date(2026,12,22), destination="Made-up Town", purpose="Made-up meeting", status=st, expenses_authorized=OR.PER_DIEM)
r = PerDiemRecord.objects.create(trip=t1, amount=Decimal("3600.00"), released_on=date(2026,12,4), release_ref="DV-DEMO-001", due_on=rules.due_date(t1), entered_by=hr)
PerDiemAction.objects.create(record=r, action="remark", notes="Refund of 400.00, OR no. DEMO-55", acted_by=hr)
print("ok", st)
