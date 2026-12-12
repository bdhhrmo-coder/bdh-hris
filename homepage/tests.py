"""Batch 4: homepage, KPI cards and their visibility rules (owner decisions 2026-10-09)."""

from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import RoleAssignment
from cto.models import CTOUsageApplication
from employees.models import Employee
from leave.models import LeaveApplication, LeaveType
from official_requests.models import OfficialRequest
from orgstructure.models import Section

from . import kpis

TODAY = timezone.localdate()


def emp(username, section=None, role=None, status="REGULAR", **ra):
    user = User.objects.create_user(username, password="x")
    e = Employee.objects.create(user=user, employee_id=username.upper(), surname=username.title(), first_name="T",
                                employment_status=status)
    if section:
        e.sections.add(section)
    if role:
        RoleAssignment.objects.create(employee=e, role=role,
                                      section=section if role == RoleAssignment.SUPERVISOR else None, **ra)
    return e


def leave(e, code, status, start=TODAY, end=TODAY):
    return LeaveApplication.objects.create(employee=e, leave_type=LeaveType.objects.get(code=code), start_date=start,
                                           end_date=end, number_of_days=1, status=status)


def cto(e, status, start=TODAY, end=TODAY):
    return CTOUsageApplication.objects.create(employee=e, start_date=start, end_date=end, number_of_days=1,
                                              status=status)


class HomepageTests(TestCase):
    def setUp(self):
        self.lab = Section.objects.get(name="Laboratory Section")
        self.pharm = Section.objects.get(name="Pharmacy Section")
        self.hr = emp("hrp", role=RoleAssignment.HR_PROCESSOR)
        self.ao = emp("aoo", role=RoleAssignment.ADMINISTRATIVE_OFFICER)
        self.sup = emp("labsup", self.lab, RoleAssignment.SUPERVISOR)
        self.staff = emp("labstaff", self.lab)
        self.cosp = emp("labcosp", self.lab, status="COSP")
        self.other = emp("pharmstaff", self.pharm)

    def page(self, who, name="homepage:home"):
        self.client.force_login(who.user)
        return self.client.get(reverse(name))

    def tab(self, who, key):
        """Stage 3b: the role figures load in the person's role tab."""
        self.client.force_login(who.user)
        return self.client.get(reverse("homepage:role_tab", args=[key]))

    def pending_total(self, who):
        return len(self.page(who, "homepage:pending_applications_list").context["rows"])

    # -- absent today ----------------------------------------------------------

    def test_absent_counts_recorded_regular_approved_cosp_and_cto_once_per_person(self):
        leave(self.staff, "VL", "RECORDED")
        cto(self.staff, "APPROVED")  # same person, same day: counted once
        leave(self.cosp, "COSP_LEAVE", "APPROVED")
        cto(self.other, "APPROVED", TODAY - timedelta(days=1), TODAY + timedelta(days=1))
        OfficialRequest.objects.create(employee=self.hr, request_type=OfficialRequest.TRAVEL, purpose="x",
                                       destination="PPC", start_date=TODAY, end_date=TODAY, status="APPROVED")
        leave(self.ao, "VL", "SUBMITTED")   # pending: not absent
        leave(self.sup, "VL", "RECORDED", TODAY + timedelta(days=1), TODAY + timedelta(days=2))  # not today
        rows = kpis.absent_today()
        self.assertEqual(sorted(r["employee"].pk for r in rows), sorted([self.staff.pk, self.cosp.pk, self.other.pk]))
        self.assertEqual(next(r for r in rows if r["employee"] == self.staff)["what"], ["Leave", "CTO"])
        self.assertEqual(len(kpis.pending_leave_cto()), 1)

    def test_pending_becomes_absent_on_next_load(self):
        app = leave(self.staff, "VL", "SUBMITTED")
        self.assertEqual(self.tab(self.ao, "ao_coh").context["absent_count"], 0)
        app.status = "RECORDED"
        app.save()
        self.assertEqual(self.tab(self.ao, "ao_coh").context["absent_count"], 1)
        self.assertEqual(self.tab(self.ao, "ao_coh").context["pending_lc_count"], 0)

    def test_employee_sees_number_only(self):
        leave(self.other, "SL", "RECORDED")
        # Homepage Stage 2 (decision H6): an employee's Home shows no hospital-wide absent figure at all.
        page = self.page(self.staff)
        self.assertNotIn("absent_count", page.context)
        self.assertNotContains(page, reverse("homepage:absent_list"))
        for key in ("ao_coh", "hr_admin", "hr_proc", "supervisor", "sysadmin"):
            self.assertEqual(self.tab(self.staff, key).status_code, 403)
        self.assertEqual(self.tab(self.ao, "ao_coh").context["absent_count"], 1)
        self.assertEqual(self.page(self.staff, "homepage:absent_list").status_code, 403)
        self.assertEqual(self.page(self.staff, "homepage:pending_leave_list").status_code, 403)

    def test_supervisor_sees_own_section_only_and_no_leave_type(self):
        leave(self.staff, "SL", "RECORDED")
        leave(self.other, "SL", "RECORDED")
        page = self.page(self.sup, "homepage:absent_list").content.decode()
        self.assertIn("Labstaff", page)
        self.assertNotIn("Pharmstaff", page)
        self.assertNotIn("Sick Leave", page)
        tab = self.tab(self.sup, "supervisor")
        self.assertEqual(tab.context["absent_count"], 1)
        self.assertEqual(tab.context["other"]["Leave"], 1)  # category only
        self.assertNotIn("Sick Leave", tab.content.decode())

    def test_only_hr_sees_the_specific_leave_type(self):
        leave(self.staff, "SL", "RECORDED")
        self.assertIn("Sick Leave", self.page(self.hr, "homepage:absent_list").content.decode())
        ao_page = self.page(self.ao, "homepage:absent_list").content.decode()
        self.assertIn("Labstaff", ao_page)
        self.assertNotIn("Sick Leave", ao_page)

    # -- other cards ---------------------------------------------------------------

    def test_headcount_excludes_archived_and_inactive(self):
        base = kpis.headcount()
        Employee.objects.filter(pk=self.other.pk).update(archived_at=timezone.now(), is_active=False)
        Employee.objects.filter(pk=self.cosp.pk).update(is_active=False)
        self.assertEqual(kpis.headcount(), base - 2)

    def test_pending_applications_scope(self):
        leave(self.staff, "VL", "SUBMITTED")
        leave(self.other, "VL", "SUBMITTED")
        OfficialRequest.objects.create(employee=self.other, request_type=OfficialRequest.OFFICIAL_TIME, purpose="x",
                                       start_date=TODAY, end_date=TODAY)
        self.assertEqual(self.tab(self.ao, "ao_coh").context["pending_apps_total"], 3)    # AO sees all
        # HR Processor and Supervisor: only requests they handle (owner 2026-11-03, dry-run item 4).
        self.assertEqual(self.pending_total(self.hr), 1)   # only the request waiting for HR
        self.assertEqual(self.tab(self.sup, "supervisor").context["pending_apps_total"], 1)  # the one waiting for them
        self.assertEqual(self.page(self.staff).context["my_pending"], 1)  # own request only (My HR Summary)
        self.assertEqual(self.page(self.cosp).context["my_pending"], 0)
        mine = self.page(self.staff, "homepage:pending_applications_list").content.decode()
        self.assertNotIn("Pharmstaff", mine)

    def test_waiting_for_my_action_uses_the_queues(self):
        leave(self.staff, "VL", "ENDORSED_BY_SUPERVISOR")  # Regular leave at the HR step (2026-11-03)
        waiting = dict((label, n) for label, n, _ in self.page(self.hr).context["waiting"])
        self.assertEqual(waiting.get("Leave"), 1)
        self.assertEqual(self.page(self.staff).context["pending_total"], 0)

    # -- landing, header, watermark -----------------------------------------------------

    def test_everyone_lands_on_home_with_greeting_and_date(self):
        self.client.force_login(self.staff.user)
        page = self.client.get("/", follow=True)
        self.assertEqual(page.request["PATH_INFO"], "/hris/home/")
        self.assertContains(page, "Good ")
        self.assertContains(page, TODAY.strftime("%Y"))

    def test_photo_on_homepage_logo_watermark_on_other_pages(self):
        # Batch 10: the homepage shows its photo, not the logo watermark.
        home = self.page(self.staff).content.decode()
        self.assertIn("home-background", home)
        self.assertIn("homepage-bg", home)
        self.assertNotIn("page-watermark", home)
        # Every other logged-in page shows the faint logo and tagline.
        for name in ("leave:leave_apply", "notifications:notification_list"):
            page = self.page(self.staff, name).content.decode()
            self.assertIn('class="page-watermark"', page)
            self.assertIn("RIGHT CARE, RIGHT HERE", page)
            self.assertNotIn("home-background", page)
        self.client.logout()
        login = self.client.get("/hris/login/").content.decode()
        self.assertNotIn("page-watermark", login)
        self.assertNotIn("home-background", login)

    @override_settings(PAGE_WATERMARK=False)
    def test_one_setting_turns_the_logo_watermark_off(self):
        self.assertNotIn("page-watermark", self.page(self.staff, "leave:leave_apply").content.decode())

    @override_settings(PAGE_WATERMARK_FIXED=True)
    def test_fixed_watermark_setting(self):
        self.assertIn('class="page-watermark is-fixed"', self.page(self.staff, "leave:leave_apply").content.decode())

    @override_settings(HOME_WATERMARK_IMAGE="")
    def test_no_image_set_means_no_watermark(self):
        page = self.page(self.staff)
        self.assertEqual(page.status_code, 200)
        self.assertNotIn("home-background", page.content.decode())

    @override_settings(HOME_WATERMARK_IMAGE="images/does-not-exist.png")
    def test_missing_image_file_means_no_watermark(self):
        self.assertNotIn("home-background", self.page(self.staff).content.decode())


class TestSystemBarTests(TestCase):
    """Owner request 2026-10-27: a red TEST SYSTEM bar only where BDH_HRIS_TEST_SYSTEM=1."""

    def test_bar_only_when_switched_on(self):
        from django.test import override_settings
        page = self.client.get("/hris/login/").content.decode()
        self.assertNotIn("TEST SYSTEM", page)
        with override_settings(TEST_SYSTEM=True):
            page = self.client.get("/hris/login/").content.decode()
        self.assertIn("TEST SYSTEM", page)
        self.assertIn("<title>[TEST]", page)


class ThisMonthListsTests(TestCase):
    """Dry-run item 7 (2026-11-03): Home lists who is on leave and on CTO this month."""

    def test_cto_this_month_is_listed_for_hr_but_not_for_employees(self):
        from datetime import date

        from django.contrib.auth.models import User

        from accounts.models import RoleAssignment
        from cto.models import CTOUsageApplication
        from employees.models import Employee

        def emp(name, role=None):
            u = User.objects.create_user(username=name, password="pw-12345678")
            e = Employee.objects.create(user=u, employee_id=name.upper(), surname=name.title(), first_name="T",
                                        employment_status="REGULAR", date_hired=date(2020, 1, 1))
            if role:
                RoleAssignment.objects.create(employee=e, role=role)
            return e

        hr, staff = emp("hrmonth", RoleAssignment.HR_ADMINISTRATOR), emp("staffmonth")
        today = date.today()
        CTOUsageApplication.objects.create(employee=staff, start_date=today, end_date=today, number_of_days=1,
                                           status=CTOUsageApplication.APPROVED)
        self.client.force_login(hr.user)
        self.assertContains(self.client.get("/hris/home/"), reverse("homepage:role_tab", args=["hr_admin"]))
        r = self.client.get(reverse("homepage:role_tab", args=["hr_admin"]))
        self.assertContains(r, "On CTO this month")
        self.assertContains(r, staff.full_name)
        self.client.force_login(staff.user)
        self.assertNotContains(self.client.get("/hris/home/"), "On CTO this month")
        self.assertEqual(self.client.get(reverse("homepage:role_tab", args=["hr_admin"])).status_code, 403)


class PendingInvolvementTests(TestCase):
    """Owner decision 2026-11-03 (dry-run item 4): HR Administrator, AO and COH
    see every pending request; an HR Processor sees only those waiting for
    them or acted on by them."""

    def setUp(self):
        self.lab = Section.objects.get(name="Laboratory Section")
        self.hrp = emp("pi_hrp", role=RoleAssignment.HR_PROCESSOR)
        self.hra = emp("pi_hra", role=RoleAssignment.HR_ADMINISTRATOR)
        self.staff = emp("pi_staff", self.lab)
        self.staff2 = emp("pi_staff2", self.lab)

    def total(self, who):
        self.client.force_login(who.user)
        return len(self.client.get(reverse("homepage:pending_applications_list")).context["rows"])

    def test_hr_processor_sees_only_what_waits_for_them(self):
        leave(self.staff, "VL", "SUBMITTED")
        leave(self.staff2, "VL", "ENDORSED_BY_SUPERVISOR")
        self.assertEqual(self.total(self.hra), 2)
        self.assertEqual(self.total(self.hrp), 1)

    def test_supervisor_also_sees_pending_requests_of_own_section(self):
        # Owner update 2026-11-03: Supervisors also see pending requests in their unit/section.
        sup = emp("pi_sup", self.lab, RoleAssignment.SUPERVISOR)
        leave(self.staff, "VL", "ENDORSED_BY_SUPERVISOR")   # in the lab, not waiting for the Supervisor
        leave(emp("pi_pharm", Section.objects.get(name="Pharmacy Section")), "VL", "ENDORSED_BY_SUPERVISOR")
        self.assertEqual(self.total(sup), 1)
        self.assertEqual(self.total(self.hrp), 2)  # both wait for HR
