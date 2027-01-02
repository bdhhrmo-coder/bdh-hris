"""
The sidebar menu, in ONE place (Batch 6, owner decisions 2026-10-13).

base.html only draws what `sidebar_menu()` returns. To add, move or rename a
menu item, edit MENU below. Each item names the existing permission flag that
decides whether the person SEES it; every page still checks permission on
the server - hiding a link is never the security.

Groups (in this order; a group is shown only if the person has an item in it):
  Home | My Requests | Approvals | Duty Schedule | Activities | Performance | Reports | HR Admin

Part 1b (owner plan 2026-11-29): the sidebar shows one link per group. Home
opens the home page; a group with one page opens it; any other group opens
its card page (/hris/menu/<key>/, employees/menu_views.py), built from the
same list, so visibility and counts never differ.

Notifications are reached from the bell in the header (no duplicate menu
item). "File for a Group" stays under My Requests (owner decision, Batch 2).
"""

from django.conf import settings
from django.urls import reverse

from accounts.models import RoleAssignment
from auditlog.permissions import can_view_audit_log
from dashboard.permissions import can_view_dashboard

from accounts.page_cache import page_cache
from accounts.oic import can_designate_oic
from accounts.oic_hr import can_hr_designate_oic
from cto.claims import can_file_exception
from cto.opening import can_enter_opening
from cto.permissions import is_cto_eligible
from leave.permissions import employees_with_role
from cto.separation import can_set_separation

from .context_processors import nav_links
from .permissions import can_review_profile_requests, get_acting_employee

# Short sidebar + card pages (Part 1b, owner plan 2026-11-29).
# MENU: (group key, group label, group icon, description, [ items ]).
# Item: (label, url name, icon, flag, one-line description, row).
# flag: "all", or a key of the flags dict built in _flags(). row: a heading that
# groups cards on the card page (only HR Admin uses it: "Records" / "Settings").
MENU = [
    ("home", "Home", "house", "Your summary, quick actions and announcements.", [
        ("Home", "homepage:home", "house", "all", "Your summary and the figures for your role.", ""),
        ("Announcements", "announcements:list", "megaphone", "all", "Office Orders, policies and activities.", ""),
        ("HR Documents", "hrdocs:library", "file-text", "all", "Current HR policies, manuals, forms and templates.", ""),
        ("Licenses and Certificates", "licenses:register", "shield-check", "has_employee",
         "Licenses and certificates on file, and those expiring.", ""),
    ]),
    ("mine", "My Requests", "folder-open", "File and follow your own requests.", [
        ("Leave", "leave:my_applications", "file-text", "all", "File leave and follow your applications.", ""),
        ("CTO", "cto:my_cto", "clock-3", "cto_eligible", "Claim CTO credit and use it.", ""),
        ("Exchange of Duty", "exchange:my_exchanges", "repeat", "all", "Swap a duty with a colleague.", ""),
        ("Attendance", "attendance:my_attendance", "fingerprint", "all",
         "Your attendance and missed-log corrections.", ""),
        ("Official Business / Errand / OT", "official_requests:my_requests", "briefcase", "all",
         "Travel Orders, local errands and OT.", ""),
        ("Out-on-Pass", "outonpass:mine", "door-open", "oop_mine", "Personal pass slips.", ""),
        ("My Per Diem", "perdiem:mine", "wallet", "pd_mine", "Your per diem and liquidation for approved travel.", ""),
        ("File for a Group", "official_requests:batch_file", "users-round", "can_file_batch",
         "OT, errands or Travel Orders for several staff at once.", ""),
        ("My Profile", "employees:my_profile_edit_request", "user-round", "has_employee",
         "Your record; ask for changes to your contact details.", ""),
    ]),
    ("approvals", "Approvals", "inbox", "Requests waiting for your action.", [
        ("Leave", "leave:leave_queue", "file-text", "approver", "Leave applications to act on.", ""),
        ("CTO", "cto:cto_queue", "clock-3", "approver", "CTO claims and CTO use to act on.", ""),
        ("Exchange of Duty", "exchange:exchange_queue", "repeat", "approver", "Duty swaps to act on.", ""),
        ("Attendance Correction", "attendance:correction_queue", "fingerprint", "correction_validator",
         "Missed-log corrections to validate.", ""),
        ("Official Business / Errand / OT", "official_requests:request_queue", "briefcase", "approver",
         "Travel Orders, errands and OT to act on.", ""),
        ("Out-on-Pass", "outonpass:queue", "door-open", "oop_approver", "Pass slips to act on.", ""),
        ("Job Orders", "joborders:approvals", "wrench", "jo_approver", "Job orders to note or approve.", ""),
        ("Vehicle Requests", "vehicles:approvals", "car", "veh_approver", "Trips with no traveller to note or approve.", ""),
        ("Ambulance Trips to Note", "vehicles:ambulance", "ambulance", "veh_amb_note", "Ambulance trips recorded, for the AO to note.", ""),
        ("Performance Reviews and Contests", "performance:reviews", "award", "pm_reviewer",
         "Performance results to review and contests to decide.", ""),
        ("Recruitment Requests", "recruitment:requests", "user-round", "rec_approver",
         "Requests to fill a vacancy, to recommend or approve.", ""),
        ("Notices of Vacancy", "recruitment:postings", "megaphone", "rec_nov_approver",
         "Notices of Vacancy for the COH to approve.", ""),
        ("Recruitment Selections", "recruitment:selections", "user-round", "rec_approver",
         "Selections to recommend (AO) or approve (COH).", ""),
        ("Profile Changes", "employees:profile_edit_request_queue", "clipboard-check", "can_review_profile_requests",
         "Staff requests to change their records.", ""),
        ("Officer-in-Charge (OIC)", "oic_home", "calendar-clock", "can_designate_oic",
         "Name an OIC while you are away.", ""),
        ("CTO Year-end Carry-over", "cto:carry_over", "calendar-days", "approver",
         "Reasons to keep CTO credit past Dec 15.", ""),
        ("CTO Reductions", "cto:reductions", "clock-3", "cto_red_decider",
         "Reductions of opening CTO lines to endorse or approve.", ""),
        ("Review Opening CTO Lines", "cto:opening_review", "clipboard-check", "cto_review_sup",
         "Check the opening CTO lines of your staff before the lock.", ""),
        ("CTO Balance Watch", "cto:balance_watch", "clock-3", "cto_watch_approver",
         "Staff with 80 or more hours of unused CTO.", ""),
    ]),
    ("schedule", "Duty Schedule", "calendar-range", "Duty schedules and approved swaps.", [
        ("My Schedule", "schedules:mine", "calendar-days", "all", "Your duties for the month.", ""),
        ("Duty Schedules", "schedules:list", "calendar-range", "can_view_schedules",
         "Prepare and review section and unit schedules.", ""),
        ("Approved Exchanges of Duty", "exchange:approved_exchanges", "repeat", "can_view_schedules",
         "Swaps already approved, by month.", ""),
        ("Gate: Out-on-Pass", "outonpass:gate", "door-open", "oop_gate", "Today's passes at the gate.", ""),
    ]),
    ("services", "Job Orders", "wrench", "Repairs, installation, maintenance and IT service.", [
        ("My Job Orders", "joborders:mine", "wrench", "jo_mine", "Job orders you filed, and work to confirm.", ""),
        ("New Job Order", "joborders:new", "file-plus", "jo_mine", "Ask GSU or ICTU for a service.", ""),
        ("Job Order Queue", "joborders:queue", "list", "jo_receiver", "Assign and do the work (GSU, ICTU).", ""),
        ("Preventive Maintenance Schedule", "joborders:pm", "calendar-clock", "jo_pm",
         "Recurring maintenance that creates job orders by itself.", ""),
        ("Job Order Report", "joborders:report", "chart-column", "jo_report", "Month, quarter or year: targets, ARTA and PM compliance.", ""),
    ]),
    ("vehicles", "Vehicles", "car", "Vehicle requests, dispatch, trips and the ambulance log.", [
        ("My Vehicle Requests", "vehicles:mine", "car", "veh_mine", "Requests you filed, and trips you drive.", ""),
        ("New Vehicle Request", "vehicles:new", "file-plus", "veh_mine", "Ask for a vehicle for an errand or Travel Order.", ""),
        ("Ambulance Log", "vehicles:ambulance", "ambulance", "veh_amb", "Record ambulance trips; see the log.", ""),
        ("Dispatcher Board", "vehicles:board", "list", "veh_board", "Assign vehicles and drivers; record trips.", ""),
        ("Trip List", "vehicles:trips", "chart-column", "veh_trips", "Trips by month; After hours trips for HR review.", ""),
        ("Vehicle Report", "vehicles:report", "chart-column", "veh_trips", "Month, quarter or year: trips, km, use, response, incidents.", ""),
        ("Vehicles and Drivers", "vehicles:settings", "settings", "veh_keep", "Vehicles, out-of-service dates, Driver list.", ""),
    ]),
    ("recruitment", "Recruitment", "user-round", "Plantilla, requests, notices of vacancy and applicants.", [
        ("Plantilla List", "recruitment:plantilla", "list", "rec_list", "Items, holders and vacancies (Provincial HRMO copy).", ""),
        ("Recruitment Requests", "recruitment:requests", "file-plus", "rec_requests",
         "Requests to fill a vacancy: plantilla and COSP.", ""),
        ("Notices of Vacancy", "recruitment:postings", "megaphone", "rec_postings",
         "Prepare, approve and post notices of vacancy.", ""),
        ("Applicants", "recruitment:applicants", "users", "rec_applicants",
         "Applications received, document checklists and notices.", ""),
        ("Selections", "recruitment:selections", "award", "rec_applicants",
         "HRMPSB rankings and appointment recommendations (F07).", ""),
        ("New Hires", "recruitment:appointments", "user-round", "rec_applicants",
         "Appointment, requirements (F51), employee record, orientation (F18) and handover.", ""),
    ]),
    ("incidents", "Incident Reports", "circle-alert", "Report incidents and near misses; follow what was done.", [
        ("Report an Incident", "incidents:new", "file-plus", "inc_mine", "Within 24 hours. Near misses too.", ""),
        ("My Incident Reports", "incidents:mine", "file-text", "inc_mine", "Status and feedback on reports you sent.", ""),
        ("Incidents in My Area", "incidents:area", "clipboard-check", "inc_area", "Open reports that need your comments.", ""),
        ("Incident Log", "incidents:log", "list", "inc_log", "Every report: receive, classify, close, print.", ""),
        ("Incident Summary", "incidents:summary", "chart-column", "inc_log", "Counts by month, category and harm.", ""),
        ("Patient Safety Dashboard", "dashboard:safety", "chart-column", "inc_dash", "Trends, patterns and review status.", ""),
        ("Incident Settings", "incidents:settings", "settings", "inc_pso", "DPO, IPC Nurse and Safety Officer.", ""),
    ]),
    ("activities", "Activities", "calendar-days", "Meetings, trainings and approved trips.", [
        ("Activity Calendar", "activities:calendar", "calendar-days", "all",
         "Meetings, trainings, programs and approved trips.", ""),
        ("New Activity", "activities:create", "calendar-clock", "is_hr", "Encode an activity and notify invitees.", ""),
        ("All Activities", "activities:manage", "list", "is_hr", "Every activity, with search.", ""),
    ]),
    ("performance", "Performance", "award", "Ratings, results and development plans.", [
        ("My Rating Tasks", "performance:tasks", "clipboard-check", "pm_mine", "Forms waiting for you to rate.", ""),
        ("My Performance Results", "performance:my_results", "chart-column", "pm_mine",
         "Your score sheet and feedback report.", ""),
        ("Development Plans", "performance:plans", "file-text", "pm_mine", "Your two development commitments.", ""),
        ("Performance Deductions", "performance:incidents", "shield-check", "pm_mine",
         "Deduction incidents filed or about you.", ""),
        ("Performance Monitoring", "performance:monitoring", "chart-column", "pm_hr",
         "What is waiting, completion and rating time.", ""),
        ("Performance Setup", "performance:setup", "settings", "is_hr", "Settings, forms, periods and criteria.", ""),
    ]),
    ("reports", "Reports", "chart-column", "The Dashboard and monthly reports.", [
        ("Dashboard", "dashboard:dashboard_home", "chart-column", "can_view_dashboard",
         "Headcount, leave, CTO and applications at a glance.", ""),
        ("Out-on-Pass Monthly Report", "outonpass:report", "door-open", "oop_report", "Hours, exceptions and balances.", ""),
        ("Performance Report", "performance:report", "award", "pm_report", "Results by unit, no individual data.", ""),
        ("Job Order Report", "joborders:report", "chart-column", "jo_report",
         "Month, quarter or year: targets, ARTA and PM compliance.", ""),
        ("Audit Log", "auditlog:audit_log", "shield-check", "can_view_audit_log", "Who did what, and when.", ""),
    ]),
    ("recruitment", "Recruitment", "user-round", "Plantilla list and recruitment requests.", [
        ("Plantilla List", "recruitment:plantilla", "list", "rec_list", "Items, holders and vacancies (Provincial HRMO copy).", ""),
        ("Recruitment Requests", "recruitment:requests", "file-plus", "rec_requests",
         "Requests to fill a vacancy: plantilla and COSP.", ""),
    ]),
    ("admin", "HR Admin", "settings", "HR records and settings.", [
        ("Employees", "employees:employee_list", "user-round", "can_list_employees", "Employee records.", "Records"),
        ("Data Import", "dataimport:home", "upload", "can_import_data", "Load employees and balances from Excel.", "Records"),
        ("Assignment History", "employees:assignments", "user-round", "is_hr",
         "Dated personnel actions and assignments.", "Records"),
        ("Import Biometric Attendance", "attendance:biometric_import", "fingerprint", "is_hr",
         "Load the biometric file.", "Records"),
        ("Minor Attendance Correction", "attendance:minor_correction_create", "clipboard-check", "is_hr",
         "Encode undertime and small corrections.", "Records"),
        ("Approved Attendance Corrections", "attendance:approved_corrections", "list", "is_hr",
         "Approved corrections by date, to post to the daily time record.", "Records"),
        ("CTO Opening Balances", "cto:opening_balances", "clock-3", "can_enter_opening",
         "CTO credit earned before the system.", "Records"),
        ("Exception CTO Claim", "cto:exception_claim_new", "clock-3", "can_file_exception",
         "CTO credit outside the normal claim.", "Records"),
        ("CTO Reductions", "cto:reductions", "clock-3", "cto_red_filer",
         "Lower an opening CTO line after the lock (AO, then COH).", "Records"),
        ("Opening CTO Line Reviews", "cto:opening_review", "clipboard-check", "cto_review_hr",
         "Which Supervisors reviewed their staff's opening lines.", "Records"),
        ("CTO Balance Watch", "cto:balance_watch", "clock-3", "cto_watch_hr",
         "Staff with 80 or more hours of unused CTO; send the notice.", "Records"),
        ("Per Diem and Liquidation", "perdiem:tracker", "wallet", "pd_tracker",
         "Releases, liquidations and overdue lists for Travel Orders with Per Diem.", "Records"),
        ("Separation Status and Date", "cto:separation", "user-round", "can_set_separation",
         "Separating staff, their last day, and the date of separation.", "Records"),
        ("OIC for an Approver", "oic_hr_home", "calendar-clock", "can_hr_designate_oic",
         "Record an OIC from a signed designation.", "Settings"),
        ("Manage Announcements", "announcements:manage", "megaphone", "can_manage_announcements",
         "Draft, publish and archive announcements.", "Settings"),
        ("Manage HR Documents", "hrdocs:manage", "file-text", "is_hr",
         "Policies, manuals, forms and templates: drafts, revisions, publishing.", "Settings"),
        ("Job Order Settings", "joborders:settings", "wrench", "is_hr_admin", "Services and time targets.", "Settings"),
        ("Vehicles and Drivers", "vehicles:settings", "car", "veh_setup", "Vehicles, out-of-service dates, Driver list.", "Settings"),
        ("Out-on-Pass Setup", "outonpass:setup", "door-open", "is_hr_admin", "Contract periods and opening hours.", "Settings"),
        ("Shift Codes", "schedules:shift_codes", "list", "can_manage_announcements", "Codes used on duty schedules.", "Settings"),
        ("Schedule Cut-off Dates", "schedules:cutoff_dates", "calendar-clock", "is_hr",
         "Monthly cut-off for schedules and swaps.", "Settings"),
        ("Holidays", "employees:holidays", "calendar-days", "is_hr_admin", "The holiday list.", "Settings"),
        ("Activity Venues", "activities:venues", "map-pin", "is_hr", "Venues for the activity calendar.", "Settings"),
        ("Positions and Exchange Groups", "exchange:positions", "repeat", "is_hr_admin",
         "Which positions may swap duties.", "Settings"),
        ("Exchange of Duty Rules", "exchange:rules", "repeat", "is_hr_admin", "Rest and duty-day limits.", "Settings"),
        ("User Accounts and Roles", "admin:index", "user-cog", "is_system_admin",
         "Accounts and role lines (System Administration).", "Settings"),
        # Owner 2026-12-23: roles only. Someone who is also System Administrator keeps the full page above.
        ("User Accounts and Roles", "roles_hr_list", "user-cog", "hr_roles",
         "Add or end a person's role. Accounts and passwords stay with the System Administrator.", "Settings"),
    ]),
]

# Sidebar section labels (HR Admin console mockup B, owner choice 2026-12-15). Display only: a label shows above the
# first visible group of its section. The third label reads "HR management" for people who have the HR Admin group
# and otherwise names what is there ("Performance and reports", "Performance" or "Reports"). A group not listed here
# (a later module) goes under the third.
SECTIONS = {"home": "My work", "mine": "My work", "approvals": "My work", "schedule": "My work",
            "services": "Services", "vehicles": "Services", "incidents": "Services", "activities": "Services"}


def _add_sections(groups):
    keys = {g["key"] for g in groups}
    if "admin" in keys:
        last = "HR management"
    elif {"performance", "reports"} <= keys:
        last = "Performance and reports"
    elif "reports" in keys:
        last = "Reports"
    else:
        last = "Performance"
    for g in groups:
        g["section"] = SECTIONS.get(g["key"], last)
    return groups


# Groups whose sidebar link always opens one page instead of a card page.
DIRECT = {"home": "homepage:home"}

# Pages that light up another item (tabs of one page): Performance Setup.
ALSO_CURRENT = {"performance:setup": ["performance:periods", "performance:deduction_criteria"]}

# Queue url name -> label used by homepage.kpis.waiting_for_me (for the counts).
QUEUE_COUNT_URLS = {"leave:leave_queue", "cto:cto_queue", "exchange:exchange_queue",
                    "attendance:correction_queue", "official_requests:request_queue",
                    "outonpass:queue", "performance:reviews", "joborders:approvals", "joborders:queue",
                    "vehicles:approvals", "vehicles:board", "vehicles:ambulance", "cto:reductions",
                    "recruitment:requests", "recruitment:postings", "recruitment:selections",
                    "incidents:area", "incidents:log"}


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
    # CTO corrections (2026-12-09, CLAUDE.md §26).
    from cto.corrections import can_file_reductions, review_areas
    # Approvals entry: only while the role is in force (an approver who handed it to an OIC keeps the page,
    # view-only, but not the menu line).
    ao_coh = acting is not None and (acting.has_role(RoleAssignment.ADMINISTRATIVE_OFFICER)
                                     or acting.has_role(RoleAssignment.CHIEF_OF_HOSPITAL))
    f["cto_red_decider"] = ao_coh
    f["cto_red_filer"] = (not ao_coh and can_file_reductions(acting)
                          and _hr_or_ao_fallback(acting, hr_admin))
    f["cto_review_hr"] = f["is_hr"]
    f["cto_review_sup"] = acting is not None and not f["is_hr"] and bool(review_areas(acting))
    f["cto_watch_hr"] = f["is_hr"]
    f["cto_watch_approver"] = not f["is_hr"] and (ao_coh or f["cto_review_sup"])
    f["can_set_separation"] = can_set_separation(acting) and _hr_or_ao_fallback(acting, hr_any)
    # CTO does not apply to the COH (Dec 16, 2025 policy; main hides the homepage CTO card too).
    f["cto_eligible"] = acting is None or is_cto_eligible(acting)
    from outonpass.gate import can_view_gate
    f["can_view_gate"] = can_view_gate(acting)
    from outonpass.views import _can_view_report
    f["can_view_oop_report"] = _can_view_report(acting)
    f["is_hr_admin"] = acting is not None and acting.has_role(RoleAssignment.HR_ADMINISTRATOR)
    f["hr_roles"] = f["is_hr_admin"] and not f["is_system_admin"]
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
    # Job Orders wait for the start date (joborders/availability.py); the PM schedule and settings do not.
    from joborders import access as jo_access
    from joborders.availability import in_use as jo_in_use
    jo = jo_in_use()
    f["jo_mine"] = jo and f["has_employee"]
    f["jo_receiver"] = jo and jo_access.is_receiving_staff(acting)
    f["jo_approver"] = jo and (f["approver"] or (acting is not None and jo_access.may_approve_pm(acting)))
    f["jo_pm"] = jo_access.may_view_pm(acting)
    f["jo_report"] = jo and jo_access.report_scope(acting) is not None
    # Vehicles wait for their start date (vehicles/availability.py); "Vehicles and Drivers" does not.
    from vehicles import access as veh_access
    from vehicles.availability import in_use as veh_in_use
    veh = veh_in_use()
    f["veh_mine"] = veh and f["has_employee"]
    f["veh_approver"] = veh and f["approver"]
    f["veh_board"] = veh and (veh_access.may_dispatch(acting) or veh_access.is_dispatcher(acting, viewing=True)
                              or veh_access.is_ao_or_coh(acting))
    f["veh_trips"] = veh and veh_access.may_see_trip_list(acting)
    f["veh_keep"] = veh and veh_access.may_keep_vehicles(acting)
    f["veh_amb_note"] = veh and veh_access.may_note_ambulance(acting)
    f["veh_amb"] = veh and (veh_access.may_record_ambulance(acting) or f["veh_trips"])
    f["veh_setup"] = not veh and f["is_hr_admin"]  # before the start date: under HR Admin -> Settings, for set-up
    # Incident Reports wait for their start date (incidents/availability.py); "Incident Settings" does not.
    from incidents import access as inc_access
    from incidents.availability import in_use as inc_in_use
    inc = inc_in_use()
    f["inc_mine"] = inc and f["has_employee"]
    f["inc_area"] = inc and (inc_access.is_area_head(acting) or bool(inc_access.focal_kinds(acting)))
    f["inc_log"] = inc and inc_access.reads_log(acting)
    # COH: the tab is on their Dashboard, so no second link. PSO and Committee have no other way in.
    from dashboard.permissions import can_view_safety, can_view_v2
    f["inc_dash"] = bool(settings.DASHBOARD_V2 and can_view_safety(acting) and not can_view_v2(acting))
    f["inc_pso"] = inc_access.is_pso(acting)
    # Per Diem and Liquidation (CLAUDE.md §27): the tracker for HR, the AO and the COH; "My Per Diem" once one exists.
    from perdiem.models import PerDiemRecord
    from perdiem.rules import per_diem_trips, sees_tracker
    f["pd_tracker"] = sees_tracker(acting)
    # Recruitment, Phase 1 (CLAUDE.md §29).
    from recruitment.plantilla import sees_list as rec_sees_list
    from recruitment.requests import may_prepare_any as rec_may_prepare, sees_all as rec_sees_all
    f["rec_list"] = rec_sees_list(acting)
    f["rec_requests"] = rec_sees_all(acting) or rec_may_prepare(acting)
    f["rec_approver"] = acting is not None and (acting.has_role(RoleAssignment.CHIEF_OF_HOSPITAL)
                                                or acting.has_role(RoleAssignment.ADMINISTRATIVE_OFFICER))
    # Phase 2 (2026-12-22): notices of vacancy and applicants.
    from recruitment.applications import sees_applicants as rec_sees_applicants
    from recruitment.postings import sees_postings as rec_sees_postings
    f["rec_postings"] = rec_sees_postings(acting)
    f["rec_applicants"] = rec_sees_applicants(acting)
    f["rec_nov_approver"] = acting is not None and acting.has_role(RoleAssignment.CHIEF_OF_HOSPITAL)
    # fix-r5 item 4 (4-1 = B, 4-2 = A): only for people with a per diem record or an approved per diem trip
    f["pd_mine"] = acting is not None and (PerDiemRecord.objects.filter(trip__employee=acting).exists()
                                           or per_diem_trips().filter(employee=acting).exists())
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


def _queue_counts(acting, user, request=None):
    from homepage.kpis import waiting_for_me_once

    return {url: count for _, count, url in waiting_for_me_once(request, acting, user)}


def sidebar_menu(request):
    """Context processor: `nav_groups` (sidebar and card pages), `nav_pages`
    (the page jump) and `quick_actions` (Home)."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}
    with page_cache():  # only reads; shares the page's own cache when it is on
        return _sidebar_menu(request, user)


def _sidebar_menu(request, user):
    acting = get_acting_employee(user)
    flags = _flags(request, acting)
    counts = _queue_counts(acting, user, request) if (flags["approver"] or flags["correction_validator"]
                                                      or flags["jo_receiver"] or flags["veh_board"]
                                                      or flags["veh_amb_note"]
                                                      or flags["inc_area"] or flags["inc_pso"]) else {}
    if flags.get("pm_mine"):  # Performance count bubbles, once per page (Round 1 issue 8, Decision 6A)
        from performance.home import menu_counts

        counts.update(menu_counts(acting))
    path = request.path

    groups, best = [], (None, -1)
    for key, label, icon, desc, entries in MENU:
        items = []
        for item_label, url_name, item_icon, flag, item_desc, row in entries:
            if not flags.get(flag):
                continue
            url = reverse(url_name)
            item = {"label": item_label, "url": url, "icon": item_icon, "count": counts.get(url_name, 0),
                    "current": False, "desc": item_desc, "row": row}
            items.append(item)
            for u in [url] + [reverse(n) for n in ALSO_CURRENT.get(url_name, [])]:
                if u != "/" and path.startswith(u) and len(u) > best[1]:
                    best = (item, len(u))
        if items:
            card_url = reverse("menu_group", args=[key])
            if key in DIRECT:
                url = reverse(DIRECT[key])
            elif len(items) == 1:
                url = items[0]["url"]
            else:
                url = card_url
            groups.append({"key": key, "label": label, "icon": icon, "desc": desc, "items": items, "url": url,
                           "card_url": card_url, "open": path == card_url, "current": path == card_url,
                           "count": sum(i["count"] for i in items)})
    if best[0] is None and not any(g["current"] for g in groups):
        seg = "/" + path.strip("/").split("/")[0] + "/"  # e.g. /leave/apply/ -> Leave of the same module
        if seg == "/hris/":  # Settings, Help & Support (homepage Stage 1) are not Home pages
            seg = "/"
        for g in groups:
            for item in g["items"]:
                if seg != "/" and item["url"].startswith(seg):
                    best = (item, 0)
                    break
            if best[0] is not None:
                break
    if best[0] is not None and not any(g["current"] for g in groups):
        best[0]["current"] = True
        for g in groups:
            if best[0] in g["items"]:
                g["open"] = g["current"] = True
    pages = [{"label": i["label"] if g["key"] in ("home",) else f"{g['label']}: {i['label']}", "url": i["url"]}
             for g in groups for i in g["items"]]
    return {"nav_groups": _add_sections(groups), "nav_pages": pages, "quick_actions": _quick_actions(flags)}


def _quick_actions(flags):
    """Home's five quick-action tiles (homepage plan Stage 2, Image 3; replaces the Part 1b pills). Each tile, and
    each choice inside one, shows only if the person may use it. A tile with several choices opens a small list;
    without scripts it opens its first choice."""
    def ok(flag):
        return bool(flags.get(flag))

    def tile(label, icon, colour, choices):
        if not ok("has_employee"):  # every tile is about the person's own records
            return None
        choices = [{"label": c, "url": reverse(n)} for c, n, f in choices if ok(f)]
        if not choices:
            return None
        return {"label": label, "icon": icon, "colour": colour, "url": choices[0]["url"],
                "choices": choices if len(choices) > 1 else []}

    tiles = [
        tile("File Leave / CTO Request", "calendar-plus", "blue",
             [("Leave", "leave:leave_apply", "has_employee"), ("CTO", "cto:my_cto", "cto_eligible")]),
        tile("Request Exchange of Duty", "arrow-left-right", "green",
             [("Exchange of Duty", "exchange:exchange_apply", "has_employee")]),
        tile("Submit HR Request", "file-plus", "purple",
             [("Attendance correction", "attendance:formal_correction_apply", "has_employee"),
              ("Official Business / Local Official Errand", "official_requests:request_apply", "has_employee"),
              ("File for a group", "official_requests:batch_file", "can_file_batch"),
              ("Out-on-Pass", "outonpass:mine", "oop_mine")]),
        tile("Update My Profile", "user-pen", "orange", [("My Profile", "employees:my_profile_edit_request",
                                                          "has_employee")]),
        # D6 = A (owner, 2026-12-06): HR Documents takes Image 3's "Access HR Documents" place; My Duty Schedule
        # stays on the sidebar and on the Home Duty Schedule card (Stage 3a).
        tile("HR Documents", "file-text", "teal", [("HR Documents", "hrdocs:library", "has_employee")]),
    ]
    return [t for t in tiles if t]
