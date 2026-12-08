# Plan: Job Order module (Phase 1), Job Order only

**Build status (Dec 8, 2026):** the owner said "Build Phase 1". Built on branch **`jo-1`** (from `fix-r3-2a`), not merged; CLAUDE.md section 20 describes what was built. Changes after this plan: **Rev 2 of 01F47 approved by the owner, effective Jan 1, 2027**; the New Job Order section titles are back to the form's own words, **Requesting office, Type of Service, Priority, Details of Work** (owner, Dec 8); the memo asking GSU, ICTU and the AO to confirm the service list and staff accounts went out Dec 8 (replies by Dec 18).

**Design plan, no code** (as first written). Dec 7, 2026. Branch `plan-job-order` (docs only, from `fix-r3-2a` at ce35a5b). Built after go-live, from Feb 1, 2027, and only on the owner's written "build" go-ahead. Mock-ups use made-up names only (`docs/plan-job-order/`).

**What changed from the Nov 29 plan** (`plan-hrms-refresh-admin-modules`, section "Job Order"):
- Phase 1 is **Job Order only**. Email is out of Phase 1 and stays a later item for the whole HRMS (owner, Dec 7, Option A). Nothing for email is built now.
- A working day is **Monday to Friday minus the holiday table** (owner, Dec 7, Option A), matching the IRR's definition: "a day where officers and employees are required to render work".
- The starting lists (service types, target days, priority targets) come from the **Sheets Admin Tracker**, which is in use today (owner, Dec 7). Where the Nov 29 HRMS decisions are newer, they win (section 2).
- Clock and scope decisions (owner, Dec 7): **5 = A** (completion target = the shorter of priority and service type), **6 = A** (a simple preventive maintenance schedule is built, section 6A), **7 = A** (the ARTA clock starts at the office head's endorsement).
- Form decisions (owner, Dec 7): **1 = A** (Rev 2 adds "Noted by (Office Head)" and "Received/Assigned by"), **2 = A** (digital stamps), **3 = B** (one technician per job order), **4 = A** (Requested Due Date kept as the requester's wish; the clocks follow the targets).

---

## 1. Summary

| | |
|---|---|
| **What** | Staff file job orders for GSU (installation, repair, maintenance) and ICTU (IT). The office head endorses, the AO approves, GSU/ICTU assign a technician, the technician records the work, and the requester confirms. The HRMS records, times, reminds and prints 01F47 Rev 2. |
| **Not in it** | Email, vehicles and trips (Phase 2), per diem (Phase 4), costs and labour hours, inventory, a link to the Requisition Slip (01F32: its number is typed in). |
| **New tables** | 6: `ServiceType`, `PriorityTarget`, `JobOrder`, `JobOrderHold`, `JobOrderAction`, `PMScheduleLine`. Reuses Employee, Section/Unit, roles and OIC, Holiday, notifications, documents, Audit Log, digital stamps. |
| **New role** | None. GSU head = the Supervisor line on General Services. ICTU = the existing ICTU Staff role. |
| **Effort** | About **46–64 h** (my estimate, without email; 38–52 h plus 8–12 h for the PM schedule, DECISION 6 = A). |
| **When** | Build Feb 1 – about Mar 5; 3-week pilot; hospital-wide about Mar 29, after the Sheets tracker freeze. Homepage Stage 3b and later phases move about 1 week. |
| **Decisions open** | None. All decisions 1–8 settled Dec 7, 2026. |

---

## 2. Rules carried over, and which one wins

From the Admin Tracker (in use) unless a newer HRMS decision replaces it.

| Topic | Admin Tracker | HRMS (this plan) |
|---|---|---|
| Approval | AO, COH or OIC | **Kept.** AO approves; the AO's own job order goes to the COH; OIC through the existing OIC screen |
| Office head endorsement | Before AO approval | **Kept.** Emergency: within 1 working day after work starts (Nov 29, C7) |
| IT job orders | Go to HRMU/HRM | **Changed (Nov 29, B6):** go to **ICTU** |
| On hold | Only Medical Equipment Repair pauses the clock | **Changed (Nov 29, C5):** every job's work clock pauses while on hold, with a reason |
| Requester confirmation | Mandatory before closing | **Kept.** Reminders on working days 2 and 5; the office head may confirm instead; never closes by itself |
| Technician notes | Required for High and Emergency | **Kept** |
| Priority targets | Low 48 h / 10 d; Medium 48 h / 5 d; High 24 h; Emergency 4 h | **Kept** (response / completion), HR-editable |
| Service target days | Installation 3/5/5; Repair 1/1/2/3/2/3; Maintenance PM/3/3; IT 2/1/same day/same day/1/2/3/3 | **Kept**, HR-editable. Combined with the priority targets by taking the shorter (DECISION 5 = A) |
| Preventive maintenance | Scheduled date only, 100% compliance | **Kept** (DECISION 6 = A): PM schedule, section 6A |
| Escalation | To the AO at the target, all priorities | **Kept**, in-app, one notice per job (Nov 29, C10) |
| Working days | Holidays excluded | **Kept:** Mon–Fri minus holidays (Dec 7) |
| Reference | JO + 4 digits, reset each January | **Kept:** JO-2027-0001 |
| Approval date | One Date_Approved | **Changed:** each step stamped with name, position, date and time (Dec 7, 2 = A), as on every HRMS form |
| Archive | After 365 days | **Not built.** Nothing is deleted without the owner's go-ahead (CLAUDE.md §13, RA 10173) |
| Offices | 15 codes incl. SEC | HRMS sections; SEC staff are under General Services; Dental is its own section with no head (its job orders go to the AO) |
| Vehicle/driver fields on 01F47 | Planned for Rev 2 | **Dropped** (Nov 29): they belong to Phase 2 |

---

## 3. Who does what

| Action | Who |
|---|---|
| **File** | Any active employee, for their own section or unit (Nov 29: staff may file whether or not the office head is present). The COH and AO may file for their offices. |
| **Endorse** ("Noted by") | **One level up from the filer**, using the existing lookup (`endorsers_for`): the unit head, else the section head, else the AO; the AO's own goes to the COH. One endorsement only (as for group requests), never two. A section head's job order goes to the AO, who endorses and approves in one action. |
| **Approve** | The AO (or OIC); the COH for the AO's own job order. |
| **Receive and assign** | Non-IT: the **GSU head** (Supervisor line on General Services, or OIC). IT: **any ICTU staff member**. Picks one technician (Dec 7, 3 = B). |
| **Do the work** | The assigned technician: active General Services staff (non-IT) or ICTU staff (IT). Starts, puts on hold (reason), resumes, marks done (notes required for High and Emergency). |
| **Change priority** | GSU head / ICTU (at receipt) or the AO (at approval), with a reason; the requester is told; the targets restart. |
| **Extend the ARTA clock** | The AO, once, with a reason and a new date. |
| **Suspend the clock (force majeure)** | An HR Administrator, with a reason. |
| **Confirm** | The requester, or the office head (or OIC) instead. |
| **Reopen** | The requester or the office head, within 7 days of closing, with a reason. |
| **View** | The filer, the requesting office's head, GSU head/technicians (GSU jobs), ICTU (IT jobs), the AO and the COH. **Sensitive IT jobs** (CCTV review, account or password reset): only the requester, office head, ICTU, AO and COH. HR has no special view. |
| **Print** | Anyone who can view it. |
| **Reports** | AO and COH: all. GSU head: GSU jobs. ICTU: IT jobs. Section heads: their own office. |

Existing rules apply: **nobody acts on a job order they filed** (endorse, approve, assign, confirm for someone else); the section/unit visibility rule; a return or rejection needs a remark.

---

## 4. Statuses and flow

```
FILED ──endorse──► ENDORSED ──approve──► APPROVED ──assign──► ASSIGNED ──start──► IN_PROGRESS ⇄ ON_HOLD (reason)
                                                                                       │
                                               CLOSED ◄──confirm── DONE ◄──mark done──┘
  Return (remark) at FILED/ENDORSED/APPROVED → RETURNED → filer edits and resubmits → FILED (route starts again)
  Reject (remark): office head or AO, before work starts → REJECTED (final)
  Cancel: filer, before work starts → CANCELLED
  Reopen: within 7 days of CLOSED → IN_PROGRESS (same technician; GSU head/ICTU may reassign)
```

"Done" plus the requester's confirmation is what closes a job; there is no separate CONFIRMED state (the confirmation stamp and time are kept). That is one status fewer than the Nov 29 list, with nothing lost.

**Emergency path** (Nov 29, C7 and C7a): the requester files and **phones** the technician on duty (the phone call is the real alert; no email). The job goes straight to the GSU head/ICTU and the technician, work may start at once, and the **AO approves afterwards**; the office head endorses within 1 working day. Once work has started the AO cannot reject; the AO may lower the priority with a reason (counted as "Emergency, reclassified"). If the HRMS is down, the call comes first and the job order is filed afterwards with the real call time. Low, Medium and High never start before approval.

**Duplicate warning** (Nov 29, C11): when the same office already has an open job order of the same service type, the filer sees its reference (only if they may open it) and chooses "Continue anyway" or "Cancel".

**Sensitive IT** (Nov 29, C9): the form shows "Never type a password here". A CCTV review needs an incident reference and always goes through AO approval (never the Emergency path).

---

## 5. The two clocks

**Working day** = Monday to Friday minus the holiday table (Dec 7). Hours count calendar hours, because the hour targets (High 24 h, Emergency 4 h) are meant for urgent work.

| Clock | Starts | Stops | Notes |
|---|---|---|---|
| **ARTA clock** (3 working days) | The office head's endorsement, when the AO receives a complete request (DECISION 7 = A; RA 11032 Sec. 9(b)). The office head's time is shown separately on the report | The AO's approve, return or reject | One extension by the AO with a reason; force-majeure suspension by HR with a reason; never "deemed approved". BDH's own standard for an internal service (RA 11032 covers frontline services to citizens; IRR Rule IV, Sec. 1). |
| **Response** (priority hours) | Approval (Emergency: the call/filing time) | Assignment by GSU head/ICTU | |
| **Completion**: the shorter of the priority target and the service-type target (DECISION 5 = A) | Approval (Emergency: the call/filing time) | Marked done | Paused while on hold; the days held are excluded from on-time rates. |

**Requested Due Date** (Dec 7, 4 = A): kept on the form and printed as the requester's wish. If it falls before the completion target allows, the form suggests a higher priority; the clocks still follow the targets.

---

## 6. Data (reusing existing tables)

- `ServiceType`: category (Installation / Repair / Maintenance / IT Service), name, target_days (or same_day), receiving office (GSU or ICTU), sensitive (yes/no), active. HR Administrator keeps it; loaded from the Admin Tracker list. The IT names match the 01F47 boxes.
- `PriorityTarget`: priority, response_hours, completion_hours or completion_days. HR Administrator keeps it.
- `JobOrder`: reference (JO-YYYY-0001), filer, requesting section/unit, service_type, others_text (IT "Others (specify)"), priority, requested_due_date, location, equipment_asset, details, incident_ref (CCTV), call_received_at (Emergency), status, technician (one), work_done/technician notes, materials (text), requisition_no (text), the step timestamps, response/completion/ARTA due dates, extension (once: reason, new date), clock suspension (reason), reclassified flag, reopen count.
- `JobOrderHold`: job, started, ended, reason.
- `JobOrderAction`: the same log pattern as every other request (actor, acting capacity incl. OIC, action, remark, time). Feeds the stamps, the History table and the Audit Log (module "Job Order").
- Attachments (a photo of the broken item): the existing documents app, same file rules (PDF/JPG/PNG, 10 MB, 5 files). Optional.

### 6A. Preventive maintenance schedule (DECISION 6 = A)

- `PMScheduleLine`: what (equipment or area, free text), where (location), office (section/unit where it is), service type (Maintenance - Preventive, or an IT type such as Data Backup), receiving office (GSU or ICTU), frequency (monthly, quarterly, every 6 months, yearly), next date, active. No asset register: the item is typed in, as on 01F47.
- **Kept by** the GSU head (GSU lines) and ICTU staff (IT lines). Every add, change, switch-off and generated job order is logged (Audit Log module "Job Order"). Lines are switched off, never deleted.
- **The AO approves the schedule** (DECISION 8 = A): each new line and each change to what, where or how often goes to the AO once; a line acts only once approved.
- **On its date** the daily job creates a job order from the approved line: "From the PM schedule", requesting office = the line's office, priority Low, due = the scheduled date, status **Approved** (stamp "Approved (PM schedule line, <date>)"), straight to the GSU head / ICTU. The next date moves forward by the frequency.
- The office where the equipment is confirms the work (office head or any of its staff who may confirm, as for other job orders).
- **Compliance** (Admin Tracker rule, "scheduled date only"): a PM job counts as compliant when it is marked done **on or before its scheduled date**; on hold does not move the date. Report: PM due, done on time, done late, not done, compliance %.
- **Before go-live** GSU and ICTU enter their schedule. If GSU has no written PM schedule today, it has to be drawn up first; without it the compliance figure measures nothing.

---

## 7. Notifications (in-app only)

| When | Who |
|---|---|
| Filed | The office head (or OIC) who endorses |
| Endorsed | The AO (or COH / OIC) |
| Approved, or Emergency filed | GSU head or ICTU staff; for Emergency also the technician on duty (if the GSU head named one) and the AO |
| Assigned | The technician; the requester (information) |
| Returned / rejected | The filer, quoting the remark |
| On hold / resumed / priority changed | The requester |
| Done | The requester and office head: "Please confirm" |
| Confirmation reminder | Working days 2 and 5 after Done, to the requester and office head |
| Target passed | One notice per job to the AO and the GSU head / ICTU; plus an "Overdue job orders" card on the AO's Home |
| PM job order created | The GSU head or ICTU, and the office where the equipment is (information) |

No "waiting for your action" reminders beyond these (the Approvals counts already show them).

---

## 8. Screens and menu

- **New menu group "Services"** (card page), after My Requests: My Job Orders, New Job Order, Job Order Queue (GSU head, technicians, ICTU), Job Order Report (scoped). The Vehicle Request and Trips cards join it in Phase 2.
- **Approvals** gains a "Job Orders" card with the waiting count (endorse and approve steps).
- **Home:** the AO's "Overdue job orders" card; the requester's open job orders appear in My Requests on Home with the stage wording ("Waiting: Office Head", "Waiting: AO", "Assigned to GSU", "In progress", "On hold", "Waiting for your confirmation").
- **HR Settings:** Service Types and Priority Targets (HR Administrator).
- **Services → PM Schedule** (GSU head, ICTU; AO and COH view): the schedule lines, next dates and the generated job orders.
- **New Job Order page** (revised Dec 7 after the owner's review: less empty space, clear sections). Four numbered sections, each in its own card: (1) Requesting office, with the optional Requested Due Date beside it; (2) Type of Service, as four tiles in one row (Installation, Repair, Maintenance, IT Service, each with a one-line hint), then the service list for that type with its target shown beside it, and the duplicate warning under it; (3) Priority, as four tiles with each priority's targets written on the tile (Emergency in red, "also phone the technician"); the Requested Due Date hint sits under the tiles; (4) Details of Work: Location and Equipment side by side, Details and the optional photo full width. The route is shown at the top (You → Office Head → AO → GSU/ICTU → You confirm) and a bar at the bottom repeats the choice and the due date beside "File job order". Tiles are real radio buttons (keyboard and screen readers work); on a phone they fold to two per row and every field is one column.
- Job order page: details, the two clocks (due dates and on-time state), on-hold history, attachments, History table, and the buttons for whoever may act now.

Mock-ups: `docs/plan-job-order/mock_new_job_order.png` (desktop), `mock_new_job_order_phone.png` (phone), `mock_job_order_page.png`.

---

## 9. Printed form: BDH-ADM-AO-01F47 Rev 2

Built from BDH's own Word file (`BDHADMAO01F47_JOB_ORDER_FORM_Rev_2026.docx`, Rev 1, March 2026), filled in as it is, like F59 and the Travel Order. The official file keeps two copies on one A4 page; the printout does the same.

**Changes in Rev 2** (to go through document control; the HRMS prints whatever the approved file shows):
1. **Add "Noted by (Office Head)"** and **"Received/Assigned by (GSU Head / ICTU)"** to the signature band (Dec 7, 1 = A).
2. Fix "Use Account" → "User Account" and "concer" → "concern"; the second copy's "Please check the specific IT concern" line goes on both copies.
3. The signature lines become **digital stamps** (Dec 7, 2 = A): Requested by, Noted by, Approved, Received/Assigned by, Performed by (technician), and the requester's confirmation ("I hereby confirm that the work requested has been completed and inspected"). Steps not reached print PENDING; a returned or rejected job prints the red banner with the remark.
4. Revision box: Rev 2, January 2027. Form code unchanged (BDH-ADM-AO-01F47). **Approved by the owner, effective Jan 1, 2027 (Dec 8).**

**Field mapping:** Order Number = JO reference; Date Requested = filing date; Department = requesting section/unit; Requestor Name; Requested Due Date; Priority, Type of Service and IT service boxes ticked from the record; Location; Equipment/Asset; Details of Work; Job Status ("Pending/On-Hold" while open, "Completed" once done, "Cancelled" if cancelled); Reason for pending/on-hold = the latest hold reason; Technician Notes; Date Performed = work started; Date Completed = marked done. Footer: "BDH HRMS | JO-2027-0001 | printed <date>". Names in capitals (FIRST M. LAST), as on BDH forms.

Mock-up (made-up names): `docs/plan-job-order/mock_01F47_rev2.png`.

---

## 10. Report

Monthly Job Order report (Excel and PDF), scoped as in section 3: counts by office, service type and priority; ARTA on-time rate; response and completion on-time rates (hold days excluded); open and overdue; on hold with reasons; done but not confirmed; Emergency and "Emergency, reclassified"; preventive maintenance compliance (section 6A); office-head time to endorse, shown apart from the ARTA clock (DECISION 7 = A). No individual technician ranking.

---

## 11. Cutover and pilot

1. Pilot 3 weeks: Nursing, Laboratory and HR file; GSU and ICTU receive. The Sheets tracker stays live for everyone else.
2. Hospital-wide: the Sheets tracker freezes on a Friday; open job orders are re-filed in the HRMS on the Monday, with the old JO number in the details. No import (owner, Nov 29).
3. The frozen Sheets file stays read-only as the record of earlier job orders.

---

## 12. Tests (made-up data only)

- Full route: file → endorse (unit head) → approve (AO) → assign (GSU head) → start → hold (reason) → resume → done (notes for High) → confirm → closed.
- Next level up: unit head's job order to the section head; section head's to the AO (endorse and approve in one); AO's to the COH; Dental to the AO.
- Nobody acts on their own job order at any step, OIC included.
- IT job orders go to ICTU; any ICTU staff can assign; non-IT never reach ICTU and IT never reach GSU.
- Sensitive IT hidden from HR, GSU and others; "Never type a password" shown; CCTV needs an incident reference and cannot use the Emergency path.
- Emergency: work starts before approval; the AO cannot reject after work started (reclassify only); the office head endorses afterwards.
- One technician only; the GSU head may reassign; a technician sees only jobs assigned to them plus the GSU queue if they are the head.
- Completion due = the shorter of the two targets; ARTA clock starts at endorsement, the office head's time reported apart.
- PM schedule: a line creates one job order on its date (never twice), the next date moves by the frequency, a switched-off line creates nothing, compliance = done on or before the scheduled date, only the GSU head / ICTU keep their own lines.
- Clocks across a weekend and a holiday; on hold pauses the work clock; one ARTA extension only; force-majeure suspension; never deemed approved.
- Requested Due Date earlier than the target shows the priority hint and does not change the clocks.
- Confirmation reminders on working days 2 and 5; the office head may confirm; no automatic closing; reopen within 7 days only.
- Duplicate warning shows a reference only to people allowed to open it.
- Escalation sends one notice per job; the AO's Home card lists overdue jobs.
- Printout: both copies, stamps per step, PENDING for steps not reached, red banner when returned/rejected, boxes ticked correctly, white in dark mode.
- Report scope per role; Excel matches the screen.

---

## 13. Decisions

**Settled Dec 7, 2026 (owner):** 5 = A (shorter of the two targets), 6 = A (build the PM schedule), 7 = A (ARTA clock from the office head's endorsement).

**DECISION 8 (settled Dec 7, 2026: A): how a job order from the PM schedule is approved**
A PM job order is planned work, created by the system on a date; running each one through the office head and the AO adds dozens of approvals a month for work already agreed.
- OPTION A: the AO **approves the schedule** (each new line and each change to a line goes to the AO once). Job orders created from an approved line start at **Approved** and go straight to the GSU head / ICTU; the stamps show "Approved (PM schedule line, <date>)".
- OPTION B: every PM job order follows the normal route (office head, then AO).
- RECOMMENDED: **A.** The approval stays human and recorded, once per line instead of once per job. Any change to what, where or how often goes back to the AO.

---

## 14. What I need from you

2. **01F47 Rev 2 through document control** (DICR) with the changes in section 9, and its effective date. The HRMS can be built and tested on the draft; it goes live only with the approved file.
3. Confirm with **GSU** the current service-type list and targets (from the Admin Tracker), and get GSU's (and ICTU's) preventive maintenance schedule: what, where, how often. If none is written down, ask GSU to draw one up before the pilot.
4. Confirm with **ICTU** that every ICTU staff member has an HRMS account with the ICTU Staff role, and with the **GSU head** that every technician has an active account under General Services.
5. Pick the pilot offices (proposed: Nursing, Laboratory, HR filing; GSU and ICTU receiving) and the freeze Friday for the Sheets tracker.
6. A written "build Phase 1" go-ahead after go-live.

**Approved plan, decisions and build go-ahead are recorded here when given.**
