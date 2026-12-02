"""Performance start date (owner decision 2026-12-02, Option A). Made-up data only."""

from datetime import date, timedelta
from io import StringIO

from django.conf import settings
from django.core.management import call_command
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from .test_raters import Base

FUTURE = timezone.localdate() + timedelta(days=30)


class StartDateTests(Base):
    def test_default_start_is_the_go_live_date(self):
        self.assertEqual(settings.PERFORMANCE_START_DATE, date(2027, 1, 11))

    @override_settings(PERFORMANCE_START_DATE=FUTURE)
    def test_pages_wait_but_setup_stays_open(self):
        self.client.force_login(self.hra.user)
        page = self.client.get(reverse("performance:tasks"))
        self.assertContains(page, "not yet in use")
        self.assertNotContains(self.client.get(reverse("performance:setup")), "not yet in use")
        self.assertNotContains(self.client.get(reverse("performance:deduction_criteria")), "not yet in use")
        self.assertContains(self.client.get(reverse("performance:periods")), "not yet in use")

    @override_settings(PERFORMANCE_START_DATE=FUTURE)
    def test_menu_shows_only_setup(self):
        self.client.force_login(self.hra.user)
        html = self.client.get(reverse("performance:setup")).content.decode()
        self.assertIn(reverse("performance:setup"), html)
        for name in ("tasks", "my_results", "monitoring", "reviews", "report"):
            self.assertNotIn(f'href="{reverse("performance:" + name)}"', html)

    @override_settings(PERFORMANCE_START_DATE=FUTURE)
    def test_daily_jobs_do_nothing(self):
        out = StringIO()
        call_command("pm_finalize", stdout=out)
        call_command("pm_reminders", stdout=out)
        self.assertEqual(out.getvalue().count("not yet in use"), 2)

    @override_settings(PERFORMANCE_START_DATE=None)
    def test_blank_start_means_in_use(self):
        self.client.force_login(self.hra.user)
        self.assertNotContains(self.client.get(reverse("performance:tasks")), "not yet in use")


class SetupTabsTests(Base):
    """Round 1 issue 3 (2026-12-02): Setup's tabs use the shared, styled tab bar."""

    def test_tab_bar(self):
        from django.urls import reverse

        self.client.force_login(self.hra.user)
        html = self.client.get(reverse("performance:setup")).content.decode()
        self.assertIn('<nav class="tab-row" aria-label="Performance Setup">', html)
        tabs = html.split('<nav class="tab-row" aria-label="Performance Setup">')[1].split("</nav>")[0]
        self.assertEqual(tabs.count('aria-current="page"'), 1)
        self.assertEqual(tabs.count('class="tab is-active"'), 1)
