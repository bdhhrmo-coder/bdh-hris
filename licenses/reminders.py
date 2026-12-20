"""Daily reminders (management command license_reminders): the employee and the HR Administrators are told
REMINDER_DAYS before 'valid until', once per line and point, and on the day after it lapses (point 0)."""

from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from accounts.models import RoleAssignment as R
from leave.permissions import employees_with_role
from notifications.services import notify

from .models import ReminderSent
from .rules import current_lines, live


def run(today=None):
    today = today or timezone.localdate()
    points = sorted(set(settings.LICENSE_RULES["REMINDER_DAYS"]), reverse=True)
    hr = list(employees_with_role(R.HR_ADMINISTRATOR))
    url = reverse("licenses:register")
    sent = 0
    lines = current_lines(live().filter(expires_on__isnull=False, employee__is_active=True,
                                        employee__archived_at__isnull=True, ctype__is_active=True)
                          .select_related("employee", "ctype"))
    for c in lines:
        days = (c.expires_on - today).days
        point = None
        if days < 0:
            point = 0
        else:
            due = [p for p in points if days <= p]
            point = min(due) if due else None
        if point is None or ReminderSent.objects.filter(credential=c, days_before=point).exists():
            continue
        try:
            with transaction.atomic():
                ReminderSent.objects.create(credential=c, days_before=point, sent_on=today)
        except IntegrityError:
            continue
        when = f"{c.expires_on:%b %d, %Y}"
        if point == 0:
            own = f"Your {c.ctype} lapsed on {when}. Please renew it and give HR a copy."
            others = f"{c.employee.full_name}'s {c.ctype} lapsed on {when}."
        else:
            own = f"Your {c.ctype} is valid until {when}. Please renew it and give HR a copy."
            others = f"{c.employee.full_name}'s {c.ctype} is valid until {when}."
        notify(c.employee, own, url)
        notify([h for h in hr if h.pk != c.employee_id], others, url)
        sent += 1
    return sent
