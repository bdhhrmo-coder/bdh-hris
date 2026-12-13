"""Duty schedule short forms on formkit (Part B #23; key "schedule_forms"): new schedule and shift code post the
same fields and save exactly what the old pages saved. The HR correction box on an approved schedule is left as
it is (no Django form). Made-up data only."""

from django.test import override_settings
from django.urls import reverse

from formkit.testing import same_save

from .models import DutySchedule, ScheduleRow, ShiftCode
from .tests import MONTH, YEAR, Base


class ScheduleFormkitTests(Base):
    def test_new_schedule_saves_what_the_old_page_saved(self):
        self.client.force_login(self.sup.user)
        same_save(self, self.client, reverse("schedules:new"), {"area": f"s{self.lab.pk}", "month": MONTH, "year": YEAR},
                  lambda: {"s": DutySchedule.objects.all(), "rows": ScheduleRow.objects.all()}, "schedule_forms",
                  skip=("schedule", "prepared_by", "*_at"))

    def test_shift_code_saves_what_the_old_page_saved(self):
        self.client.force_login(self.hr2.user)
        same_save(self, self.client, reverse("schedules:shift_code_new"),
                  {"code": "6A-2P", "description": "Morning", "start_time": "06:00", "end_time": "14:00",
                   "paid_hours": "8", "is_duty": "on", "is_active": "on", "sort_order": "5"},
                  lambda: {"c": ShiftCode.objects.filter(code="6A-2P")}, "schedule_forms")

    @override_settings(FORMKIT_FORMS=("schedule_forms",))
    def test_errors_in_the_summary(self):
        self.client.force_login(self.sup.user)
        r = self.client.post(reverse("schedules:new"), {"area": f"s{self.lab.pk}", "month": MONTH, "year": "1999"})
        self.assertContains(r, "correction. Nothing was submitted.")
