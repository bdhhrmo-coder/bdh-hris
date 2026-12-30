"""Two people acting on one request at the same second (CLAUDE.md §41). The full check over every kind of request is
loadtest/race.py; here: one leave, HR clicks "record" three times together. Needs PostgreSQL, like the real server."""
import threading
from datetime import date, timedelta
from decimal import Decimal
from unittest import skipUnless

from django.contrib.auth.models import User
from django.db import connection
from django.test import Client, RequestFactory, TransactionTestCase

from accounts.models import RoleAssignment as R
from accounts.one_at_a_time import one_at_a_time
from employees.models import Employee
from leave.models import LeaveApplication as LA, LeaveCreditTransaction as TX, LeaveType


class OneAtATimeTests(TransactionTestCase):
    def setUp(self):
        self.vl, _ = LeaveType.objects.get_or_create(code="VL", defaults={"name": "Vacation Leave"})
        LeaveType.objects.filter(pk=self.vl.pk).update(balance_tracking=LeaveType.TRACKING_ACCRUED)
        self.staff, self.hr = (Employee.objects.create(
            user=User.objects.create_user(f"one.{n}"), employee_id=f"ONE-{n}", surname=f"Mock {n}", first_name="Test",
            employment_status="REGULAR", must_change_password=False) for n in ("a", "b"))
        R.objects.create(employee=self.hr, role=R.HR_PROCESSOR)
        TX.objects.create(employee=self.staff, leave_type=self.vl, transaction_type=TX.EARNED, days=Decimal(10),
                          transaction_date=date.today() - timedelta(days=30), created_by=self.hr.user)
        day = date.today() + timedelta(days=10)
        self.leave = LA.objects.create(employee=self.staff, leave_type=self.vl, route=LA.ROUTE_REGULAR, start_date=day,
                                       end_date=day, number_of_days=1, justification="Mock",
                                       status=LA.ENDORSED_BY_SUPERVISOR)

    def test_opening_a_page_never_locks_and_saving_is_all_or_nothing(self):
        seen = []
        view = one_at_a_time(LA)(lambda request, pk: seen.append(connection.in_atomic_block))
        view(RequestFactory().get("/"), self.leave.pk)
        view(RequestFactory().post("/"), self.leave.pk)
        self.assertEqual(seen, [False, True])

    @skipUnless(connection.vendor == "postgresql", "needs PostgreSQL")
    def test_three_clicks_together_take_the_days_once(self):
        gate = threading.Barrier(3)
        clients = [Client(raise_request_exception=False) for _ in range(3)]
        [c.force_login(self.hr.user) for c in clients]

        def click(c):
            gate.wait()
            c.post(f"/leave/{self.leave.pk}/action/", {"action": "record"})
            connection.close()

        threads = [threading.Thread(target=click, args=(c,)) for c in clients]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(TX.objects.filter(leave_application=self.leave, transaction_type=TX.USED).count(), 1)
        self.assertEqual(self.leave.actions.count(), 1)
        self.leave.refresh_from_db()
        self.assertEqual(self.leave.status, LA.PROCESSED_BY_HR)
