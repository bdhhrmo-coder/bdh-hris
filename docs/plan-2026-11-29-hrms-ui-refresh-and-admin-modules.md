# BDH HRMS: UI refresh and the administrative modules

**Design plan.** Interview held Nov 29, 2026 with the HR Administrator (project owner). This is a plan only: no code is written until the owner approves.

**Name.** The system is now "Human Resource Management System (HRMS)", or "BDH HRMS" where space is short. On screen, the HR section is called "HR".

**Scope.**
- Part 1, the UI refresh, ships with the Jan 11, 2027 go-live.
- Part 2 adds four modules after go-live: Job Order, Vehicle Dispatching, Activity Scheduler, and Per Diem and Liquidation.

Made-up data only in tests. Items marked *to be confirmed* are not to be assumed.

---

## 1. Summary

| Phase | What | Size | Risk | Hours | When |
|---|---|---|---|---|---|
| 0 | Part 1: rename, menu with card pages, profile photo, light/dark mode | Large | Medium (touches every template) | 34–54 | Before Jan 11; on the test PC by **Dec 21** |
| 1 | Job Order + email connection | Large | Medium | 45–60 | After go-live; about Feb 2027 |
| 2 | Vehicle Dispatching (service vehicle + ambulance) | Large | Medium | 40–55 | About Mar 2027 |
| 3 | Activity Scheduler | Medium | Low | 20–30 | About Apr 2027 |
| 4 | Per Diem and Liquidation tracker | Small | Low | 10–15 | About Apr–May 2027 |

**Capacity before Jan 11.** About 6 weeks at 10–20 h a week gives 60–120 h. That time also covers pilot fixes, the tester sign-off, merging the pending branches and the Performance go-live: an estimated 20–35 h. That leaves 25–85 h for Part 1.

**If Part 1 does not fit, cut in this order:**
1. The dark-mode switch. Keep the colour clean-up, so the switch can come in February with nothing redone.
2. The profile photo.
3. The card pages: keep the short sidebar and open the first page of each group.

The rename always ships.

**Owner decision (A4):** all four parts before Jan 11 (Option A). The cut order above applies only if the work slips.

---

## 2. Decisions recorded (Nov 29, 2026)

### Part 1
- **A1. Sidebar for Jan 11** (7 items):
  - Home (direct, with a Quick actions row);
  - My Requests, Approvals, Duty Schedule, Performance, Reports and HR Admin (card pages).
  - Services (Job Order, Trips, Per Diem for the filer) and Activities appear when built.
  - The Performance Management module lives under Performance.
- **A2. "HR" label.** The section shows as "HR" (display only). Inside the HR Admin card page, the groups are "Records" and "Settings", to avoid confusion with the HR roles.
- **A3. Search.** A page-jump box only (it filters menu and card names). Request-number search comes with the JO/TR/VR references.
- **A4. Dark mode.** Option A: before Jan 11.
- **A5. Backups.** ICTU adds the uploads folder to the nightly backup now. Work instruction PDF issued Nov 29.
- **A6. Training.** A one-page "What moved in the menu" sheet, plus a demo of the new menu on the test PC to the pilot sections before Dec 18.

### Ownership
- **B1.** The GSU head (the Supervisor line on General Services) assigns technicians. Absence is covered by the existing OIC system.
- **B2.** A new **Dispatcher** role line, held by the main dispatcher and one named backup (Option A).
- **B3.** The Sheets tracker is frozen on the Friday before the HRMS Job Order goes live. Open items are re-filed on the Monday.
- **B4.** The HRMS records only. Forms are printed when required or asked for.
- **B5.** Trip route: Requested → Noted (Supervisor) → Approved (AO). The AO's own trip goes to the COH (Option A).
- **B6.** IT job orders go to **ICTU** (Option A).
- **B7.** Two clocks: an ARTA clock (3 working days, from filing to acted on) and a work clock (priority target). **Reading confirmed against RA 11032 (owner, Nov 29):**
  - Sec. 9(b): simple transactions within **3 working days** (complex 7, highly technical 20), counted **from receipt of the complete request**.
  - Sec. 4: "action" means the written **approval or disapproval**. So the ARTA clock stops at the AO's approve, return or reject, not when the work is finished. The work clock covers the rest.
  - Sec. 9(b): an extension is allowed **once**, for the same number of days, with a written reason and a release date. The HRMS records it as "Extended" with a reason; the AO may extend once.
  - Sec. 9(b): no request is returned without action. A return already needs a remark (existing rule).
  - Force majeure or calamity suspends the clock. HR may mark a job "Clock suspended (force majeure)" with a reason.
  - **Not built:** Sec. 10 "deemed approved" (automatic approval). It is meant for client applications, and an internal job order should never approve itself.
  - The Act does not define working days. Owner (Nov 29): days the acting office is regularly scheduled to work; the HRMS uses Mon–Fri minus the holiday table for the approving office. *To be confirmed against the ARTA IRR.*
  - **Sparring point:** RA 11032 governs services to applicants and requesting parties. A job order between BDH offices is internal, so applying the 3-day standard is BDH's own choice, not an ARTA requirement. Present it that way in the Citizen's Charter and the report.
- **B8.** Drivers' vehicle schedule: the existing F50 duty schedule, using vehicle shift codes (for example SV 8-5, AMB 7A-7P). The GSU supervisor prepares it (Option A).

### Job Order
- **C1.** Next-level-up rule. A section head's job order goes to the AO; the AO's own goes to the COH.
- **C2.** The requester picks the priority. The GSU head or ICTU (at acknowledgement) or the AO (at approval) may change it, with a reason. Every change is logged, the requester is told, and the target restarts.
- **C3. Statuses:** Filed → Endorsed → Approved → Acknowledged/Assigned → In progress (On hold) → Done → Confirmed → Closed.
  - **On hold** needs a reason.
  - **Returned** goes back to the filer, who edits and resubmits.
  - **Rejected** is final.
  - **Cancelled** is by the filer, before work starts.
  - **Reopen** within 7 days of close.
- **C4.** Confirmation is mandatory. Reminders go out on working days 2 and 5. The office head (or OIC) may confirm instead. A job order never closes by itself.
- **C5.** Any job may go On hold (waiting for parts), with a reason. **Every job's work clock pauses while it is On hold and restarts when work continues** (owner update Nov 29; replaces "only Medical Equipment Repair pauses"). The Requisition Slip (01F32) number is typed as text; there is no link to it.
- **C6.** The record holds the work done and the materials used (free text), plus the **on-hold history**: start, end, reason and days held. No labour hours and no cost.
- **C7.** Emergency path: file in the HRMS, then phone the technician on duty, who starts at once. The AO approves afterwards and the office head endorses within 1 working day. If the HRMS is down, the call comes first and the job order is filed after, with the actual call time (Option A). Low, Medium and High jobs do not start before approval.
- **C7a.** Once work has started on an Emergency job, the AO cannot reject it. The AO may lower the priority with a reason, and the report counts these as "Emergency, reclassified" (Option A).
- **C8.** Any ICTU staff member acknowledges and assigns IT jobs.
- **C9.** Sensitive IT jobs (CCTV review, account or password reset):
  - Details are visible only to the requester, their office head, ICTU, the AO and the COH.
  - The form warns "Never type a password here".
  - A CCTV review needs a reason (an incident reference) and always goes through AO approval.
- **C10.** Escalation: one in-app notice per job to the AO and the GSU head (or ICTU) when a target passes, plus an "Overdue job orders" card on the AO's Home. Email follows E1.
- **C11.** Duplicate warning when the same office has an open job order of the same service type. The filer is asked to "Continue anyway / Cancel".
- **C12.** Monthly Job Order report (Excel/PDF):
  - Content: counts; on-time rates (ARTA, response, completion); open and overdue; on hold with reasons; preventive maintenance compliance; done but not yet confirmed.
  - Viewers: the AO and COH see all; GSU sees GSU jobs; ICTU sees IT jobs; section heads see their own office.

### Email (confirmed by PICTO)
- **E1. What goes by email:**
  - To the filer, for every request type: returned or rejected at any step, and the final internal decision (Approved / For Capitol approval / Forwarded to the Capitol). Also when HR records the Capitol's or the Governor's decision.
  - Emergency job orders: to the AO, the GSU head or ICTU, and the technician on duty.
  - Escalations (overdue jobs and liquidations).
  - No "waiting for your action" emails.
- **E2.** Minimal content: reference number, what happened, "open the HRMS on the hospital network". No names, reasons, leave types, remarks or amounts.
- **E3.** Email is built with Job Order (Phase 1). The connection may be built in December if PICTO sends the details early.

### Vehicle Dispatching
- **D1.** The HR Administrator keeps the vehicle list: service vehicles and the **ambulance**. The ambulance is included for medical transport, with no patient information. This replaces B9 and the carried-over exclusion.
- **D1a.** Ambulance route: the Nursing unit files (or phones the dispatcher, then files) → dispatcher / ambulance driver on duty → trip → **AO notes it** (no approval).
- **D1b.** Only Nursing Service may request the ambulance. The request records the unit: OPD, ER, Isolation/Medical, Pediatric, OB/Surgical, OR/DR.
- **D1c.** An ambulance request records:
  - date, time the request was received, time out, time back;
  - destination facility and requesting unit;
  - purpose: Patient transfer/referral, Patient conduction (home), or Other medical transport (a short note with no patient details);
  - the driver.
- **D1d.** If the ambulance is not available, record how the request was handled: Waited / Another facility's ambulance / MDRRMO / Other (text).
- **D2.** The Trip (Travel Authorization 01F59 Rev 1, with or without a Vehicle Request) replaces **Local Official Errand**. Official Business (Travel Order) stays as it is and gains a "Needs a service vehicle" tick that creates the Vehicle Request (Option A).
- **D3.** A trip never changes attendance or the duty schedule.
- **D4.** A vehicle may leave on the AO's approval before the Governor approves (current practice, Option B). The trip page shows "Travelled before Governor's approval" until HR records the decision.
- **D5.** Service vehicle steps: Filed → Noted (Supervisor) → Approved (AO; the COH for the AO's own) → Assigned (Dispatcher) → Completed. **No driver acknowledgement step** (owner update Nov 29). The dispatcher or the driver records the trip's return: times, odometer, fuel and incident. A double-booking override is allowed for the AO or the dispatcher only, with a reason.
- **D6.** No convoys: one vehicle per Vehicle Request. Two vehicles means two slips linked to the same Travel Authorization.
- **D7.**
  - The requestor may cancel until the vehicle is dispatched.
  - After approval, a change of date, time or destination goes back to the AO only.
  - The dispatcher may change the vehicle or driver before departure, with a reason; the requestor and driver are told.
- **D8.** Late and overnight trips are flagged as information only. Trips never create OT or CTO. *Still under owner review.*
- **D9.** A private vehicle is a mode of transport only. Other agencies' vehicles are out of scope.
- **D10.** Monthly trip report (Excel/PDF), with ambulance trips counted separately. It shows trips per vehicle and per office, plus:
  - **D10a.** Turnaround: response time (request → out) for the ambulance; trip duration (out → back) for the service vehicle.
  - **D10b.** Utilization: days used ÷ days in service.
  - **D10c.** Uptime: days in service ÷ calendar days. Needs out-of-service dates, reason and JO number; an out-of-service vehicle cannot be booked.
  - **D10d.** Incident rate per 100 trips. The driver answers None / Crash or collision / Other, with a description and report reference; the AO and GSU head are told at once.
  - **D10e.** Odometer out and in on every trip, which also gives incidents per 10,000 km.
  - Removed from the report: the 3-day rate, overrides, before-Governor trips, late or overnight trips, and missing Travel Order numbers.

### Activity Scheduler
- **E1.** No approval. HR encodes, edits, and cancels (cancelling needs a reason). Invitees get an in-app notice when an activity is created, moved or cancelled. Repeats are weekly or monthly, with an end date.
- **E2.** Invite by section/unit and/or by person, marked Required or Optional. No RSVP and no attendance record.
- **E3.** HR keeps a short venue list, plus "Other" (typed). The clash warning works on listed venues only.
- **E4.** Who sees an activity:
  - the COH, the AO and HR see all;
  - section heads see their own office's;
  - employees see the ones they are invited to;
  - "Hospital-wide" activities are visible to everyone.

  Invitees never see other people's warnings.
- **E5.** A "This week" box on Home, plus a printable weekly sheet (Option A). No weekly email.
- **E6.** Approved trips show automatically, read-only, as Travel. Training is typed by HR until an L&D module exists.

### Per Diem and Liquidation
- **F1.** HR Processors and HR Administrators enter it. The HRMS stops one person from both assigning a trip's vehicle and entering its money.
- **F2.** A plain tracker: "Release reference no." and "Liquidation reference no.", plus a **Description / details** field (free text; owner update Nov 29). No document names and no special format.
- **F3.** No Accounting access. HR exports a monthly list.
- **F4.** No "unliquidated advance" rule in the module.
- **F5.** Reminder 5 days before the due date. When overdue: an in-app notice to the filer and their supervisor, plus one minimal email to the filer. HR and the AO get an overdue list.
- **F6.** One release and one liquidation per trip. A refund or additional release is a remark with its reference number. No running balance (Option A).

### Shared
- **G1.** Only one new role: **Dispatcher**.
  - GSU head = Supervisor line on General Services.
  - Technicians = active GSU staff (non-IT jobs) and ICTU Staff (IT jobs).
  - Drivers = staff on a vehicle shift code in the drivers' F50.
  - Per diem = HR roles.
- **G2.** Offices:
  - OCH and ADM = Office of the COH / AO, with no new section.
  - **Dental becomes its own section, separate from HR.** The HR Administrator adds it on the Sections page; no code change. **Dental has no section head: its requests go up to the AO** (owner, Nov 29). This is the existing next-level-up rule (section with no Supervisor → AO), so no special code.
  - Short codes are kept on Section.code: HRM, NUR, MED, LAB, RAD, PHA, HIM, MSS, AFU, NUT, GSU, PSS, DEN. SEC maps to GSU.
- **G3.** One card per module on the existing management Dashboard. *The management one-stop view is still under review.*
- **G4. Pilots:**
  - Job Order: 3 weeks with Nursing, Laboratory and HR filing, GSU and ICTU receiving; then hospital-wide.
  - Vehicles: hospital-wide at once.
  - Activities: hospital-wide at once.
  - Per Diem: HR only, new trips only.

---

## 3. Phase 0 — Part 1 (before Jan 11)

### 1a. Rename (display only)
- Change about 96 template titles ("— BDH HRIS"), the base template `<title>` and header text, the login page, the help text, the Leave Balance Report title, the Travel Order / F59 footers if they name the system, and the error pages.
- Unchanged: the repository, Python packages, database, URLs, settings and environment variable names (`BDH_HRIS_*`), branch names, and the Windows service name `BDH-HRIS`.
- **Section label "HR".** Done as a display label keyed on `Section.code`, for example `SECTION_DISPLAY = {"HRM": "HR"}`, so `Section.__str__` and the templates show "HR".
  - The stored name stays "Human Resources Management Section".
  - The Data Import matches sections by stored name (`dataimport/employee_import.py`), so the import is unaffected.
  - No routing finds the section by name. Only sort order (`order_by("section__name")`) and the Performance seed list use names, and HR is not in the clinical seed list.
  - The HR Administrator must first give the HR section the code "HRM".
- **Screens where "HR" could be confused:** section filters and lists (HR = the section) versus the role names HR Processor and HR Administrator, the menu groups (renamed "Records" / "Settings"), and "Recorded by HR" on stamps. Mitigation: role names stay spelled out in full; the section appears only in section columns and filters.
- **Documents saying "HRIS":** README, CLAUDE.md, DEPLOYMENT.md, docs/audit-2026-11-26.md, the checklists, and the code comments. Docs are updated in the rename branch; code comments are left as they are. The owner updates Office Orders and slides.

### 1b. Menu with card pages
- One menu definition stays in `employees/navigation.py`. Each group gets a card page built from the same list, so visibility flags and counts come from the same code. Counts reuse `homepage.kpis` / `QUEUE_COUNT_URLS`, which already follow the section/unit rule.
- Card: icon, title, one-line description, optional count chip, and an "Open" button. Cards stack on tablets.
- Groups with 4 or more pages open a card page; others open their page directly.
- The sidebar stays visible and the current item is highlighted.
- Quick actions on Home: File leave, File CTO, My requests, My schedule.
- Page jump: filters menu and card names on the page itself, with no server call.
- Icons: Lucide (ISC licence, already bundled; `static/icons/LICENSE-lucide.txt`). About 10 icons are added to the local sprite. No CDN.

### 1c. Light and dark mode
- A per-user setting (Light / Dark / Device; Light by default) is stored on a small new `UserPreference` row, one per user. There is a quick toggle in the header and the full choice in the profile menu.
- Colour clean-up comes first:
  - about 93 hard-coded colours in `static/css/app.css` move to the ~35 existing variables, plus new ones;
  - 3 templates with inline colours;
  - the Dashboard SVG chart colours, set in Python (`dashboard/*.py`);
  - `templates/admin/base_site.html`;
  - the Out-on-Pass guard card;
  - the Home photo overlay.
- Status colours (pending, approved, returned/rejected, overdue) get dark versions with a 4.5:1 contrast check.
- PDFs and printouts are unaffected, because they are made by LibreOffice. Print CSS forces light.

### 1d. Profile photo
- Optional; initials are shown by default. The employee can upload, change or remove their own photo, and the HR Administrator can remove any photo.
- JPG/PNG only, up to 2 MB, checked by content (not only the file extension). The photo is cropped to a square of about 256 px and saved again without EXIF/GPS data.
- Random file names in the existing `secure_media` folder. The old file is deleted when the photo changes.
- Served only through a permission-checked view; there is no public URL.
- **Who sees it:** the employee, the HR roles, and the request header for people who may already open that request. Never on approval steps, lists, queues, printouts or the Audit Log.
- RA 10173: the photo is the only new personal data. No face recognition.
- Backup: covered by the A5 work instruction. Space: about 200 × 100 KB, about 20 MB.

### Part 1 tests (made-up data)
- Dark mode on every main page: Home, each card page, each queue, each detail page, the Dashboard, the Audit Log and System Administration.
- Printed forms stay white and unchanged.
- The photo is refused above 2 MB or with the wrong file type, including a renamed file.
- Photo metadata (EXIF/GPS) is stripped.
- Another user's photo link is refused without permission; a logged-out user is refused.
- The old photo file is deleted on change; the HR Administrator can remove a photo.
- "BDH HRMS" shows on every page title, the login page and the header. No "HRIS" remains in templates.
- The section shows as "HR". Routing, the Data Import and reports are unchanged, and an import file using the stored name still works.
- The menu shows only what the role may use. Card counts never include a request the person cannot open (Part C rule).
- The page jump finds pages; contrast is 4.5:1 for text and status chips.

---

## 4. Merge order and conflict risk

1. **Testers sign off on `test-parts-abc`.** It holds main + the six items + Parts A/B/C + exchange-section-groups + feature/performance, with merge migration exchange 0005.
2. **One reviewed merge of `test-parts-abc` into main, on the owner's go.** After a backup, ICTU updates the live server and runs `migrate`.
3. **Part 1 branches start from the new main**, one at a time, in this order:

| Branch | Touches | Conflict risk |
|---|---|---|
| `p1-rename` | Template titles, base, login, docs | Low after step 2. High if done before (item2 and Part A edit the same templates). |
| `p1-menu-cards` | navigation.py, base.html, new card template | Low |
| `p1-photo` | Small new model and view; detail page headers | Low–medium (detail headers are also edited by Part A) |
| `p1-dark-mode` | app.css, every template's colours, dashboard SVG | Highest. Goes last, when nothing else is moving. |

4. **Then Phase 1 onwards**, each module on its own branch from main.

Rule: Part 1 never starts before step 2. Otherwise every pending branch conflicts with the rename and dark-mode changes.

---

## 5. KEEP / MODIFY / REMOVE / ADD (against the Sheets Admin Tracker and scheduler)

| Item (Sheets decision) | Verdict | HRMS version |
|---|---|---|
| Job Order approval by AO / COH / OIC | KEEP | Existing OIC system |
| Office head endorsement before AO (Emergency after) | KEEP | Next-level-up rule |
| IT job orders route to HR (HRMU/HRM) | **MODIFY** | Route to ICTU (B6) |
| Requestor confirmation mandatory | KEEP | Plus reminders; office head may confirm (C4) |
| Technician notes required for High/Emergency only | KEEP | — |
| Priorities and targets (hours and days), escalate at target | KEEP | One notice per job (C10) |
| Service target days list | KEEP | HR-editable table |
| Medical Equipment Repair: On Hold pauses the clock | **MODIFY** | Every job on hold pauses its work clock until work continues (C5) |
| Holidays excluded | KEEP | Existing holiday table |
| 01F47 Rev 2 *with vehicle and driver fields* | **MODIFY** | Vehicle and driver fields removed from 01F47 Rev 2; they live on the Vehicle Request slip (decided Nov 29, Option A) |
| Travel request and vehicle use as ONE trip record | **MODIFY** | One filing may produce two forms (Travel Authorization + Vehicle Request); either can stand alone |
| Trip goes straight to the COH, no endorsement | **MODIFY** | Supervisor notes → AO approves (B5); ambulance: AO notes |
| Travel Order number typed by hand, reminder after 5 days | KEEP | — |
| Convoys (several vehicles per trip) | **REMOVE** | One vehicle per request (D6) |
| Double-booking override by AO or (GSU) dispatcher | KEEP / MODIFY | AO or the HR dispatcher, with a reason |
| Ambulance patient transfer excluded | **MODIFY** | Included as medical transport, no patient data, AO notes (D1) |
| Transport types + Air; expense types + Accommodation | KEEP | Ticks on the Travel Authorization |
| References JO / TR / VR / DR, 4 digits, yearly reset | MODIFY | JO, TR, VR kept. **DR dropped**, since dispatch is part of VR (decided Nov 29, Option A) |
| One Date_Approved, not one per signatory | MODIFY | Every step stays in the action log (audit, Part A names); screens show one "Date approved" |
| Responsibility Center 30-00-05-4421BH | KEEP | Already in Travel Order settings |
| Archive after 365 days | MODIFY | Hidden from default lists, never deleted (deletion needs the owner's RA 10173 go-ahead, CLAUDE.md §13) |
| Display: proper case; YYYY-MM-DD; printed names FIRST MI LAST in capitals | MODIFY | Printed names as stated. Screen dates keep the HRMS's current style, e.g. "Nov 20, 2026", in the new modules too (decided Nov 29, Option A) |
| Activity types: Meeting, Travel, Training, In-House Program, Other | KEEP | — |
| Calendar only; no duplication with Trips/L&D | KEEP | Trips feed the calendar (E6) |
| HR staff encode activities | KEEP | — |
| Google Calendar | REMOVE | — |
| COH/AO see all; section heads see their own | KEEP | Plus invitees and "Hospital-wide" |
| Weekly email digest on Sundays at 8 AM | **MODIFY** | In-app "This week" box + printable sheet (E5) |
| Looker Studio reports | REMOVE | HRMS monthly reports + Dashboard cards |
| Import from Sheets | REMOVE | Start fresh; freeze and re-file (B3) |

---

## 6. Data model (reusing Employee, Section/Unit, RoleAssignment, Notification, Audit Log, Holiday, documents)

**Phase 0**
- `UserPreference`: user, theme.
- `EmployeePhoto`: employee, file (random name), uploaded_at, uploaded_by.
- `Section.code` filled in by HR, plus a display-label setting.

**Phase 1: Job Order** (app `joborders`)
- `ServiceType`: category (Installation / Repair / Maintenance / IT), name, target_days, same_day, sensitive, receiving office (GSU or ICTU). HR-editable.
- `PriorityTarget`: priority, response_hours, completion_hours or completion_days. HR-editable.
- `JobOrder` fields:
  - reference (JO-YYYY-0001), filer, requesting section/unit, service_type, priority, description, location;
  - incident_ref (CCTV);
  - status and timestamps: filed, endorsed, approved, acknowledged, started, done, confirmed, closed;
  - technician, work_done, materials (text), requisition_no (text);
  - reclassified flag, call_received_at (Emergency);
  - ARTA due date, response due date, completion due date;
  - extended (once, with reason and new date); clock_suspended (force majeure, with reason).
- `JobOrderHold`: job, started, ended, reason.
- `JobOrderAction`: the same pattern as other action logs, including acting_capacity (Part A).
- **Statuses:** FILED, ENDORSED, APPROVED, ACKNOWLEDGED, IN_PROGRESS, ON_HOLD, DONE, CONFIRMED, CLOSED, RETURNED, REJECTED, CANCELLED.
- **Email:** a swappable `EMAIL_BACKEND` (SMTP or Graph, per PICTO), settings in `.env`, and an `EmailLog` row per message (to, reference, event, sent/failed).

**Phase 2: Vehicles and Trips** (app `trips`)
- `Vehicle`: name, plate, type (Service / Ambulance), active.
- `VehicleOutOfService`: vehicle, from, to, reason, job_order (optional).
- `TravelAuthorization` (TR-YYYY-0001) fields: filer, section, travellers (M2M Employee), dates/times, destination, purpose, mode of transport, expenses (None / Per Diem), travel_order_no, governor_status, status.
  - **Replaces Local Official Errand.** Old `OfficialRequest` TRAVEL records stay readable.
- `VehicleRequest` (VR-YYYY-0001) fields:
  - trip (optional), no_traveller_reason, vehicle_kind, nursing_unit, ambulance_purpose, request_received_at;
  - pickup, destination, passengers count/names, purpose, status;
  - vehicle, driver, assigned_by, override_reason, not_available_handling;
  - actual_out, actual_back, odometer_out, odometer_in, fuel_litres and fuel_reference (text, e.g. fuel slip no.; included per owner Nov 29);
  - incident (None / Crash / Other), incident_text, incident_ref.
- **Official Business:** gains `needs_vehicle`, which creates a VehicleRequest.
- **Statuses:** Service vehicle FILED, NOTED, APPROVED, ASSIGNED, ACKNOWLEDGED, COMPLETED, RETURNED, REJECTED, CANCELLED. Ambulance FILED, ASSIGNED, COMPLETED, NOTED_BY_AO.
- **Roles:** new value DISPATCHER on RoleAssignment. Vehicle shift codes are added to ShiftCode by HR.

**Phase 3: Activities** (app `activities`)
- `Venue`: name, active. HR-kept.
- `Activity` fields: type, title, start, end, venue / other_venue, hospital_wide, required, created_by, cancelled_reason, repeat rule (weekly/monthly + until).
- `ActivityInvite`: activity, section / unit / employee.
- Warnings are computed when needed, never stored: approved leave or CTO, duty on the F50, another activity, venue clash.

**Phase 4: Per Diem** (in `trips`)
- `PerDiemRecord` fields: trip (TR or Official Business), amount, released_on, release_ref, returned_on, due_on (+30 days), liquidated_on, liquidation_ref, description (details), remarks, entered_by.
- Amounts are visible only to the filer, the HR roles, the AO and the COH.

---

## 7. Roles and permissions (who does what)

| Action | Job Order | Service vehicle | Ambulance | Activity | Per Diem |
|---|---|---|---|---|---|
| File | Any staff of the office | Any employee | Nursing Service staff | HR | — (HR enters) |
| Endorse / note | Office head or OIC (Emergency: after) | Supervisor (notes) | — | — | — |
| Approve | AO (COH for the AO's own; OIC) | AO (COH for the AO's own) | AO **notes** after | — | — |
| Assign | GSU head (technician) / any ICTU staff | Dispatcher (vehicle, driver) | Dispatcher / driver on duty | — | — |
| Do the work / drive | Technician | Driver (no acknowledgement step) | Driver | — | — |
| Confirm / close | Requester (or office head) | Driver / dispatcher records the return | Same | — | — |
| Change priority | GSU head / ICTU / AO, with a reason | — | — | — | — |
| Override double-booking | — | AO or Dispatcher, with a reason | AO or Dispatcher, with a reason | — | — |
| Enter amounts and dates | — | — | — | — | HR Processor / HR Administrator (not the trip's dispatcher) |
| View | Filer, office head, GSU/ICTU, AO, COH (sensitive IT: requester, office head, ICTU, AO, COH) | Filer, passengers, supervisor, dispatcher, GSU head, AO, COH | Same, plus the Nursing section head | Invitees, own-office section heads, HR, AO, COH, everyone for hospital-wide | Filer, HR roles, AO, COH |
| Print | On request (B4) | On request | On request | Weekly sheet (HR) | Export list (HR) |
| Reports | AO, COH all; GSU, ICTU, section heads own scope | AO, COH, dispatcher, GSU head all; section heads own | Same | — | HR, AO, COH |

No self-approval at any step (existing rule). The section/unit visibility rule (Part C) applies to job orders and trips filed by an office.

---

## 8. Flows

**Job Order**
- Normal: Filed → Endorsed (office head) → Approved (AO) → Acknowledged/Assigned (GSU head or ICTU) → In progress ⇄ On hold (reason) → Done (technician; notes required for High/Emergency) → Confirmed (requester, or office head) → Closed.
- Emergency: Filed (AO, GSU/ICTU and the technician on duty are notified at once) → work starts → Approved (AO, after) and Endorsed (office head, within 1 working day) → … → Closed.
- Return: back to the filer, who edits and resubmits from the start. Reject: final. Cancel: by the filer, before work starts. Reopen: within 7 days of close.

**Service vehicle**
- Filed (with or without a Travel Authorization) → Noted (Supervisor) → Approved (AO) → Assigned (Dispatcher: a vehicle in service, a driver on an SV code that day) → Completed (dispatcher or driver records actual times, odometer, fuel, incident).

**Ambulance**
- Filed by a Nursing unit (or phoned first, filed right after) → Assigned (dispatcher or the ambulance driver on duty) → Completed → Noted (AO).

**Activity**
- Encoded by HR → visible and invitees notified → moved or cancelled (with a reason) → invitees notified → archived after 365 days (hidden, not deleted).

---

## 9. Notifications

- **In-app:** the next person to act, as for every request today. Escalations go to the AO and GSU/ICTU (one per job). Activity create/move/cancel goes to invitees. Liquidation reminder and overdue go to the filer and supervisor. An incident goes to the AO and GSU head.
- **Email (E1, E2):** minimal text, to the filer on returned / rejected / final decision / Capitol or Governor decision; Emergency job orders; escalations (job, liquidation).

**Needed from PICTO:**
1. The sending mailbox.
2. The method (SMTP or Graph OAuth2) and its details.
3. A firewall check by ICTU (port 587 or 443).
4. Sending limits.
5. Test mailboxes.
6. Written confirmation.

Links in emails open only inside the hospital network.

---

## 10. Screens and menu placement

- **Services** (card page): My Job Orders, New Job Order, Job Order queue (GSU/ICTU), Trips (Travel Authorizations), Vehicle Requests, Dispatcher board (Dispatcher, AO), Vehicles and out-of-service (HR Administrator, Dispatcher), My Per Diem.
- **Activities:** the calendar (month and week), Encode activity (HR), Venues (HR).
- **Approvals:** gains Job Order and Vehicle Request cards with counts.
- **HR Admin:** Service types and targets, Vehicles, Venues, Per Diem tracker.
- **Reports:** Job Order report, Trip report, plus cards on the Dashboard (G3).

---

## 11. Printed forms (official layout kept)

- **01F47 Rev 2 (Job Order).** *Current form file not yet received.* The owner is to attach it, and the layout will be kept.
- **01F59 Rev 1 (Travel Authorization).** Proposed draft issued Nov 29; two copies per A4 page, in the F59 style.
- **Vehicle Request and Dispatch Slip.** New form; code to be assigned. Proposed draft issued Nov 29; one per A4 page, with the ambulance, odometer and incident parts. Fuel line included (owner, Nov 29).
- Printing happens only when required or asked (B4). The digital stamps follow the existing printouts.

---

## 12. Cutover from the Sheets tracker

1. The Job Order pilot (3 weeks: Nursing, Laboratory and HR filing; GSU and ICTU receiving) runs while the Sheets tracker stays live for everyone else.
2. Before hospital-wide go-live, the Sheets tracker is frozen on the Friday. Open items are re-filed in the HRMS on the Monday, and the old JO number goes in the description.
3. The frozen Sheets file is kept read-only as the record of earlier job orders.
4. Trips: on the Phase 2 go-live date, Local Official Errand closes to new filings. Errands already in progress finish on the old path.

---

## 13. Conflicts found (raised once)

- **CLAUDE.md:**
  - Email "on hold" changes to "confirmed by PICTO, built in Phase 1".
  - Local Official Errand is replaced by the Trip (D2).
  - The F59 instructions change.
  - The ambulance is included (it was excluded).
  - The planned module order (Activity Scheduler first) is replaced by Job Order → Vehicles → Activities → Per Diem.
  - CLAUDE.md is updated in each phase's branch.
- **Official Business:** it gains only a "Needs a service vehicle" tick. The Travel Order printout and route are unchanged.
- **Section/unit rule (Part C):** applies to job orders and trips. Exceptions: the receiving office (GSU, ICTU, Dispatcher) sees everything routed to it; ambulance requests are visible to the Nursing section head and the AO.
- **RA 10173:**
  - Photos are the only new personal data.
  - Ambulance requests never record patient details.
  - CCTV and account jobs are restricted.
  - Emails carry no personal details.
  - Per diem amounts are limited to the named roles.
  - Nothing is deleted at 365 days without the owner's go-ahead (§13).
- **Uploaded files were not backed up** (found Nov 29). Work instruction issued to ICTU.

---

## 14. Test list (made-up data only)

**Phase 0** — see §3.

**Phase 1: Job Order**
- Office staff file; the office head endorses; the AO approves; the GSU head assigns; the technician completes; the requester confirms.
- A section head's own job order goes to the AO.
- Emergency: the technician is notified at once, work starts before approval, and the AO cannot reject it afterwards (reclassify only).
- On hold needs a reason. Every job's work clock pauses while on hold and restarts when work continues; the days held are excluded from the on-time rate.
- The ARTA clock stops at approve / return / reject. One extension only, with a reason. A force-majeure suspension needs a reason. No request ever approves itself.
- Confirmation reminders go out on days 2 and 5; the office head can confirm; the job never closes by itself.
- Reopen within 7 days, and not after.
- The duplicate warning shows a reference only to people allowed to open it.
- A CCTV/password job is hidden from HR and others. "Never type a password" is shown.
- The ARTA clock and the work clock are both correct across a holiday.
- Escalation sends one notice per job.
- Emails send the minimal text only. No email for "waiting".
- The report respects scope.

**Phase 2: Vehicles**
- Service vehicle route.
- Ambulance by a Nursing unit only, with no patient fields, noted by the AO.
- Dispatcher picks only drivers on an SV/AMB code that day.
- An out-of-service vehicle cannot be booked.
- Double-booking is blocked unless the AO or Dispatcher overrides it with a reason.
- Cancel before dispatch; a change after approval goes back to the AO.
- An Official Business tick creates a Vehicle Request.
- "Travelled before Governor's approval" is shown.
- No driver acknowledgement step; the dispatcher or the driver can record the return.
- Odometer is required; fuel litres and reference are recorded.
- A Dental request goes from the filer straight to the AO.
- An incident notifies the AO and GSU head.
- No OT or CTO is created.
- Report measures: turnaround, utilization, uptime, incidents per 100 trips and per 10,000 km.

**Phase 3: Activities**
- HR encodes; invitees are notified.
- Warnings show the category only (approved leave/CTO, on duty, other activity, venue clash) and are never a block.
- Pending leave gives no warning.
- Visibility follows E4. Hospital-wide is visible to all.
- Cancel needs a reason. Repeats work.
- Trips appear as read-only Travel.

**Phase 4: Per Diem**
- Only HR roles enter. The trip's dispatcher cannot enter its money.
- The due date is +30 days.
- Description / details is saved and shown in the tracker and the export.
- The reminder at -5 days and the overdue notices fire.
- Amounts are hidden from the supervisor and others outside the list.
- The export works.

---

## 15. Open items for the owner

1. **D8.** Trips never create OT or CTO, including late, overnight and long trips (under review).
2. **G3.** The management one-stop dashboard (under review).
3. **Working days under RA 11032:** the Act does not define them. Owner (Nov 29): a working day is a day the person or office is regularly scheduled to work. For the ARTA clock the days that count are those of the **office acting on the request** (the approver's office, Mon–Fri minus the holiday table); a 24/7 duty schedule of the requester does not lengthen or shorten it. *To be confirmed against the ARTA IRR.*
4. **PICTO email details** (§9).
5. **Form codes and effective dates** for the Vehicle Request slip and 01F59 Rev 1, plus the **current 01F47 file** for Rev 2. *Left for now; the owner will give the codes once the coding is final.*

### Settled on Nov 29 (owner update)
- Phase 0 started Nov 29 (branches p1-rename, p1-menu-cards, p1-photo, p1-dark-mode, each from the one before, starting at test-parts-abc).
- B7: ARTA reading confirmed against RA 11032 (see B7 above).
- Fuel: included on the Vehicle Request (litres and reference).
- Dental: no section head; requests go up to the AO.
- Vehicle and driver fields removed from 01F47 Rev 2 (Option A).
- "DR" prefix dropped (Option A).
- Screen dates keep the HRMS style (Option A).
- C5: every job on hold pauses its work clock. D5: no driver acknowledgement. F2: a description / details field added.
