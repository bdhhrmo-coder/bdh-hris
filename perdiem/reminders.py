"""Daily per diem notices (F5): a reminder N days before the due date to the traveller; once overdue, one
notice to the traveller and their next-level supervisor. HR and the AO see the overdue list on the tracker.
Email waits for GovMail (CLAUDE.md §11)."""

from datetime import timedelta

from django.urls import reverse

from leave.permissions import endorsers_for
from notifications.services import notify

from .models import PerDiemRecord
from .rules import days_before


def run(today):
    sent = 0
    url = reverse("perdiem:mine")
    open_qs = PerDiemRecord.objects.filter(liquidated_on__isnull=True).select_related("trip__employee")
    for rec in open_qs.filter(reminder_sent_on__isnull=True, due_on__gte=today,
                              due_on__lte=today + timedelta(days=days_before())):
        notify(rec.employee, f"Reminder: liquidate your per diem (release ref. {rec.release_ref}) by "
                             f"{rec.due_on:%b %d, %Y}.", url)
        rec.reminder_sent_on = today
        rec.save(update_fields=["reminder_sent_on"])
        sent += 1
    for rec in open_qs.filter(overdue_notice_on__isnull=True, due_on__lt=today):
        emp = rec.employee
        notify(emp, f"Your per diem liquidation (release ref. {rec.release_ref}) was due {rec.due_on:%b %d, %Y}. "
                    f"Please submit it to HR.", url)
        notify([s for s in endorsers_for([emp]) if s.pk != emp.pk],
               f"Per diem liquidation of {emp} was due {rec.due_on:%b %d, %Y} and is not yet recorded.", "")
        rec.overdue_notice_on = today
        rec.save(update_fields=["overdue_notice_on"])
        sent += 1
    return sent
