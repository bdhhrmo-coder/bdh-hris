"""Job Order screens: filing, the duplicate warning, detail actions, queues, menu, counts, audit log, documents,
start date (made-up data only)."""

from datetime import date, timedelta

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import services
from .models import JobOrder as J, PMScheduleLine as L, PriorityTarget as P, SettingChange
from .testutil import Cast, service

_IN_USE = override_settings(JOB_ORDER_START_DATE=None, JOB_ORDER_PILOT_SECTIONS=[])


def setUpModule():
    _IN_USE.enable()


def tearDownModule():
    _IN_USE.disable()


def file_post(cast, who, svc, priority=P.MEDIUM, **extra):
    data = {"office": f"s{who.sections.first().pk}", "category": svc.category, "service_type": svc.pk,
            "priority": priority, "location": "Room 2", "equipment": "", "details": "Made-up: light not working."}
    data.update(extra)
    return data


class FilingTests(TestCase):
    def setUp(self):
        self.c = Cast()
        self.repair = service("Electrical", "REPAIR")

    def login(self, emp):
        self.client.force_login(emp.user)

    def test_form_shows_the_three_section_titles(self):
        self.login(self.c.labstaff)
        r = self.client.get(reverse("joborders:new"))
        self.assertEqual(r.status_code, 200)
        for title in ("Type of Service", "Priority", "Details of Work"):
            self.assertContains(r, title)
        self.assertNotContains(r, "Preventive")  # PM services come from the schedule only

    def test_file_then_duplicate_warning(self):
        c = self.c
        self.login(c.labstaff)
        r = self.client.post(reverse("joborders:new"), file_post(c, c.labstaff, self.repair))
        job = J.objects.get()
        self.assertRedirects(r, reverse("joborders:detail", args=[job.pk]))
        self.assertEqual(job.status, J.FILED)
        r = self.client.post(reverse("joborders:new"), file_post(c, c.labstaff, self.repair))
        self.assertContains(r, "already has an open job order")
        self.assertEqual(J.objects.count(), 1)
        self.client.post(reverse("joborders:new"), file_post(c, c.labstaff, self.repair, continue_anyway="1"))
        self.assertEqual(J.objects.count(), 2)

    def test_due_preview(self):
        self.login(self.c.labstaff)
        r = self.client.get(reverse("joborders:due_preview"), {"service_type": self.repair.pk, "priority": P.MEDIUM})
        self.assertContains(r, "Due")
        later = timezone.localdate().isoformat()
        r = self.client.get(reverse("joborders:due_preview"), {"service_type": self.repair.pk, "priority": P.LOW,
                                                              "requested_due_date": later})
        self.assertContains(r, "choose a higher priority")

    def test_full_route_through_the_screens(self):
        c = self.c
        self.login(c.labstaff)
        self.client.post(reverse("joborders:new"), file_post(c, c.labstaff, self.repair))
        job = J.objects.get()
        act = reverse("joborders:act", args=[job.pk])
        self.login(c.labhead)
        self.assertContains(self.client.get(reverse("joborders:approvals")), job.reference)
        self.client.post(act, {"action": "endorse"})
        self.login(c.ao)
        r = self.client.post(act, {"action": "return", "notes": ""})
        job.refresh_from_db()
        self.assertEqual(job.status, J.ENDORSED)                        # a return needs a remark
        self.client.post(act, {"action": "approve"})
        self.login(c.gsuhead)
        self.assertContains(self.client.get(reverse("joborders:queue")), job.reference)
        self.client.post(act, {"action": "assign", "technician": c.tech.pk})
        self.login(c.tech)
        self.client.post(act, {"action": "start"})
        self.client.post(act, {"action": "done", "notes": "Changed the bulb."})
        self.login(c.labstaff)
        r = self.client.get(reverse("joborders:mine"))
        self.assertContains(r, "Done, waiting: office confirmation")
        self.client.post(act, {"action": "confirm"})
        job.refresh_from_db()
        self.assertEqual(job.status, J.CLOSED)
        r = self.client.get(reverse("joborders:detail", args=[job.pk]))
        self.assertContains(r, "Confirmed and closed")
        self.assertContains(r, "Reopen")

    def test_return_and_resubmit(self):
        c = self.c
        job = services.file_job(c.labstaff, c.labstaff.user, dict(
            section=c.lab, service_type=self.repair, priority=P.LOW, location="Room 3", details="Made-up."))
        services.return_job(job, c.labhead, c.labhead.user, "Say which room.")
        self.login(c.labstaff)
        r = self.client.get(reverse("joborders:detail", args=[job.pk]))
        self.assertContains(r, "Say which room.")
        r = self.client.post(reverse("joborders:edit", args=[job.pk]),
                             file_post(c, c.labstaff, self.repair, location="Room 3B"))
        job.refresh_from_db()
        self.assertEqual((job.status, job.location), (J.FILED, "Room 3B"))
        self.login(c.labhead)
        self.assertEqual(self.client.get(reverse("joborders:edit", args=[job.pk])).status_code, 403)

    def test_outsider_cannot_open(self):
        c = self.c
        job = services.file_job(c.labstaff, c.labstaff.user, dict(
            section=c.lab, service_type=self.repair, priority=P.LOW, location="Room 3", details="Made-up."))
        self.login(c.nurse)
        self.assertEqual(self.client.get(reverse("joborders:detail", args=[job.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("joborders:print", args=[job.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("documents:document_list",
                                                 args=["joborders", "joborder", job.pk])).status_code, 403)


class MenuAndCountTests(TestCase):
    def setUp(self):
        self.c = Cast()

    def test_menu_counts_and_home(self):
        c = self.c
        job = services.file_job(c.labstaff, c.labstaff.user, dict(
            section=c.lab, service_type=service("Electrical", "REPAIR"), priority=P.LOW, location="R",
            details="Made-up."))
        self.client.force_login(c.labhead.user)
        r = self.client.get(reverse("homepage:home"))
        self.assertContains(r, "Job orders to note or approve")
        self.client.force_login(c.tech.user)
        r = self.client.get(reverse("menu_group", args=["services"]))
        self.assertContains(r, "Job Order Queue")
        self.client.force_login(c.labstaff.user)
        r = self.client.get(reverse("menu_group", args=["services"]))
        self.assertNotContains(r, "Job Order Queue")
        self.assertContains(r, "New Job Order")
        services.return_job(job, c.labhead, c.labhead.user, "Made-up remark.")
        r = self.client.get(reverse("homepage:home"))
        self.assertContains(r, "returned to you for correction")

    @override_settings(JOB_ORDER_START_DATE=date(2099, 1, 1))
    def test_not_in_use_before_start(self):
        self.client.force_login(self.c.labstaff.user)
        r = self.client.get(reverse("joborders:new"))
        self.assertContains(r, "not yet in use")
        r = self.client.get(reverse("menu_group", args=["services"]))
        self.assertEqual(r.status_code, 404)
        self.client.force_login(self.c.gsuhead.user)
        self.assertEqual(self.client.get(reverse("joborders:pm")).status_code, 200)  # set up ahead of time
        self.client.force_login(self.c.hradmin.user)
        self.assertEqual(self.client.get(reverse("joborders:settings")).status_code, 200)


class PmSettingsReportTests(TestCase):
    def setUp(self):
        self.c = Cast()

    def test_pm_line_add_approve(self):
        c = self.c
        svc = service("Preventive", "MAINTENANCE")
        self.client.force_login(c.gsuhead.user)
        r = self.client.post(reverse("joborders:pm_new"), {
            "what": "Aircon, laboratory", "location": "Laboratory", "office": f"s{c.lab.pk}",
            "service_type": svc.pk, "frequency": L.QUARTERLY, "next_date": (timezone.localdate()
                                                                          + timedelta(days=30)).isoformat()})
        self.assertRedirects(r, reverse("joborders:pm"))
        line = L.objects.get()
        self.assertEqual(line.status, L.PENDING)
        r = self.client.post(reverse("joborders:pm_act", args=[line.pk]), {"action": "approve"})
        line.refresh_from_db()
        self.assertEqual(line.status, L.PENDING)                        # never the one who made it
        self.client.force_login(c.ao.user)
        self.assertContains(self.client.get(reverse("joborders:approvals")), "Aircon, laboratory")
        self.client.post(reverse("joborders:pm_act", args=[line.pk]), {"action": "approve"})
        line.refresh_from_db()
        self.assertEqual(line.status, L.APPROVED)

    def test_settings_hr_admin_only_and_logged(self):
        c = self.c
        self.client.force_login(c.labhead.user)
        self.assertEqual(self.client.get(reverse("joborders:settings")).status_code, 403)
        self.client.force_login(c.hradmin.user)
        svc = service("Electrical", "REPAIR")
        data = {f"days_{svc.pk}": "4", f"active_{svc.pk}": "on"}
        self.client.post(reverse("joborders:settings"), data)
        svc.refresh_from_db()
        self.assertEqual(svc.target_days, 4)
        self.assertTrue(SettingChange.objects.filter(what__contains="Electrical").exists())
        r = self.client.get(reverse("auditlog:audit_log"), {"module": "Job Order"})
        self.assertEqual(r.status_code, 200)

    def test_report_pages(self):
        c = self.c
        services.file_job(c.labstaff, c.labstaff.user, dict(
            section=c.lab, service_type=service("Electrical", "REPAIR"), priority=P.LOW, location="R",
            details="Made-up."))
        self.client.force_login(c.ao.user)
        r = self.client.get(reverse("joborders:report"))
        self.assertContains(r, "Job Order Report")
        r = self.client.get(reverse("joborders:report"), {"format": "xlsx"})
        self.assertEqual(r.status_code, 200)
        self.client.force_login(c.labstaff.user)
        self.assertEqual(self.client.get(reverse("joborders:report")).status_code, 403)


class DailyJobTests(TestCase):
    def test_jo_daily_creates_pm_job_once(self):
        from io import StringIO

        from django.core.management import call_command

        from . import pm

        c = Cast()
        line = L(what="Generator, made-up", location="Generator house")
        pm.save_line(c.gsuhead, c.gsuhead.user, line, dict(
            what="Generator, made-up", location="Generator house", section=c.gsu, unit=None,
            service_type=service("Preventive", "MAINTENANCE"), frequency=L.MONTHLY, next_date=timezone.localdate()))
        pm.approve_line(c.ao, c.ao.user, line)
        out = StringIO()
        call_command("jo_daily", stdout=out)
        self.assertIn("1 PM job order(s) created", out.getvalue())
        call_command("jo_daily", stdout=StringIO())
        self.assertEqual(J.objects.filter(pm_line=line).count(), 1)
        job = J.objects.get(pm_line=line)
        self.assertEqual(job.status, J.APPROVED)
        with override_settings(JOB_ORDER_START_DATE=date(2099, 1, 1)):
            out = StringIO()
            call_command("jo_daily", stdout=out)
            self.assertIn("not yet in use", out.getvalue())


class TemplateCommentTests(TestCase):
    def test_no_multiline_template_comment(self):
        """{# #} only works on one line; a two-line one shows on the page."""
        import glob

        for path in glob.glob("joborders/templates/joborders/*.html"):
            text = open(path, encoding="utf-8").read()
            self.assertFalse(any("{#" in ln and "#}" not in ln for ln in text.splitlines()), path)
