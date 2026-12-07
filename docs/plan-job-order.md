# Plan: Job Order module (Phase 1), Job Order only

**Design plan, no code.** Dec 7, 2026. Branch `plan-job-order` (docs only, from `fix-r3-2a` at ce35a5b). Built after go-live, from Feb 1, 2027, and only on the owner's written "build" go-ahead. Mock-ups use made-up names only (`docs/plan-job-order/`).

**What changed from the Nov 29 plan** (`plan-hrms-refresh-admin-modules`, section "Job Order"):
- Phase 1 is **Job Order only**. Email is out of Phase 1 and stays a later item for the whole HRMS (owner, Dec 7, Option A). Nothing for email is built now.
- A working day is **Monday to Friday minus the holiday table** (owner, Dec 7, Option A), matching the IRR's definition: "a day where officers and employees are required to render work".
- The starting lists (service types, target days, priority targets) come from the **Sheets Admin Tracker**, which is in use today (owner, Dec 7). Where the Nov 29 HRMS decisions are newer, they win (section 2).
- Form decisions (owner, Dec 7): **1 = A** (Rev 2 adds "Noted by (Office Head)" and "Received/Assigned by"), **2 = A** (digital stamps), **3 = B** (one technician per job order), **4 = A** (Requested Due Date kept as the requester's wish; the clocks follow the targets).

---

## 1. Summary

| | |
|---|---|
| **What** | Staff file job orders for GSU (installation, repair, maintenance) and ICTU (IT). The office head endorses, the AO approves, GSU/ICTU assign a technician, the technician records the work, and the requester confirms. The HRMS records, times, reminds and prints 01F47 Rev 2. |
| **Not in it** | Email, vehicles and trips (Phase 2), per diem (Phase 4), costs and labour hours, inventory, a link to the Requisition Slip (01F32: its number is typed in). |
| **New tables** | 5: `ServiceType`, `PriorityTarget`, `JobOrder`, `JobOrderHold`, `JobOrderAction`. Reuses Employee, Section/Unit, roles and OIC, Holiday, notifications, documents, Audit Log, digital stamps. |
| **New role** | None. GSU head = the Supervisor line on General Services. ICTU = the existing ICTU Staff role. |
| **Effort** | About **38–52 h** (my estimate, without email). |
| **When** | Build Feb 1 – about Feb 26; 3-week pilot; hospital-wide about Mar 22, after the Sheets tracker freeze. |
| **Decisions open** | 5, 6 and 7 (section 13). |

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
| Service target days | Installation 3/5/5; Repair 1/1/2/3/2/3; Maintenance PM/3/3; IT 2/1/same day/same day/1/2/3/3 | **Kept**, HR-editable. How they combine with the priority targets: DECISION 5 |
| Preventive maintenance | Scheduled date only, 100% compliance | **DECISION 6** |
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
| **ARTA clock** (3 working days) | DECISION 7 | The AO's approve, return or reject | One extension by the AO with a reason; force-majeure suspension by HR with a reason; never "deemed approved". BDH's own standard for an internal service (RA 11032 covers frontline services to citizens; IRR Rule IV, Sec. 1). |
| **Response** (priority hours) | Approval (Emergency: the call/filing time) | Assignment by GSU head/ICTU | |
| **Completion** (DECISION 5) | Approval (Emergency: the call/filing time) | Marked done | Paused while on hold; the days held are excluded from on-time rates. |

**Requested Due Date** (Dec 7, 4 = A): kept on the form and printed as the requester's wish. If it falls before the completion target allows, the form suggests a higher priority; the clocks still follow the targets.

---

## 6. Data (reusing existing tables)

- `ServiceType`: category (Installation / Repair / Maintenance / IT Service), name, target_days (or same_day), receiving office (GSU or ICTU), sensitive (yes/no), active. HR Administrator keeps it; loaded from the Admin Tracker list. The IT names match the 01F47 boxes.
- `PriorityTarget`: priority, response_hours, completion_hours or completion_days. HR Administrator keeps it.
- `JobOrder`: reference (JO-YYYY-0001), filer, requesting section/unit, service_type, others_text (IT "Others (specify)"), priority, requested_due_date, location, equipment_asset, details, incident_ref (CCTV), call_received_at (Emergency), status, technician (one), work_done/technician notes, materials (text), requisition_no (text), the step timestamps, response/completion/ARTA due dates, extension (once: reason, new date), clock suspension (reason), reclassified flag, reopen count.
- `JobOrderHold`: job, started, ended, reason.
- `JobOrderAction`: the same log pattern as every other request (actor, acting capacity incl. OIC, action, remark, time). Feeds the stamps, the History table and the Audit Log (module "Job Order").
- Attachments (a photo of the broken item): the existing documents app, same file rules (PDF/JPG/PNG, 10 MB, 5 files). Optional.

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

No "waiting for your action" reminders beyond these (the Approvals counts already show them).

---

## 8. Screens and menu

- **New menu group "Services"** (card page), after My Requests: My Job Orders, New Job Order, Job Order Queue (GSU head, technicians, ICTU), Job Order Report (scoped). The Vehicle Request and Trips cards join it in Phase 2.
- **Approvals** gains a "Job Orders" card with the waiting count (endorse and approve steps).
- **Home:** the AO's "Overdue job orders" card; the requester's open job orders appear in My Requests on Home with the stage wording ("Waiting: Office Head", "Waiting: AO", "Assigned to GSU", "In progress", "On hold", "Waiting for your confirmation").
- **HR Settings:** Service Types and Priority Targets (HR Administrator).
- Job order page: details, the two clocks (due dates and on-time state), on-hold history, attachments, History table, and the buttons for whoever may act now.

Mock-ups: `docs/plan-job-order/mock_new_job_order.png`, `mock_job_order_page.png`.

---

## 9. Printed form: BDH-ADM-AO-01F47 Rev 2

Built from BDH's own Word file (`BDHADMAO01F47_JOB_ORDER_FORM_Rev_2026.docx`, Rev 1, March 2026), filled in as it is, like F59 and the Travel Order. The official file keeps two copies on one A4 page; the printout does the same.

**Changes in Rev 2** (to go through document control; the HRMS prints whatever the approved file shows):
1. **Add "Noted by (Office Head)"** and **"Received/Assigned by (GSU Head / ICTU)"** to the signature band (Dec 7, 1 = A).
2. Fix "Use Account" → "User Account" and "concer" → "concern"; the second copy's "Please check the specific IT concern" line goes on both copies.
3. The signature lines become **digital stamps** (Dec 7, 2 = A): Requested by, Noted by, Approved, Received/Assigned by, Performed by (technician), and the requester's confirmation ("I hereby confirm that the work requested has been completed and inspected"). Steps not reached print PENDING; a returned or rejected job prints the red banner with the remark.
4. Revision box: Rev 2, date to be set by document control. *Form code unchanged (BDH-ADM-AO-01F47); effective date to be confirmed.*

**Field mapping:** Order Number = JO reference; Date Requested = filing date; Department = requesting section/unit; Requestor Name; Requested Due Date; Priority, Type of Service and IT service boxes ticked from the record; Location; Equipment/Asset; Details of Work; Job Status ("Pending/On-Hold" while open, "Completed" once done, "Cancelled" if cancelled); Reason for pending/on-hold = the latest hold reason; Technician Notes; Date Performed = work started; Date Completed = marked done. Footer: "BDH HRMS | JO-2027-0001 | printed <date>". Names in capitals (FIRST M. LAST), as on BDH forms.

Mock-up (made-up names): `docs/plan-job-order/mock_01F47_rev2.png`.

---

## 10. Report

Monthly Job Order report (Excel and PDF), scoped as in section 3: counts by office, service type and priority; ARTA on-time rate; response and completion on-time rates (hold days excluded); open and overdue; on hold with reasons; done but not confirmed; Emergency and "Emergency, reclassified"; preventive maintenance compliance (if DECISION 6 = A). No individual technician ranking.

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
- Clocks across a weekend and a holiday; on hold pauses the work clock; one ARTA extension only; force-majeure suspension; never deemed approved.
- Requested Due Date earlier than the target shows the priority hint and does not change the clocks.
- Confirmation reminders on working days 2 and 5; the office head may confirm; no automatic closing; reopen within 7 days only.
- Duplicate warning shows a reference only to people allowed to open it.
- Escalation sends one notice per job; the AO's Home card lists overdue jobs.
- Printout: both copies, stamps per step, PENDING for steps not reached, red banner when returned/rejected, boxes ticked correctly, white in dark mode.
- Report scope per role; Excel matches the screen.

---

## 13. Decisions for the owner (one batch)

**DECISION 5: completion target when the priority and the service type give different times**
The tracker has both: priority (Low 10 days, Medium 5 days, High 24 h, Emergency 4 h) and service type (e.g. Electrical repair 1 day, Network same day).
- OPTION A: the **shorter** of the two. A Low electrical repair is due in 1 day; a High job is due in 24 h even if its service type allows 3 days.
- OPTION B: the service type for Low and Medium, the priority for High and Emergency.
- RECOMMENDED: **A.** One rule, never later than either target. (In practice A and B give the same dates for the current lists; A stays right if HR later edits a number.)

**DECISION 6: preventive maintenance**
The tracker measures PM against a schedule ("scheduled date only, 100% compliance"). That needs a PM schedule (what, where, how often), which is a feature in itself.
- OPTION A: build a simple PM schedule (equipment/area, frequency, next date); the HRMS creates the job order on its date and the report shows compliance. About +8–12 h.
- OPTION B: PM job orders are filed like any Maintenance job; no schedule or compliance figure in Phase 1. Revisit after the pilot.
- RECOMMENDED: **B** for Phase 1. Ask GSU first whether a written PM schedule exists today; without one, the compliance figure would measure nothing.

**DECISION 7: when the ARTA clock starts**
RA 11032 Sec. 9(b) counts from receipt of the complete request. The office head's endorsement comes before the AO.
- OPTION A: from **endorsement** (the AO receives a complete request). The office head's time is shown separately on the report.
- OPTION B: from **filing** (Nov 29 summary wording). The AO's 3 days include time the request sat with the office head.
- RECOMMENDED: **A.** It measures the office that is actually acting, and an office head's delay stays visible instead of being charged to the AO.

---

## 14. What I need from you

1. Answers to DECISIONS 5, 6 and 7.
2. **01F47 Rev 2 through document control** (DICR) with the changes in section 9, and its effective date. The HRMS can be built and tested on the draft; it goes live only with the approved file.
3. Confirm with **GSU** the current service-type list and targets (from the Admin Tracker), and whether a PM schedule exists (DECISION 6).
4. Confirm with **ICTU** that every ICTU staff member has an HRMS account with the ICTU Staff role, and with the **GSU head** that every technician has an active account under General Services.
5. Pick the pilot offices (proposed: Nursing, Laboratory, HR filing; GSU and ICTU receiving) and the freeze Friday for the Sheets tracker.
6. A written "build Phase 1" go-ahead after go-live.

**Approved plan, decisions and build go-ahead are recorded here when given.**
