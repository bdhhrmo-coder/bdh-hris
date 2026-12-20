"""License and Certificate Register (D7, 2026-12-13). Made-up data only."""

from datetime import timedelta

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import RoleAssignment as R
from auditlog.aggregation import audit_rows
from joborders.testutil import Cast
from notifications.models import Notification

from . import reminders, rules as L
from .models import Credential, CredentialType, RegisterChange


class LCast(Cast):
    def __init__(self):
        super().__init__()
        self.hrp = self.emp("lhrp", role=R.HR_PROCESSOR)
        self.nurse.position = "Nurse I"
        self.nurse.save()
        self.unithead.position = "Nurse II"
        self.unithead.save()
        self.prc = L.save_type(self.hradmin, self.hradmin.user, None, "PRC License (Nurse)",
                               CredentialType.LICENSE, "PRC",
                               [self.nurse.position_ref_id, self.unithead.position_ref_id])
        self.bls = L.save_type(self.hradmin, self.hradmin.user, None, "BLS", CredentialType.CERTIFICATE, "", [])


class RegisterTests(TestCase):
    def setUp(self):
        self.c = LCast()
        self.today = timezone.localdate()

    def add(self, emp, t, days, who=None):
        who = who or self.c.hrp
        return L.add_line(who, who.user, emp, t, "0001", None,
                          None if days is None else self.today + timedelta(days=days))

    def test_status(self):
        c = self.c
        self.assertEqual(L.status(self.add(c.nurse, c.prc, -1)), L.EXPIRED)
        self.assertEqual(L.status(self.add(c.nurse, c.bls, 0)), L.EXPIRING)
        self.assertEqual(L.status(self.add(c.labstaff, c.bls, 91)), L.VALID)
        self.assertEqual(L.status(self.add(c.labhead, c.bls, None)), L.NO_EXPIRY)

    def test_renewal_is_the_current_line(self):
        c = self.c
        self.add(c.nurse, c.prc, -10)
        new = self.add(c.nurse, c.prc, 1000)
        self.assertEqual(L.current_lines(L.live().filter(employee=c.nurse)), [new])

    def test_missing_lists_needed_positions_only(self):
        c = self.c
        self.add(c.nurse, c.prc, -5)  # lapsed
        miss = {(e.pk, why[:7]) for e, t, why in L.missing(type(c.nurse).objects.all()) if t == c.prc}
        self.assertIn((c.nurse.pk, "Expired"), miss)
        self.assertIn((c.unithead.pk, "None on"), miss)
        self.assertNotIn(c.labstaff.pk, {p for p, _ in miss})
        self.add(c.unithead, c.prc, 300)
        miss = {e.pk for e, t, why in L.missing(type(c.nurse).objects.all()) if t == c.prc}
        self.assertNotIn(c.unithead.pk, miss)

    def test_who_enters(self):
        c = self.c
        with self.assertRaises(ValidationError):
            self.add(c.hrp, c.bls, 10, who=c.hrp)  # own record
        with self.assertRaises(ValidationError):
            self.add(c.nurse, c.bls, 10, who=c.cn)  # not HR
        with self.assertRaises(ValidationError):
            L.save_type(c.hrp, c.hrp.user, None, "ACLS", CredentialType.CERTIFICATE, "", [])  # not HR Admin
        line = self.add(c.nurse, c.bls, 10)
        with self.assertRaises(ValidationError):
            L.void_line(c.hrp, c.hrp.user, line, "  ")
        L.void_line(c.hradmin, c.hradmin.user, line, "Wrong number")
        self.assertFalse(L.live().filter(pk=line.pk).exists())

    def test_dates_checked(self):
        c = self.c
        with self.assertRaises(ValidationError):
            L.add_line(c.hrp, c.hrp.user, c.nurse, c.bls, "", self.today, self.today - timedelta(days=1))

    def test_visibility(self):
        c = self.c
        self.add(c.nurse, c.prc, 100)
        self.add(c.labstaff, c.bls, 100)
        def names(who):
            self.client.force_login(who.user)
            r = self.client.get(reverse("licenses:register"))
            self.assertEqual(r.status_code, 200)
            return {x["c"].employee_id for x in r.context["rows"]}
        self.assertEqual(names(c.ao), {c.nurse.pk, c.labstaff.pk})
        self.assertEqual(names(c.unithead), {c.nurse.pk})  # ER unit head: own unit only
        self.assertEqual(names(c.labhead), {c.labstaff.pk})
        self.assertEqual(names(c.labstaff), {c.labstaff.pk})
        self.client.force_login(c.labstaff.user)
        r = self.client.post(reverse("licenses:register"), {"employee": c.nurse.pk, "ctype": c.bls.pk})
        self.assertEqual(Credential.objects.filter(employee=c.nurse, ctype=c.bls).count(), 0)

    def test_excel(self):
        c = self.c
        self.add(c.nurse, c.prc, 20)
        self.client.force_login(c.hradmin.user)
        r = self.client.get(reverse("licenses:register") + "?format=xlsx")
        self.assertEqual(r.status_code, 200)
        self.assertIn("spreadsheet", r["Content-Type"])

    def test_reminders_once_per_point(self):
        c = self.c
        self.add(c.nurse, c.prc, 45)
        self.assertEqual(reminders.run(), 1)
        self.assertEqual(reminders.run(), 0)
        self.assertTrue(Notification.objects.filter(recipient=c.nurse).exists())
        self.assertTrue(Notification.objects.filter(recipient=c.hradmin).exists())
        self.assertEqual(reminders.run(self.today + timedelta(days=20)), 1)  # 25 days left: the 30-day point
        self.assertEqual(reminders.run(self.today + timedelta(days=46)), 1)  # lapsed
        self.assertEqual(reminders.run(self.today + timedelta(days=47)), 0)

    def test_audit_log(self):
        c = self.c
        line = self.add(c.nurse, c.prc, 20)
        L.void_line(c.hrp, c.hrp.user, line, "Typo")
        acts = {r["action"] for r in audit_rows(module="Licenses")}
        self.assertEqual(acts, {"Line added", "Line voided", "Type changed"})
        self.assertTrue(RegisterChange.objects.exists())

    def test_menu(self):
        self.client.force_login(self.c.labstaff.user)
        self.assertContains(self.client.get(reverse("homepage:home")), reverse("licenses:register"))


class SeedTypesTests(TestCase):
    def test_owner_types_loaded_with_matching_positions(self):
        from licenses.models import CredentialType

        prc = CredentialType.objects.get(name="PRC Certificate of Registration (Professional ID)")
        titles = set(prc.positions.values_list("title", flat=True))
        self.assertIn("Nurse I", titles)
        self.assertIn("Midwife II", titles)
        self.assertIn("Pharmacist I", titles)
        self.assertNotIn("Nursing Aide I", titles)
        self.assertNotIn("Nursing Attendant I", titles)
        self.assertTrue(CredentialType.objects.filter(name="Professional Driver's License").exists())
