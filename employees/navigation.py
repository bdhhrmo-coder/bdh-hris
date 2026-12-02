"""
The sidebar menu, in ONE place (Batch 6, owner decisions 2026-10-13).

base.html only draws what `sidebar_menu()` returns. To add, move or rename a
menu item, edit MENU below. Each item names the existing permission flag that
decides whether the person SEES it; every page still checks permission on
the server - hiding a link is never the security.

Groups (in this order; a group is shown only if the person has an item in it):
  Home | My Requests | Performance | Approvals | Workforce | Reports | HR Records | HR Settings

Notifications are reached from the bell in the header (no duplicate menu
item). "File for a Group" stays under My Requests (owner decision, Batch 2).
"""

from django.urls import reverse

from accounts.models import RoleAssignment
from auditlog.permissions import can_view_audit_log
from dashboard.permissions import can_view_dashboard

from accounts.oic import can_designate_oic
from accounts.oic_hr import can_hr_designate_oic
from cto.claims import can_file_exception
from cto.opening import can_enter_opening
from cto.permissions import is_cto_eligible
from leave.permissions import employees_with_role
from cto.separation import can_set_separation

from .context_processors import nav_links
from .permissions import can_review_profile_requests, get_acting_employee

# (group key, group label, group icon, [ (label, url name, icon, flag) ])
# flag: "all", or a key of the flags dict built in _flags().
MENU = [
    ("home", "Home", "house", [
        ("Home", "homepage:home", "house", "all"),
        ("Announcements", "announcements:list", "megaphone", "all"),
    ]),
    ("mine", "My Requests", "folder-open", [
        ("Leave", "leave:my_applications", "file-text", "all"),
        ("CTO", "cto:my_cto", "clock-3", "cto_eligible"),
        ("Exchange of Duty", "exchange:my_exchanges", "repeat", "all"),
        ("Attendance", "attendance:my_attendance", "fingerprint", "all"),
        ("Official Business / Errand / OT", "official_requests:my_requests", "briefcase", "all"),
        ("Out-on-Pass", "outonpass:mine", "door-open", "oop_mine"),
        ("File for a Group", "official_requests:batch_file", "users-round", "can_file_batch"),
        ("My Schedule", "schedules:mine", "calendar-days", "all"),
        ("My Profile", "employees:my_profile_edit_request", "user-round", "has_employee"),
    ]),
    ("performance", "Performance", "award", [
        ("My Rating Tasks", "performance:tasks", "clipboard-check", "pm_mine"),
        ("My Performance Results", "performance:my_results", "chart-column", "pm_mine"),
        ("Development Plans", "performance:plans", "file-text", "pm_mine"),
        ("Performance Incidents", "performance:incidents", "shield-check", "pm_mine"),
        ("Performance Monitoring", "performance:monitoring", "chart-column", "pm_hr"),
        ("Performance Setup", "performance:setup", "settings", "is_hr"),
    ]),
    ("approvals", "Approvals", "inbox", [
        ("Leave", "leave:leave_queue", "file-text", "approver"),
        ("CTO", "cto:cto_queue", "clock-3", "approver"),
        ("Exchange of Duty", "exchange:exchange_queue", "repeat", "approver"),
        ("Attendance Correction", "attendance:correction_queue", "fingerprint", "correction_validator"),
        ("Official Business / Errand / OT", "official_requests:request_queue", "briefcase", "approver"),
        ("Out-on-Pass", "outonpass:queue", "door-open", "oop_approver"),
        ("Performance Reviews and Contests", "performance:reviews", "award", "pm_reviewer"),
        ("Profile Changes", "employees:profile_edit_request_queue", "clipboard-check", "can_review_profile_requests"),
        ("Officer-in-Charge (OIC)", "oic_home", "calendar-clock", "can_designate_oic"),
        ("CTO Year-end Carry-over", "cto:carry_over", "calendar-days", "approver"),
    ]),
    ("workforce", "Workforce", "users", [
        ("Employees", "employees:employee_list", "user-round", "can_list_employees"),
        ("Duty Schedules", "schedules:list", "calendar-range", "can_view_schedules"),
        ("Approved Exchanges of Duty", "exchange:approved_exchanges", "repeat", "can_view_schedules"),
        ("Gate: Out-on-Pass", "outonpass:gate", "door-open", "oop_gate"),
    ]),
    ("reports", "Reports", "chart-column", [
        ("Dashboard", "dashboard:dashboard_home", "chart-column", "can_view_dashboard"),
        ("Out-on-Pass Monthly Report", "outonpass:report", "door-open", "oop_report"),
        ("Performance Report", "performance:report", "award", "pm_report"),
        ("Audit Log", "auditlog:audit_log", "shield-check", "can_view_audit_log"),
    ]),
    # HR Administration split in two (menu plan approved 2026-11-25, Option B); item names unchanged.
    ("hr_records", "HR Records", "folder-open", [
        ("Data Import", "dataimport:home", "upload", "can_import_data"),
        ("Assignment History", "employees:assignments", "user-round", "is_hr"),
        ("Import Biometric Attendance", "attendance:biometric_import", "fingerprint", "is_hr"),
        ("Minor Attendance Correction", "attendance:minor_correction_create", "clipboard-check", "is_hr"),
        ("CTO Opening Balances", "cto:opening_balances", "clock-3", "can_enter_opening"),
        ("Exception CTO Claim", "cto:exception_claim_new", "clock-3", "can_file_exception"),
        ("CTO Separation Status", "cto:separation", "user-round", "can_set_separation"),
    ]),
    ("admin", "HR Settings", "settings", [
        ("OIC for an Approver", "oic_hr_home", "calendar-clock", "can_hr_designate_oic"),
        ("Manage Announcements", "announcements:manage", "megaphone", "can_manage_announcements"),
        ("Out-on-Pass Setup", "outonpass:setup", "door-open", "is_hr_admin"),
        ("Shift Codes", "schedules:shift_codes", "list", "can_manage_announcements"),
        ("Schedule Cut-off Dates", "schedules:cutoff_dates", "calendar-clock", "is_hr"),
        ("Holidays", "employees:holidays", "calendar-days", "is_hr_admin"),
        ("Positions and Exchange Groups", "exchange:positions", "repeat", "is_hr_admin"),
        ("Exchange of Duty Rules", "exchange:rules", "repeat", "is_hr_admin"),
        ("User Accounts and Roles", "admin:index", "user-cog", "is_system_admin"),
    ]),
]

# Pages that light up another item (tabs of one page): Performance Setup.
ALSO_CURRENT = {"performance:setup": ["performance:periods", "performance:deduction_criteria"]}

# Queue url name -> label used by homepage.kpis.waiting_for_me (for the counts).
QUEUE_COUNT_URLS = {"leave:leave_queue", "cto:cto_queue", "exchange:exchange_queue",
                    "attendance:correction_queue", "official_requests:request_queue",
                    "outonpass:queue", "performance:reviews"}


def _flags(request, acting):
    f = dict(nav_links(request))
    f["can_view_dashboard"] = can_view_dashboard(acting)
    f["can_view_audit_log"] = can_view_audit_log(acting)
    f["approver"] = f.get("has_approval_role", False)
    f["correction_validator"] = f.get("has_approval_role", False) or f.get("is_ictu_staff", False)
    f["is_system_admin"] = acting is not None and acting.has_role(RoleAssignment.SYSTEM_ADMINISTRATOR)
    # Batch 7: pages that had no menu link before.
    f["has_employee"] = acting is not None
    f["is_hr"] = acting is not None and (acting.has_role(RoleAssignment.HR_PROCESSOR)
                                         or acting.has_role(RoleAssignment.HR_ADMINISTRATOR))
    f["can_review_profile_requests"] = can_review_profile_requests(acting)
    f["can_designate_oic"] = can_designate_oic(acting)
    f["can_hr_designate_oic"] = can_hr_designate_oic(acting)
    # OT/CTO pages (2026-11-02): the pages' own checks, but the AO sees them
    # only while the D3 fallback can apply (at most one other HR holder).
    hr_admin = [RoleAssignment.HR_ADMINISTRATOR]
    hr_any = [RoleAssignment.HR_PROCESSOR, RoleAssignment.HR_ADMINISTRATOR]
    f["can_enter_opening"] = can_enter_opening(acting) and _hr_or_ao_fallback(acting, hr_admin)
    f["can_file_exception"] = can_file_exception(acting) and _hr_or_ao_fallback(acting, hr_admin)
    f["can_set_separation"] = can_set_separation(acting) and _hr_or_ao_fallback(acting, hr_any)
    # CTO does not apply to the COH (Dec 16, 2025 policy; main hides the homepage CTO card too).
    f["cto_eligible"] = acting is None or is_cto_eligible(acting)
    from outonpass.gate import can_view_gate
    f["can_view_gate"] = can_view_gate(acting)
    from outonpass.views import _can_view_report
    f["can_view_oop_report"] = _can_view_report(acting)
    f["is_hr_admin"] = acting is not None and acting.has_role(RoleAssignment.HR_ADMINISTRATOR)
    # Out-on-Pass items wait for the start date (outonpass/availability.py); Setup does not.
    from outonpass.availability import in_use as oop_in_use
    oop = oop_in_use()
    f["oop_mine"] = oop and f["has_employee"]
    f["oop_approver"] = oop and f["approver"]
    f["oop_gate"] = oop and f["can_view_gate"]
    f["oop_report"] = oop and f["can_view_oop_report"]
    f["pm_report"] = acting is not None and (f["is_hr"] or acting.has_role(RoleAssignment.ADMINISTRATIVE_OFFICER,
                                                                             viewing=True)
                                             or acting.has_role(RoleAssignment.CHIEF_OF_HOSPITAL, viewing=True))
    f["pm_reviewer"] = f["approver"] or f["is_hr"]
    # Performance items wait for the start date (performance/availability.py); Setup does not.
    from performance.availability import in_use as pm_in_use
    pm = pm_in_use()
    f["pm_mine"] = pm and f["has_employee"]
    f["pm_hr"] = pm and f["is_hr"]
    f["pm_reviewer"] = pm and f["pm_reviewer"]
    f["pm_report"] = pm and f["pm_report"]
    f["all"] = True
    return f


def _hr_or_ao_fallback(acting, roles):
    """True if acting holds one of the HR roles, or at most ONE other person
    does: that person may be the subject (e.g. the only HR Administrator's
    own opening lines), so the AO fallback (D3) can apply."""
    if any(acting.has_role(r) for r in roles):
        return True
    others = {e.pk for r in roles for e in employees_with_role(r)} - {acting.pk}
    return len(others) <= 1


def _queue_counts(acting, user):
    from homepage.kpis import waiting_for_me

    return {url: count for _, count, url in waiting_for_me(acting, user)}


def sidebar_menu(request):
    """Context processor: `nav_groups` for base.html."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}
    acting = get_acting_employee(user)
    flags = _flags(request, acting)
    counts = _queue_counts(acting, user) if (flags["approver"] or flags["correction_validator"]) else {}
    if flags.get("pm_mine"):  # Performance count bubbles, once per page (Round 1 issue 8, Decision 6A)
        from performance.home import menu_counts

        counts.update(menu_counts(acting))
    path = request.path

    groups, best = [], (None, -1)
    for key, label, icon, entries in MENU:
        items = []
        for item_label, url_name, item_icon, flag in entries:
            if not flags.get(flag):
                continue
            url = reverse(url_name)
            item = {"label": item_label, "url": url, "icon": item_icon, "count": counts.get(url_name, 0),
                    "current": False}
            items.append(item)
            for u in [url] + [reverse(n) for n in ALSO_CURRENT.get(url_name, [])]:
                if u != "/" and path.startswith(u) and len(u) > best[1]:
                    best = (item, len(u))
        if items:
            groups.append({"key": key, "label": label, "icon": icon, "items": items, "open": False,
                           "count": sum(i["count"] for i in items)})
    if best[0] is None:  # e.g. /leave/apply/ -> the Leave item of the same module
        seg = "/" + path.strip("/").split("/")[0] + "/"
        for g in groups:
            for item in g["items"]:
                if seg != "/" and item["url"].startswith(seg):
                    best = (item, 0)
                    break
            if best[0] is not None:
                break
    if best[0] is not None:
        best[0]["current"] = True
        for g in groups:
            if best[0] in g["items"]:
                g["open"] = True
    if groups and not any(g["open"] for g in groups):
        groups[0]["open"] = True
    return {"nav_groups": groups}
