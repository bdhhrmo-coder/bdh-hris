"""Round 1 (owner 2026-12-02): Decision 10A, supervisors never peers; Decision 5A, a bell notice when peers
are ready to pick. Made-up data only."""

from datetime import timedelta

from django.core.exceptions import ValidationError
from django.urls import reverse

from notifications.models import Notification

from . import raters
from .availability import disable_after_tests as tearDownModule, enable_for_tests as setUpModule  # noqa: F401
from .models import RaterAssignment as A
from .test_raters import TODAY, Base


class SupervisorsNotPeersTests(Base):
    def test_candidates_leave_out_unit_head_and_chief_nurse(self):
        cands = set(raters.peer_candidates(self.n[0]))
        self.assertNotIn(self.erh, cands)
        self.assertNotIn(self.cn, cands)
        self.assertNotIn(self.n[0], cands)
        self.assertIn(self.n[1], cands)

    def test_server_refuses_a_supervisor(self):
        p = self.period(self.n[0])
        with self.assertRaisesMessage(ValidationError, "supervises this employee"):
            raters.propose_peers(self.n[0], p, [self.n[1], self.cn])
        with self.assertRaisesMessage(ValidationError, "supervises this employee"):
            raters.finalize_peers(self.erh, self.erh.user, p, [self.n[1], self.n[2], self.cn])

    def test_pool_suggestions_leave_out_supervisors(self):
        p = self.period(self.n[0])
        names = raters.pool_candidates(p, limit=50)
        self.assertNotIn(self.cn, names)
        self.assertNotIn(self.erh, names)

    def test_tasks_page_lists_no_supervisor(self):
        self.period(self.n[0])
        self.client.force_login(self.n[0].user)
        page = self.client.get(reverse("performance:tasks")).content.decode()
        self.assertIn(self.n[1].full_name, page)
        self.assertNotIn(self.cn.full_name, page)


class PeersReadyNoticeTests(Base):
    def _notices(self):
        return Notification.objects.filter(recipient=self.erh, message__startswith="Peers to pick")

    def test_notice_on_proposals_once(self):
        p = self.period(self.n[0])
        raters.propose_peers(self.n[0], p, self.n[1:3])
        raters.propose_peers(self.n[0], p, self.n[1:4])
        self.assertEqual(self._notices().count(), 1)
        self.assertIn(self.n[0].full_name, self._notices().first().message)

    def test_notice_after_five_working_days_without_proposals(self):
        p = self.period(self.n[0])
        self.assertEqual(raters.peers_ready_reminders(TODAY), 0)
        later = TODAY + timedelta(days=10)
        self.assertGreaterEqual(raters.peers_ready_reminders(later), 1)
        self.assertEqual(self._notices().count(), 1)
        raters.peers_ready_reminders(later)
        self.assertEqual(self._notices().count(), 1)  # never twice
        self.assertTrue(p.events.filter(action="peers_ready_notice").exists())

    def test_no_notice_when_proposals_exist_or_peers_complete(self):
        p = self.period(self.n[0])
        A.objects.filter(period=p).delete()
        raters.propose_peers(self.n[0], p, self.n[1:3])
        Notification.objects.all().delete()
        self.assertEqual(raters.peers_ready_reminders(TODAY + timedelta(days=10)), 0)
