"""Batch 6: grouped sidebar menu built from employees/navigation.py."""

from datetime import date

from django.contrib.auth.models import User
from django.test import TestCase
from django.test import override_settings
from django.urls import reverse

from accounts.models import RoleAssignment as R
from employees.models import Employee
from orgstructure.models import Section


def person(username, role=None, status="REGULAR", section=None):
    user = User.objects.create_user(username, password="x")
    e = Employee.objects.create(user=user, employee_id=username.upper(), surname=username.title(), first_name="T",
                                date_hired=date(2024, 1, 1), employment_status=status)
    if role:
        R.objects.create(employee=e, role=role, section=section)
    return e


class MenuTests(TestCase):
    def menu(self, employee, path="/hris/home/"):
        self.client.force_login(employee.user)
        resp = self.client.get(path)
        groups = resp.context["nav_groups"]
        return {g["label"]: [i["label"] for i in g["items"]] for g in groups}, groups

    def test_employee_sees_only_home_and_my_requests(self):
        menu, _ = self.menu(person("navemp"))
        # Before the Performance start date (2026-12-02, Option A) the employee has no Performance items.
        self.assertEqual(list(menu), ["Home", "My Requests", "Duty Schedule", "Activities"])  # Part 1b + Phase 3
        with override_settings(PERFORMANCE_START_DATE=None):
            self.assertEqual(list(self.menu(person("navemp2"))[0]),
                             ["Home", "My Requests", "Duty Schedule", "Activities", "Performance"])
        self.assertEqual(menu["Activities"], ["Activity Calendar"])  # one page: opens it directly
        self.assertNotIn("File for a Group", menu["My Requests"])
        self.assertEqual(menu["Duty Schedule"], ["My Schedule"])

    def test_no_duplicate_links_and_notifications_only_on_bell(self):
        menu, groups = self.menu(person("navhr", R.HR_ADMINISTRATOR))
        urls = [i["url"] for g in groups for i in g["items"]]
        self.assertEqual(len(urls), len(set(urls)))
        self.assertNotIn(reverse("notifications:notification_list"), urls)
        self.assertEqual(list(menu), ["Home", "My Requests", "Approvals", "Duty Schedule", "Activities",
                                      "Performance", "Reports", "Recruitment", "HR Admin"])  # Part 1b + Activities (Phase 3) + Recruitment (§29)
        self.assertEqual(menu["Activities"], ["Activity Calendar", "New Activity", "All Activities"])
        self.assertIn("Activity Venues", menu["HR Admin"])

    def test_ictu_sees_only_the_correction_queue(self):
        menu, _ = self.menu(person("navictu", R.ICTU_STAFF))
        self.assertEqual(menu["Approvals"], ["Attendance Correction"])
        self.assertEqual(menu["Duty Schedule"], ["My Schedule"])

    def test_system_admin_gets_accounts_link_but_no_approvals(self):
        menu, _ = self.menu(person("navsys", R.SYSTEM_ADMINISTRATOR))
        self.assertIn("User Accounts and Roles", menu["HR Admin"])
        self.assertNotIn("Approvals", menu)

    def test_supervisor_has_group_filing_and_schedules(self):
        lab = Section.objects.get(name="Laboratory Section")
        menu, _ = self.menu(person("navsup", R.SUPERVISOR, section=lab))
        self.assertIn("File for a Group", menu["My Requests"])
        self.assertEqual(menu["Duty Schedule"], ["My Schedule", "Duty Schedules", "Approved Exchanges of Duty"])
        self.assertNotIn("HR Admin", menu)

    def test_current_page_marked_and_its_group_open(self):
        _, groups = self.menu(person("navcur"), path=reverse("leave:leave_apply"))
        mine = next(g for g in groups if g["key"] == "mine")
        self.assertTrue(mine["current"])
        self.assertEqual([g["key"] for g in groups if g["current"]], ["mine"])
        self.assertEqual([i["label"] for i in mine["items"] if i["current"]], ["Leave"])

    def test_every_menu_link_opens_for_that_role(self):
        lab = Section.objects.get(name="Laboratory Section")
        for role in (None, R.SUPERVISOR, R.HR_PROCESSOR, R.HR_ADMINISTRATOR, R.ADMINISTRATIVE_OFFICER,
                     R.CHIEF_OF_HOSPITAL, R.ICTU_STAFF, R.SYSTEM_ADMINISTRATOR):
            e = person(f"navall{role or 'emp'}".lower()[:30], role, section=lab if role == R.SUPERVISOR else None)
            _, groups = self.menu(e)
            for g in groups:
                for item in g["items"]:
                    if item["url"].startswith("/admin/"):
                        continue  # Django admin uses its own staff login
                    code = self.client.get(item["url"]).status_code
                    self.assertIn(code, (200, 302), f"{role} {item['label']} -> {code}")
                    if code == 302:
                        self.assertNotIn("login", self.client.get(item["url"])["Location"])


class OtCtoMenuTests(TestCase):
    """Step 6 (2026-11-02): the AO's HR Administration CTO items follow the D3
    fallback; the COH has no CTO in My Requests."""

    CTO_ADMIN = ["CTO Opening Balances", "Exception CTO Claim", "Separation Status and Date"]

    def items(self, employee):
        self.client.force_login(employee.user)
        return [i["label"] for g in self.client.get("/hris/home/").context["nav_groups"] for i in g["items"]]

    def setUp(self):
        self.ao = person("navao", R.ADMINISTRATIVE_OFFICER)

    def test_one_hr_administrator_ao_sees_opening_and_exception(self):
        person("navhra1", R.HR_ADMINISTRATOR)
        items = self.items(self.ao)
        self.assertIn("CTO Opening Balances", items)
        self.assertIn("Exception CTO Claim", items)

    def test_two_hr_administrators_ao_does_not(self):
        person("navhra1", R.HR_ADMINISTRATOR)
        person("navhra2", R.HR_ADMINISTRATOR)
        items = self.items(self.ao)
        self.assertNotIn("CTO Opening Balances", items)
        self.assertNotIn("Exception CTO Claim", items)
        self.assertIn("CTO Opening Balances", self.items(person("navhra3", R.HR_ADMINISTRATOR)))  # HR always

    def test_separation_one_hr_person_ao_sees_it_two_do_not(self):
        person("navproc1", R.HR_PROCESSOR)
        self.assertIn("Separation Status and Date", self.items(self.ao))
        person("navhra1", R.HR_ADMINISTRATOR)  # a second HR person, other role
        self.assertNotIn("Separation Status and Date", self.items(self.ao))

    def test_coh_has_no_cto_entry_or_new_claim_button(self):
        coh = person("navcoh", R.CHIEF_OF_HOSPITAL)
        menu = {g["label"]: [i["label"] for i in g["items"]] for g in
                (self.client.force_login(coh.user) or self.client.get("/hris/home/").context["nav_groups"])}
        self.assertNotIn("CTO", menu["My Requests"])
        self.assertIn("CTO", menu["Approvals"])  # the COH still approves CTO
        self.assertNotContains(self.client.get(reverse("cto:my_cto")), "New CTO claim")
        self.assertIn("CTO", self.items(person("navplain")))  # an ordinary employee keeps it
        self.assertContains(self.client.get(reverse("cto:my_cto")), "New CTO claim")


class DirectUrlStillDeniedTests(TestCase):
    """Hiding a menu item is not the security: the pages still refuse."""

    def test_employee_direct_urls_refused(self):
        e = person("navdirect")
        self.client.force_login(e.user)
        for name in ("dashboard:dashboard_home", "auditlog:audit_log", "dataimport:home", "announcements:manage",
                     "schedules:shift_codes", "employees:employee_list", "schedules:new"):
            self.assertIn(self.client.get(reverse(name)).status_code, (302, 403, 404), name)


class MenuLookTests(TestCase):
    """Part 1b (owner plan 2026-11-29): one sidebar link per group, card pages, quick actions."""

    def login(self, role=R.HR_ADMINISTRATOR, name="looksup"):
        self.client.force_login(person(name, role).user)

    def test_sidebar_has_one_link_per_group_and_one_current(self):
        self.login()
        html = self.client.get(reverse("leave:leave_queue")).content.decode()
        nav = html.split('<nav class="nav-main">')[1].split("</nav>")[0]
        self.assertEqual(nav.count('class="nav-top-link'), 9)  # 7 + Activities (Phase 3) + Recruitment (§29)
        self.assertEqual(nav.count('aria-current="page"'), 1)
        self.assertIn('data-group="approvals"', nav.split('aria-current="page"')[0].rsplit("<a ", 1)[1])
        self.assertNotIn("nav-sub", html)

    def test_home_link_opens_home_and_groups_open_card_pages(self):
        self.login()
        groups = self.client.get("/hris/home/").context["nav_groups"]
        urls = {g["key"]: g["url"] for g in groups}
        self.assertEqual(urls["home"], reverse("homepage:home"))
        self.assertEqual(urls["admin"], reverse("menu_group", args=["admin"]))

    def test_group_with_one_page_opens_it(self):
        self.client.force_login(person("lookictu", R.ICTU_STAFF).user)
        groups = self.client.get("/hris/home/").context["nav_groups"]
        approvals = next(g for g in groups if g["key"] == "approvals")
        self.assertEqual(approvals["url"], reverse("attendance:correction_queue"))

    def test_card_page_lists_only_allowed_pages_with_rows(self):
        self.login()
        page = self.client.get(reverse("menu_group", args=["admin"]))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, ">Records<")
        self.assertContains(page, ">Settings<")
        self.assertContains(page, reverse("employees:holidays"))
        self.assertContains(page, reverse("roles_hr_list"))  # roles only (owner 2026-12-23)
        self.assertNotContains(page, f'href="{reverse("admin:index")}"')  # System Administrator only
        self.assertEqual(page.context["group"]["current"], True)

    def test_card_page_refused_for_a_group_the_person_does_not_have(self):
        self.client.force_login(person("lookemp").user)
        self.assertEqual(self.client.get(reverse("menu_group", args=["admin"])).status_code, 404)
        self.assertEqual(self.client.get(reverse("menu_group", args=["nonsense"])).status_code, 404)

    def test_card_page_needs_login(self):
        self.assertEqual(self.client.get(reverse("menu_group", args=["mine"])).status_code, 302)

    def test_card_counts_match_the_sidebar(self):
        self.login()
        groups = self.client.get("/hris/home/").context["nav_groups"]
        for g in groups:
            self.assertEqual(g["count"], sum(i["count"] for i in g["items"]))

    def test_page_jump_lists_only_visible_pages(self):
        self.client.force_login(person("lookjump").user)
        html = self.client.get("/hris/home/").content.decode()
        self.assertIn('id="nav-jump-list-top"', html)  # moved to the top bar (homepage Stage 1)
        self.assertIn(reverse("leave:my_applications"), html)
        self.assertNotIn(reverse("dashboard:dashboard_home"), html)

    def test_quick_actions_on_home(self):
        self.client.force_login(person("lookquick").user)
        page = self.client.get("/hris/home/")
        self.assertContains(page, 'aria-label="Quick actions"')
        self.assertContains(page, reverse("leave:leave_apply"))
        self.assertContains(page, reverse("menu_group", args=["mine"]))
        self.assertNotContains(page, ">Quick links<")  # the old card is gone (no duplicate list)
        self.assertNotContains(page, reverse("dashboard:dashboard_home"))

    def test_coh_quick_actions_have_no_cto(self):
        self.client.force_login(person("lookcoh", R.CHIEF_OF_HOSPITAL).user)
        # Homepage Stage 2: the File Leave / CTO tile offers Leave only (CTO does not apply to the COH).
        tiles = {q["label"]: q for q in self.client.get("/hris/home/").context["quick_actions"]}
        leave_tile = tiles["File Leave / CTO Request"]
        self.assertEqual(leave_tile["choices"], [])
        self.assertEqual(leave_tile["url"], reverse("leave:leave_apply"))


class PerformanceMenuByRoleTests(TestCase):
    """Round 1 issue 11 (K-06, 2026-12-02): with Performance in use, every role with an employee record sees the
    Performance group; before the start date only HR sees it (for Performance Setup)."""

    ROLES = [None, R.SUPERVISOR, R.HR_PROCESSOR, R.HR_ADMINISTRATOR, R.ADMINISTRATIVE_OFFICER,
             R.CHIEF_OF_HOSPITAL, R.ICTU_STAFF]

    def _groups(self, emp):
        self.client.force_login(emp.user)
        return [g["label"] for g in self.client.get("/hris/home/").context["nav_groups"]]

    def test_every_role_when_in_use(self):
        section = Section.objects.get(name="Laboratory Section")
        with override_settings(PERFORMANCE_START_DATE=None):
            for i, role in enumerate(self.ROLES):
                emp = person(f"k06in{i}", role, section=section if role == R.SUPERVISOR else None)
                self.assertIn("Performance", self._groups(emp), role)

    def test_before_start_only_hr(self):
        section = Section.objects.get(name="Laboratory Section")
        with override_settings(PERFORMANCE_START_DATE=date(2099, 1, 1)):
            for i, role in enumerate(self.ROLES):
                emp = person(f"k06out{i}", role, section=section if role == R.SUPERVISOR else None)
                shown = "Performance" in self._groups(emp)
                self.assertEqual(shown, role in (R.HR_PROCESSOR, R.HR_ADMINISTRATOR), role)

    def test_page_jump_is_a_list_not_a_datalist(self):
        self.client.force_login(person("k12jump").user)
        html = self.client.get("/hris/home/").content.decode()
        self.assertNotIn("<datalist", html)
        self.assertIn('role="combobox"', html)
        self.assertIn('id="nav-pages"', html)
