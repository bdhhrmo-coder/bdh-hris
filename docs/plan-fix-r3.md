# Plan: fix-r3 (owner request, Mon Dec 7, 2026)

PLAN ONLY. No code and no migration until the owner approves. Made-up data only.

## 0. Starting point

| Fact | Finding |
|---|---|
| Branch asked for as the base | `fix-r2` = 32a0ef2. `fix-r3` was created from it (this file is its only change). `fix-r2` itself is unchanged. |
| What the test PC runs | **Not `fix-r2`.** Since 10:58 AM today, Dec 7, the test PC runs `pm-finality-rev2` = 4331cb9. That branch holds all of `fix-r2` plus the homepage (Stages 1, 2, extras, 3a), HR Documents, the PMS privacy notice and the R7/X10 finality rule. |
| Code read for this plan | `pm-finality-rev2` (4331cb9). The routing code is the same in `fix-r2`. The home-page "My Requests" and "Now with" parts exist only in the newer branch. |
| Data looked at | The test PC database, read-only, counts only, no names. The behaviour was rebuilt on a local copy with made-up accounts. |

## 1. Item 1: test round 2

All tests are finished and all passed on `fix-r2`. No work needed. `fix-r2` stays unmerged until the owner decides.

## 2. Item 2: routing and status of Nursing Service requests

### 2a. Today's routing (as built)

"Supervisor step" means the person one level above the filer (`leave/permissions.py endorsers_for`):
- the unit head, when the filer's unit has one;
- otherwise the section-wide Supervisor (in Nursing, the Chief Nurse);
- otherwise the AO; and the COH for the AO's own request.

Two-level endorsement (unit head, then Chief Nurse) happens only when the filer's unit has a unit head **and** the section has a section-wide Supervisor (`needs_unit_step`).

| Request type | Nurse, unit has a unit head | Nurse, unit has no unit head (or no unit on record) | Unit head's own | Chief Nurse's own | Supervisor of a non-nursing section | Non-nursing staff |
|---|---|---|---|---|---|---|
| Leave (COSP) | Unit head → Chief Nurse → HR → AO → COH approves | Chief Nurse → HR → AO → COH | Chief Nurse → HR → AO → COH | AO → HR → AO* → COH | AO → HR → AO* → COH | Section head → HR → AO → COH |
| Leave (regular) | Unit head → Chief Nurse → HR records → AO reviews → COH recommends → Capitol | Chief Nurse → … | Chief Nurse → … | AO → … | AO → … | Section head → … |
| CTO use | Same as COSP leave | same | same | same | same | same |
| CTO claim | Supervisor/Unit Head step → Chief Nurse step → HR → AO → COH (the route is stored on the claim) | Chief Nurse → HR → AO → COH | Chief Nurse → … | AO → … | AO → … | Section head → … |
| Overtime (group request; employees never file it) | **One endorsement only**: unit head(s) **or** Chief Nurse, whoever acts first (when the Supervisor files it) → HR → AO → COH. Unit head files: Chief Nurse → HR → AO → COH. HR files: AO → COH. AO files: COH | – | – | – | – | – |
| Exchange of Duty | Partner consent → unit head (both unit heads, either order, if cross-unit) → Chief Nurse → HR → AO → COH | consent → Chief Nurse → … | consent → Chief Nurse → … | consent → AO → … | consent → AO → … | consent → section head → … |
| Official Business (Travel Order) | Unit head → Chief Nurse → HR → AO → COH recommends → Capitol (HR records) | Chief Nurse → … | Chief Nurse → … | AO → … | AO → … | Section head → … |
| Local Official Errand | Unit head → Chief Nurse → AO approves | Chief Nurse → AO | Chief Nurse → AO | AO (approves in one step) | AO | Section head → AO |
| Attendance correction (formal) | **No Supervisor step**: ICTU or HR validates (by reason) → AO approves | same | same | same | same | same |
| Attendance correction (minor) / undertime | HR Processor files → HR Administrator approves (an HR Administrator who files it approves it at once). There is **no undertime request**: undertime goes through a minor correction. | same | same | same | same | same |
| Out-on-Pass (not in use until Jan 11, 2027) | **Single level**: unit head, else Chief Nurse → AO approves | Chief Nurse → AO | Chief Nurse → AO | AO | AO | Section head → AO |

\* When the person at the AO step filed the request, the COH takes that step.

**Where "Unit Head or Chief Nurse" comes from.** It is a **rule worked out from data**, not an approver picked for each employee. Two pieces of data decide it:
1. **Role lines.** A Supervisor line scoped to a Unit makes a unit head; one scoped to a Section makes a section head (the Chief Nurse). The System Administrator keeps these on User Accounts and Roles.
2. **The filer's unit membership.** HR keeps this on the employee record or the verified Assignment History.

Nothing is stored on the request except for CTO claims, so the step is worked out again each time a page opens.

**Why staff see "either the Unit Head or the Chief Nurse":**
- Group requests (OT, Travel, OB filed for a group) have a **single** endorsement that either one may give.
- Out-on-Pass is single level by design.
- A unit with no unit head, or a nurse with no unit on record, goes straight to the Chief Nurse.
- A unit head's own request goes to the Chief Nurse.

**Test PC data (counts only):**
- 10 active Nursing staff. **1 has no unit on record**, so that person goes straight to the Chief Nurse.
- **2 people hold a section-wide Supervisor line for Nursing**, so both act as "Chief Nurse".
- Pediatric has **2** unit-head lines; ER has 1.
- 4 units have no unit head and no staff.
- The live server could not be checked (out of bounds). The same pattern there would explain part of the observation.

### 2b. Does a Chief Nurse role exist?

**No.** The roles are Employee, Supervisor, HR Processor, HR Administrator, AO, COH, System Administrator and ICTU Staff (`accounts/models.py`). Per the owner decision of 2026-10-27, "Chief Nurse" is a **Supervisor line scoped to the Nursing section**, and a unit head is a Supervisor line scoped to a unit.

What may look like a separate role:
- the help text on User Accounts and Roles ("Chief Nurse or any section head: Supervisor + Section");
- the Data Import note;
- the CTO-claim step named **"Chief Nurse"** (`cto/models.py STEP_CHIEF_NURSE`). This is only a step name inside CTO claims and OT, not a role.

So nothing needs to be created. What is mixed together is the **wording**: one step is called "Supervisor / Unit Head", "Supervisor", "Section Head" or "Chief Nurse" depending on the screen.

### 2c. Why "Submitted"

The status is stored per request type, and **its text is the same for every viewer** (Employee, Unit Head, Chief Nurse, HR, AO, COH).
- **"Submitted"** means "waiting at the first Supervisor step". The text never says whose step that is: the unit head's, or the Chief Nurse's when there's no unit head.
- After the unit head acts, the status is "Endorsed by Unit Head", and only then can the Chief Nurse act.
- The approver is **not stored**. It is worked out from the rules above, and it **can be shown** without storing anything. The new home page already does this for the employee only, in "My Requests" ("Now with: Unit Head / Section Head / HR / AO / COH").

Other wording problems found:
- The Home "Pending requests I handle" list shows the raw status. A regular leave reads "Processed by HR" there but "Recorded and verified by HR" on its own page.
- CTO claims show "Pending approval" plus a step column; every other type shows a status.

### 2d. Options

**OPTION A: clear stage labels and a short routing trail, no new role (recommended).**
- One wording scheme for every request type, worked out with the same rules that decide who may act (display only; no stored value changes):
  - "Waiting: Unit Head"
  - "Endorsed by Unit Head, waiting: Chief Nurse" ("Section Head" outside Nursing)
  - "Waiting: HR", "Waiting: AO", "Waiting: COH"
  - "For Capitol approval", "Approved", "Returned to employee", "Disapproved" (see DECISION 3)
- **No clash with Home:** the Home tile stays "Returned to me" (the employee's own count); the status reads "Returned to employee".
- **Trail:** the existing action history on each request page, shortened to one line per step: who acted, what they did, when.
- **Screens:** Approvals queues, the request pages, My Requests, the Home pending lists and the Dashboard lists.
- **Effort:** 14–20 h.

**OPTION B: a separate Chief Nurse role.** What changes:
- a new role code and a migration converting today's section-wide Nursing Supervisor lines;
- every routing helper (`endorsers_for`, `second_endorsers_for`, `needs_unit_step`, `_section_level_endorsers`, `is_supervisor_of`, group-request filing, the Out-on-Pass and CTO-claim routes, Performance raters);
- the menu flags, visibility scopes and Home cards;
- OIC handling (who may cover a Chief Nurse; COSP is barred);
- the admin form and Data Import;
- about 40 test files.
- **Risk:** the 2 test accounts holding the Nursing section line must be re-created as the new role, and every Nursing request in flight changes hands mid-route.
- **Effort:** 35–50 h.
- **It does not fix the "Submitted" wording**, which is the actual complaint.

**Recommendation: A.** The idea of a separate role is **heavier than needed and misses the cause**. The Chief Nurse already acts as a distinct level; what is missing is a label that says whose step it is. Option B adds risk across every module for no change in what people see.

### 2e. Visibility

**Today:**
- On Home → "Pending requests I handle", a Chief Nurse **already** sees every pending request of the Nursing section, including those waiting at a unit head: filed date, request type, employee name and status ("Submitted").
- A Supervisor of the employee can also open the full request page by direct link at any stage (`can_view_application`, `viewing=True`), although no link points there for requests not at her step.
- Medical certificates and other confidential attachments open only for the owner, HR and the System Administrator, whatever the stage.

**So:**
- "Stage only" (name, type, dates, current stage) is **not** new exposure: it relabels a list she already has.
- "Full request" would add a link to reasons that she can technically reach by URL today. Linking it widens practical exposure. See DECISION 4.

### 2f. Approved routing chains

The table in 2a is what is built, from the owner decisions recorded in CLAUDE.md. Nothing here changes who approves what.

These chains differ from one another and need the owner's confirmation against the written policy (see DECISION 5):
- Out-on-Pass: single level.
- Group requests: one endorsement.
- Formal attendance correction: no Supervisor step.
- Local Official Errand: the AO approves.

We have no written policy text for the leave or CTO chains, so none is assumed.

## 3. Item 3: "Returned by the Capitol"

### 3a. Every place it appears

| Place | Text |
|---|---|
| Leave request page, HR box "Record the Capitol's decision" (`leave/templates/leave/leave_detail.html`) | Help: "Use only when the Capitol returns or rejects this leave. The leave days are given back automatically…"; buttons **"Returned by the Capitol"**, "Rejected by the Capitol" |
| Leave history line (`leave/models.py LeaveApplicationAction.LABELS`) | "Returned by the Capitol (recorded by HR)", "Rejected by the Capitol (recorded by HR)" |
| Status chip after it (every leave list, queue, My Requests, Home) | "Returned for correction". On Home it counts in **"Returned to me"**, and My Requests shows "You (returned for correction)". |
| Employee notification (`leave/notifications.py`) | "Your … application was returned by the Capitol (the leave days were given back). Remark: …" |
| Leave queue help, "Regular leave for Capitol approval" (`leave_queue.html`) | "If the Capitol returns or rejects one, open it and record that…" |
| Actor names (`accounts/processors.py`) | "Recorded by <name>" |
| Audit Log | Shows the raw code **"capitol_return"** (no readable label: a small bug) |
| Dashboard | Counted with returned/rejected |
| Printing (CSC Form No. 6) | Refused afterwards: "A returned, rejected or cancelled application cannot be printed." |
| Tests | `leave/tests.py` (5), `accounts/test_processors.py` (3) |

### 3b. What it really means

The stored meaning **is "returned"**:
- the status becomes RETURNED, so the employee can correct and resubmit;
- **the leave days are given back** (`_restore_credits`);
- the employee is told it was returned.

**The HRMS has no way to record that the Capitol approved a leave.** A regular leave stays "For Capitol approval" for good.

The most likely cause of the complaint: when the signed form comes back from the Capitol approved, HR clicks the only button that fits ("Returned by the Capitol"). That marks an **approved** leave as returned **and gives the days back**.
- On the test PC this button was used once (Nov 23; the employee then cancelled).
- The live server could not be checked. HR should list live regular leaves with a "Returned by the Capitol" history line and check each one.

**A label-only rename is therefore wrong.** It would make returned leave look approved while still giving the days back. Proposed instead (DECISION 6):
- **ADD** an HR action **"Approved by the Capitol"** (remark optional, the date the form came back required). It shows "Approved by the Capitol"; days stay deducted (they were taken at the HR step); the employee is told; the form stays printable.
- **Relabel only** (stored codes kept): "Returned by the Capitol" → **"Returned by the Capitol for correction"**; "Rejected by the Capitol" → **"Disapproved by the Capitol"**.
- HR then picks one of three buttons and types a remark for the two negative ones (as today).

### 3c–e. Limits

- Old records and the Audit Log keep their stored codes; only display text changes.
- **No balance rule changes:** days are deducted when HR records and verifies (unchanged) and given back on a Capitol return or disapproval (unchanged).
- **COSP leave is not affected:** the Capitol buttons appear only on regular-route leave in "For Capitol approval".

## 4. Item 4: approved attendance corrections for HR

### 4a. What exists

- An approved correction (minor or formal) **overwrites** that day's attendance record with the corrected times and the note "Corrected via … request #N". **The earlier entry is not kept.**
- HR's correction queue lists only requests **waiting** for action. After approval, HR can open a request only by its link; there is **no list or report of approved corrections**.
- The employee already sees the corrected days in **My Attendance** (their records plus their correction requests).
- There is no "cancelled after approval" state for corrections, so nothing needs deciding there.
- The test PC has no corrections yet.

### 4b. Baseline (proposed)

- A read-only page, **"Approved Attendance Corrections"**, for HR Administrator and HR Processor only, under HR Records.
- **Filters:** corrected-date range (default the current month), unit, employee.
- **Columns:** employee, unit, corrected date, earlier entry (see DECISION 9), corrected entry, short reason, final approver, approval date.
- Print and Excel. Approved only. No notification, no email.
- The page **prepares and shows**; HR still verifies and posts to the official daily time record.
- **No access change** for other roles.

Mock-ups (made-up data, 1366×768): `docs/plan-fix-r3/item4_mockup_light.png`, `item4_mockup_dark.png`.

## 5. KEEP / MODIFY / REMOVE / ADD

| | What |
|---|---|
| KEEP | All routing, who may act, OIC rules, stored statuses, leave balances and deduction timing, the Supervisor role with Section/Unit scope, the employee's My Attendance, access rules |
| MODIFY | Status display text for all request types (Option A wording); the Home pending list uses the same text as each request page; the Capitol "return" and "reject" button and history labels; the Audit Log label for the Capitol actions |
| REMOVE | Nothing |
| ADD | One shared "current stage" helper (from the homepage "Now with" logic) and a short trail; the HR action "Approved by the Capitol"; the "Approved Attendance Corrections" page with print and Excel; (if DECISION 9 = A) the earlier entry saved on each correction line at approval |

## 6. Tests (to be written with the build)

- **Status text at each step, per viewer** (Employee, Unit Head, Chief Nurse, HR, AO, COH), for leave (COSP and regular), CTO use, CTO claim, OT group, Exchange (same unit and cross-unit), OB, errand, formal and minor corrections. Include a unit with and without a unit head, and a nurse with no unit.
- **No access change:**
  - the same people may act at each step before and after the change;
  - the Chief Nurse sees no new page or field beyond what DECISION 4 allows;
  - confidential documents unchanged.
- **Item 3:**
  - the new labels on the leave page, history, notification, queue help, Audit Log and Home;
  - "Approved by the Capitol" keeps days deducted, keeps the form printable and sends no credits back;
  - the return and disapprove actions still give days back;
  - COSP leave never shows the box.
- **Item 4:**
  - approved corrections only (not pending or returned);
  - HR Administrator and HR Processor only (403 for everyone else, including a Supervisor, the AO and the COH);
  - date filter inclusive on both ends;
  - unit and employee filters;
  - Excel and print match the screen.

## 7. Hours, placement, risk

| Item | Hours (estimate) |
|---|---|
| 2, Option A | 14–20 |
| 2, Option B | 35–50 |
| 3 | 5–7 |
| 4 | 7–10 (incl. 2 h for saving the earlier entry) |
| Bringing `fix-r3` up to the test PC version (DECISION 1) | 0.5 |

Note: homepage Stages 1, 2, extras and 3a are **already built** and on the test PC, so the Dec 21–Jan 3 slot planned for them is mostly free.

| Option | What | Pushes back | Pilot / go-live risk |
|---|---|---|---|
| P1 | Items 2A, 3 and 4 before Deploy 2 (build Dec 8–18) | Nothing later, but needs 27–37 h in 9 working days (about 20 h/week, above capacity) | Status wording changes in the last pilot week; little time to retest |
| **P2 (recommended)** | **Items 3 and 4 before Deploy 2** (12–17 h, Dec 8–18). **Item 2A in the free Dec 21–Jan 3 slot**, retested at the Jan 4 checkpoint, live with Deploy 3; if the Jan 4 retest fails, it waits until after go-live | Nothing; uses the freed homepage slot | Item 3 removes a live risk (approved leave marked returned, days given back). Item 2A changes display only, a week before go-live: routing and stored data untouched, covered by per-step tests |
| P3 | Everything after go-live (from Feb 1, after the Jan 11–29 fixes window) | Job Order Phase 1 by about 3–4 weeks | The Capitol button misuse stays live through go-live |

**Plainly: Option B (a new role) should not be built before go-live at all.** Option A is display-only and can go in the free slot. If the owner prefers zero change to approval screens before go-live, item 2A moves to February and items 3 and 4 still go before Deploy 2.

## 8. Decisions for the owner (one batch)

**DECISION 1: base of `fix-r3`.**
- A: Keep `fix-r3` as created from `fix-r2`, then merge `pm-finality-rev2` into it (a normal merge, no history rewrite) before building, so the build matches the test PC.
- B: Build on `fix-r2` alone. The test PC would have to go back to an older version without today's home page and HR Documents, and item 2 would later clash with the home page's "Now with".
- **RECOMMENDED: A.**

**DECISION 2: item 2 approach.**
- A: stage labels and trail, no new role.
- B: separate Chief Nurse role.
- **RECOMMENDED: A.**

**DECISION 3: wording for a rejected request.**
- A: show "Disapproved" (matches CSC Form No. 6 and "Disapproved by the Governor"); the stored value stays REJECTED.
- B: keep "Rejected".
- **RECOMMENDED: A.**

**DECISION 4: what the Chief Nurse sees of requests still at a unit head.**
- A: stage only (name, type, dates, current stage) on the existing list, no link to the full request. No new exposure.
- B: also a link to the full request (reasons visible; confidential attachments still hidden).
- **RECOMMENDED: A.** Optional narrowing: also close the direct-link access to the full request until the request reaches her step. Say if you want it.

**DECISION 5: approved routing chains.**
- A: the table in 2a is the approved chain for every type.
- B: some differ from written policy (send the policy or mark the rows).
- **RECOMMENDED: confirm A, or mark the rows that differ.** Items to check: Out-on-Pass single level, group requests one endorsement, formal attendance correction without a Supervisor step.

**DECISION 6: item 3.**
- A: add "Approved by the Capitol" and relabel the other two ("Returned by the Capitol for correction", "Disapproved by the Capitol"). This changes the rule "the HRMS never marks a regular leave approved" to "the HRMS records the Capitol's approval; it never approves".
- B: relabel only, no approval recording; the leave stays "For Capitol approval".
- **RECOMMENDED: A.**

**DECISION 7: past records marked "Returned by the Capitol" on the live server.**
- A: HR checks them by hand from the Audit Log once the readable label is fixed.
- B: I add a one-off read-only list for HR.
- **RECOMMENDED: A.** It's a short check, and no record is changed without your approval.

**DECISION 8: item 4 scope.**
- A: HR page only; the employee already sees corrected days in My Attendance.
- B: also change the employee's view.
- **RECOMMENDED: A.**

**DECISION 9: the "earlier entry" column.**
- A: from now on, save the earlier entry on each correction line at approval (one migration); older corrections show "not kept".
- B: drop the column.
- **RECOMMENDED: A.** About 2 h, and HR can see what changed.

**DECISION 10: "Posted to DTR" mark.**
- A: leave it out.
- B: add it.
- **RECOMMENDED: A**, unless HR loses track today.

**DECISION 11: placement.**
- P1, P2 or P3 (section 7).
- **RECOMMENDED: P2.**

**Action, not a decision:** before go-live, check the live role lines for Nursing (who holds a section-wide line, unit heads per unit) and that every nurse has a unit on record.

## 9. Owner decisions and build status (Dec 7, 2026)

Owner reply: 1 A, 2 A, 3 A, 4 A, 5 A, 6 A, 7 A, 8 A, 9 A, 10 A, 11 P2.

| Step | Commit | Status |
|---|---|---|
| 0. Merge `pm-finality-rev2` into `fix-r3` (decision 1) | 95a4c97 | Done |
| Item 3: "Approved by the Capitol" + relabels (decision 6) | 111c40e | Done |
| Item 4: Approved Attendance Corrections (decisions 8, 9, 10) | 3ce52e8 | Done; screenshots `built_item4_light.png` / `built_item4_dark.png` |
| Item 2A: stage labels and trail (decisions 2, 3, 4, 5) | branch `fix-r3-2a` | Built Dec 7 (owner moved it earlier); see below |

Full test run on `fix-r3` after item 4: 1,288 tests, all passed.

**Dec 7, 2026 (afternoon):**
- Retest on the test PC (`fix-r3`, c925a7c): **38 of 38 passed** (setup, privacy notice, R7/X10 finality, Capitol decision, Approved Attendance Corrections, quick re-check). The 60-test checklist also passed 60/60 that morning on `hrdocs-3-masterlist` / `pm-finality-rev2`.
- **New item 5 (owner decision, Option A):** Supervisors get "Previous / Next month" on the Home lists "On leave this month" and "On CTO this month": same fields, same people (own unit or section, approved only, no leave type), other months. About 2–3 h; built with item 2A in the Dec 21 – Jan 3 slot.

**Merge timing (owner, Dec 7, 2026):** nothing is merged into main until after the go-live evaluation on **Dec 18**. Until then the live server stays on main (19f6f70); every tested branch waits, with `fix-r3` holding all of it.

**Dec 7, 2026 (evening): items 2A and 5 built early on branch `fix-r3-2a`** (from `fix-r3`; owner: "start the item 2A and item 5 now ... so we can still have time to test it"). Not merged into `fix-r3` or main.
- **Item 2A (decisions 2, 3, 4, 5 = A):** one status wording on every request page, approver queue, My Requests (Leave, CTO, CTO claims, Exchange, Attendance corrections, Official Business / Errand / OT incl. group requests, Date changes, Out-on-Pass) and the Home pending lists: "Waiting: Unit Head", "Endorsed by Unit Head, waiting: Chief Nurse" ("Section Head" outside Nursing), "Waiting: HR", "Waiting: AO", "Waiting: COH", "Waiting: ICTU", "Waiting: HR Administrator" (minor corrections), "Waiting: partner's consent", "Waiting: Unit Head or Chief Nurse" (group requests: one endorsement, either may give it), "For Capitol approval", "Approved", "Returned to employee" ("Returned to the filer" for group requests and exception claims), "Disapproved". Capitol, Governor and "Recorded" labels kept. Worked out by `accounts/stage.py` from the same lookups that decide who may act; display only: no stored status, route, button or printout changed. "Chief Nurse" is a display setting (`SECTION_HEAD_TITLES`); who acts is still decided by role scope. Home "My Requests" now has one Status column (the separate "Now with" column is gone). The trail is the existing History table on each request page (unchanged). Decision 4 = A: the Chief Nurse sees the stage on the existing pending list; no new link.
- **Item 5 (Option A):** Home → "For my role" → Previous / Next month above "On leave" and "On CTO" (`homepage:month_lists`, `?month=YYYY-MM`), with "Back to this month". Same people and fields as the current month (Supervisors: own units/sections, no leave type); employees without the block are refused (403). HR, the AO and the COH get the same buttons on their own lists (no new exposure: they already see all leave records).
- Tests: `accounts/test_stage.py`, `homepage/test_extras.py` (My Requests, month lists). Full run on `fix-r3-2a`: 1,304 tests, all passed (Dec 7).
