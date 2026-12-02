"""Round 1 issues 2, 8 and 9 (owner 2026-12-02): Performance count bubbles, the shared picker on the pages
that choose an employee, and the My Rating Tasks top strip. Made-up data only."""

from django.urls import reverse

from accounts.models import RoleAssignment as R

from . import raters
from .availability import disable_after_tests as tearDownModule, enable_for_tests as setUpModule  # noqa: F401
from .home import menu_counts
from .test_raters import Base, person


def _bubble(html, label):
    i = html.index(f">{label}<") if f">{label}<" in html else html.index(label)
    tail = html[i:i + 300]
    if '<span class="count">' not in tail.split("</a>")[0]:
        return 0
    return int(tail.split('<span class="count">')[1].split("<")[0])


class BubbleTests(Base):
    def test_counts_match_the_lists(self):
        p = self.period(self.n[0])
        raters.build_assignments(p, self.hra.user)
        own = menu_counts(self.n[0])
        self.assertEqual(own["performance:tasks"], raters.tasks_for(self.n[0]).count())
        self.assertGreaterEqual(own["performance:tasks"], 1)  # the self-assessment
        from . import results

        sup = menu_counts(self.erh)
        self.assertEqual(sup["performance:tasks"], raters.tasks_for(self.erh).count()
                         + len(raters.peers_to_finalize(self.erh)) + len(results.cosp_forms_waiting(self.erh)))
        self.assertIn(p, raters.peers_to_finalize(self.erh))
        self.assertEqual(menu_counts(self.n[3])["performance:incidents"], 0)

    def test_bubble_on_any_page_and_none_for_ictu(self):
        p = self.period(self.n[0])
        raters.build_assignments(p, self.hra.user)
        self.client.force_login(self.n[0].user)
        html = self.client.get(reverse("leave:my_applications")).content.decode()
        self.assertEqual(_bubble(html, "My Rating Tasks"), menu_counts(self.n[0])["performance:tasks"])
        ictu = person("pmictu", R.ICTU_STAFF, status="REGULAR")
        self.assertEqual(menu_counts(ictu), {})

    def test_plain_employee_skips_the_costly_loops(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        with CaptureQueriesContext(connection) as plain:
            menu_counts(self.n[2])
        with CaptureQueriesContext(connection) as sup:
            menu_counts(self.erh)
        self.assertLess(len(plain), len(sup) + 1)
        self.assertLessEqual(len(plain), 12)


class PickerPagesTests(Base):
    def test_pages_carry_the_picker(self):
        self.client.force_login(self.hra.user)
        for url in [reverse("employees:assignments"), reverse("cto:opening_balances"), reverse("cto:separation"),
                    reverse("cto:exception_claim_new"), reverse("attendance:minor_correction_create"),
                    reverse("performance:incidents"), reverse("performance:setup"), reverse("auditlog:audit_log")]:
            html = self.client.get(url).content.decode()
            self.assertIn("data-picker", html, url)

    def test_strip_on_my_rating_tasks(self):
        self.period(self.n[0])
        self.client.force_login(self.n[0].user)
        html = self.client.get(reverse("performance:tasks")).content.decode()
        self.assertIn('aria-label="What I need to do"', html)
        self.assertIn("data-checkgroup", html)
        self.assertIn("Peers proposed", html)
