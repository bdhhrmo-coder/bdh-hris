"""Recruitment Phase 4 part 1 (CLAUDE.md §29C): panel, F14 conflict of interest, F04 shortlist and schedule,
encoded paper F05 ratings. Made-up data only."""

from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from auditlog.aggregation import audit_rows

from . import applications as AP
from . import assessment as AS
from . import screening as SC
from .models import PanelRating as PR, VacancyPosting as VP
from .test_phase2 import PERSON, approved_notice
from .test_phase3 import ALL_YES, complete
from .tests import RCast

OTHER = dict(PERSON, surname="Cruz", first_name="Ben", email="ben.sample@example.com", mobile="0917 000 0002")
TODAY = timezone.localdate().isoformat()


def qualified(c, p, person):
    app = AP.receive(c.hrp, c.hrp.user, p, timezone.localdate(), "EMAIL", applicant_data=person)
    app = complete(c, app)
    SC.save(c.sec, c.sec.user, app, dict(ALL_YES, result="QUALIFIED"))
    return app


SEVEN = {f"c{i}": "4" for i in range(1, 8)}


class AssessmentTests(TestCase):
    def setUp(self):
        self.c = RCast()
        self.p = approved_notice(self.c)
        self.a1 = qualified(self.c, self.p, PERSON)
        self.a2 = qualified(self.c, self.p, OTHER)

    def panel(self):
        c, p = self.c, self.p
        chair = AS.add_member(c.hrp, c.hrp.user, p, {"employee": c.ao.pk, "role": "CHAIR"})
        outsider = AS.add_member(c.hrp, c.hrp.user, p, {"name": "Made-up Outside Member", "role": "MEMBER"})
        return chair, outsider

    def test_context_sets_criteria_and_locks_after_ratings(self):
        c, p = self.c, self.p
        self.assertEqual(AS.criteria_for(p), [])
        AS.set_type(c.hrp, c.hrp.user, p, VP.TYPE_EXECUTIVE)
        self.assertEqual(len(AS.criteria_for(p)), 11)
        AS.set_type(c.hrp, c.hrp.user, p, VP.TYPE_COSP)
        self.assertEqual(len(AS.criteria_for(p)), 7)
        chair, _ = self.panel()
        AS.declare(c.hrp, c.hrp.user, chair, {"declared_on": TODAY, "has_relationship": "0"})
        AS.encode(c.sec, c.sec.user, self.a1, chair, SEVEN)
        with self.assertRaises(ValidationError):
            AS.set_type(c.hrp, c.hrp.user, p, VP.TYPE_ORIGINAL)

    def test_applicant_cannot_sit_on_panel_and_no_duplicates(self):
        c, p = self.c, self.p
        AP.receive(c.hrp, c.hrp.user, p, timezone.localdate(), "IN_PERSON",
                   applicant_data=dict(PERSON, surname="Staff", first_name="Lab", email="lab.sample@example.com", mobile="0917 000 0003",
                                       employee=c.labstaff))
        with self.assertRaises(ValidationError):
            AS.add_member(c.hrp, c.hrp.user, p, {"employee": c.labstaff.pk, "role": "MEMBER"})
        AS.add_member(c.hrp, c.hrp.user, p, {"employee": c.ao.pk, "role": "CHAIR"})
        with self.assertRaises(ValidationError):
            AS.add_member(c.hrp, c.hrp.user, p, {"employee": c.ao.pk, "role": "MEMBER"})

    def test_rating_rules(self):
        c, p = self.c, self.p
        AS.set_type(c.hrp, c.hrp.user, p, VP.TYPE_ORIGINAL)
        chair, outsider = self.panel()
        with self.assertRaises(ValidationError):  # F14 not yet recorded
            AS.encode(c.hrp, c.hrp.user, self.a1, outsider, SEVEN)
        with self.assertRaises(ValidationError):  # the AO cannot record their own F14
            AS.declare(c.ao, c.ao.user, chair, {"declared_on": TODAY, "has_relationship": "0"})
        AS.declare(c.hrp, c.hrp.user, chair, {"declared_on": TODAY, "has_relationship": "0"})
        AS.declare(c.hrp, c.hrp.user, outsider, {"declared_on": TODAY, "has_relationship": "1",
                                                 "rec_app": [str(self.a2.pk)], "rec_nature": ["Cousin"],
                                                 "rec_degree": ["4th"]})
        with self.assertRaises(ValidationError):  # recused
            AS.encode(c.hrp, c.hrp.user, self.a2, outsider, SEVEN)
        with self.assertRaises(ValidationError):  # a score missing
            AS.encode(c.hrp, c.hrp.user, self.a1, outsider, dict(SEVEN, c7=""))
        r1 = AS.encode(c.hrp, c.hrp.user, self.a1, outsider, dict(SEVEN, c7="5"))
        self.assertEqual(r1.raw, Decimal(29) / Decimal(7))  # full precision, not rounded
        self.assertEqual(AS.fmt(r1.raw), "4.14")
        with self.assertRaises(ValidationError):  # already encoded
            AS.encode(c.sec, c.sec.user, self.a1, outsider, SEVEN)
        AS.encode(c.hrp, c.hrp.user, self.a1, chair, SEVEN)
        raters, rows = AS.board(p)
        row = [x for x in rows if x["app"].pk == self.a1.pk][0]
        self.assertEqual(row["n"], 2)
        self.assertEqual(row["avg"], (Decimal(29) / 7 + Decimal(4)) / 2)
        other = [x for x in rows if x["app"].pk == self.a2.pk][0]
        self.assertEqual([x["state"] for x in other["cells"]], ["open", "recused"])

    def test_correction_needs_reason_and_another_person(self):
        c, p = self.c, self.p
        AS.set_type(c.hrp, c.hrp.user, p, VP.TYPE_ORIGINAL)
        _, outsider = self.panel()
        AS.declare(c.hrp, c.hrp.user, outsider, {"declared_on": TODAY, "has_relationship": "0"})
        r = AS.encode(c.hrp, c.hrp.user, self.a1, outsider, SEVEN)
        with self.assertRaises(ValidationError):  # same encoder
            AS.correct(c.hrp, c.hrp.user, r, dict(SEVEN, c1="5", reason="Typo"))
        with self.assertRaises(ValidationError):  # no reason
            AS.correct(c.sec, c.sec.user, r, dict(SEVEN, c1="5"))
        r = AS.correct(c.sec, c.sec.user, r, dict(SEVEN, c1="5", reason="Criterion 1 misread"))
        self.assertEqual(r.scores[0], 5)
        log = self.a1.actions.get(action="rate_correct")
        self.assertIn("4.00 -> 4.14", log.notes)
        with self.assertRaises(ValidationError):  # screening is fixed now
            SC.save(c.sec, c.sec.user, self.a1, dict(ALL_YES, result="QUALIFIED"))
        self.assertTrue(any(x["action"] == "Application: Panel rating corrected (F05)" for x in audit_rows()))

    def test_member_with_ratings_stays_and_late_recusal_refused(self):
        c, p = self.c, self.p
        AS.set_type(c.hrp, c.hrp.user, p, VP.TYPE_ORIGINAL)
        _, outsider = self.panel()
        AS.declare(c.hrp, c.hrp.user, outsider, {"declared_on": TODAY, "has_relationship": "0"})
        AS.encode(c.hrp, c.hrp.user, self.a1, outsider, SEVEN)
        with self.assertRaises(ValidationError):
            AS.remove_member(c.hrp, c.hrp.user, outsider)
        with self.assertRaises(ValidationError):
            AS.declare(c.hrp, c.hrp.user, outsider, {"declared_on": TODAY, "has_relationship": "1",
                                                     "rec_app": [str(self.a1.pk)], "rec_nature": ["Friend"],
                                                     "rec_degree": [""]})

    def test_schedule_only_for_shortlist(self):
        c, p = self.c, self.p
        AS.schedule(c.hrp, c.hrp.user, self.a1, {"on": TODAY, "start": "09:00", "end": "09:30", "venue": "Room 1"})
        self.assertEqual(self.a1.interview.venue, "Room 1")
        with self.assertRaises(ValidationError):  # end before start
            AS.schedule(c.hrp, c.hrp.user, self.a1, {"on": TODAY, "start": "10:00", "end": "09:00", "venue": "R"})
        other = AP.receive(c.hrp, c.hrp.user, p, timezone.localdate(), "EMAIL",
                           applicant_data=dict(PERSON, surname="Lim", first_name="Cy", email="cy.sample@example.com",
                                                           mobile="0917 000 0004"))
        with self.assertRaises(ValidationError):  # not screened Qualified
            AS.schedule(c.hrp, c.hrp.user, other, {"on": TODAY, "start": "09:00", "venue": "Room 1"})

    def test_pages(self):
        c, p = self.c, self.p
        AS.set_type(c.hrp, c.hrp.user, p, VP.TYPE_ORIGINAL)
        _, outsider = self.panel()
        AS.declare(c.hrp, c.hrp.user, outsider, {"declared_on": TODAY, "has_relationship": "0"})
        self.client.force_login(c.sec.user)
        self.assertContains(self.client.get(reverse("recruitment:assessment", args=[p.pk])), "Made-up Outside Member")
        url = reverse("recruitment:rate", args=[self.a1.pk, outsider.pk])
        self.assertContains(self.client.get(url), "Communication and Clarity of Expression")
        resp = self.client.post(url, dict(SEVEN))
        self.assertRedirects(resp, reverse("recruitment:assessment", args=[p.pk]))
        self.assertTrue(PR.objects.filter(application=self.a1, member=outsider).exists())
        self.assertContains(self.client.get(reverse("recruitment:shortlist_print", args=[p.pk])), "APPLICANT SHORTLIST")
        self.client.force_login(c.ao.user)  # views, cannot encode
        self.assertEqual(self.client.get(reverse("recruitment:assessment", args=[p.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("recruitment:rate", args=[self.a2.pk, outsider.pk])).status_code, 403)
        self.client.force_login(c.labhead.user)
        self.assertEqual(self.client.get(reverse("recruitment:assessment", args=[p.pk])).status_code, 403)
