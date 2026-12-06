# BDH HRMS: HR Documents (Policies and Manuals, Forms and Templates). Plan only, no code

Dec 6, 2026. Branch `plan-hr-documents` (docs only, from `fix-r2` at commit `32a0ef2`). The homepage files mentioned below were read on the homepage branches (`p1-home-shell` to `p1-home-landing`, latest `2078832`), because the Home "HR Services" card exists only there. **No application code, migrations or packages until you give a separate "build" go-ahead.**

**Status: plan and decisions D1-D10 approved by the owner, Dec 6, 2026 (D1 A, D2 A, D3 A, D4 A, D5 A, D6 A, D7 Option 2, D8 A, D9 B, D10 A). Retention of superseded versions: 3 years (owner, from the Records Officer, Dec 6). Build waits for the separate go-ahead.**

Mock-ups (made-up titles and codes, 1366x768, light and dark) are in `docs/plan-hr-documents/`. They were drawn on top of a running test copy, so the top bar and sidebar are the real ones.

---

## Summary

- **What it is:** one page, **HR Documents**, with two tabs: Policies and Manuals, and Forms and Templates. Staff see only the current approved version. HR keeps the older versions. Every add, publish, replace, retire and edit is logged.
- **Data:** **three new tables**: the document, its revisions (each with its own file), and a log. There is no new category table, workflow, read receipt or download counter.
- **Human control:** the HRMS records and publishes; it never approves. HR types the approval reference and the effective date. An HR Administrator publishes.
- **Online forms are not duplicated.** A form the HRMS already handles shows "File in the HRMS" and links to that page, with no paper copy.
- **Effort:** about **23-32 hours** of building, plus about **6-12 hours of HR time** to load the first 100-145 documents.
- **Recommended timing:** **Mar 15 - Apr 2**, in the homepage Stage 3 slot. Stage 3a is already built, so that slot has room. Vehicles moves about 1-2 weeks later.
- **Decisions:** all ten settled (section 11). **Intake sheet:** `docs/plan-hr-documents/HR_Documents_Intake_Sheet.xlsx`.

---

## 1. What exists today, and what can be reused

| Item | Where | Reuse? |
|---|---|---|
| **Announcements** (types Office Order, Policy, Activity; audience all staff or chosen sections and units; Draft, Published, Archived) | `announcements/` | **Keep as is.** Office Orders and memos stay here. One **signed PDF** per announcement (up to 50 MB), stored as `announcements/<random>.pdf`, opened only through a login and visibility check (`announcement_pdf`). Managed by the **HR Administrator only**. There are no DOCX or XLSX attachments and no revisions. |
| **Upload checking** | `documents/validators.py` | **Reuse the method:** file type checked by its first bytes, not only the extension, plus a size limit. It accepts only PDF, JPG and PNG today, so DOCX and XLSX need a small extra check (section 6). |
| **Secure storage** | `secure_media/` (outside git, see `.gitignore`), random file names, no public address (`MEDIA_ROOT`, no media route) | **Reuse:** a new sub-folder `secure_media/hr_documents/`. ICTU's nightly media backup covers `secure_media/` (A5 work instruction, Nov 29). |
| **Profile photos** | `secure_media/photos/`, checked by opening the image, served through a permission check | The same idea applies. Nothing is shared in code. |
| **Audit Log** | `auditlog/aggregation.py` gathers each module's own action table | **Reuse:** add a module "HR Documents" that reads the new log table. |
| **In-app notices** | `notifications.services.notify` | **Not used in version 1** (section 2). |
| **Menu, page jump, card pages** | `employees/navigation.py` (one list; every item names its permission flag) | **Reuse:** one item in the Home group and one under HR Admin. |
| **Role helpers** | `has_role(..., viewing=True)`, `is_hr`, `is_hr_admin` | **Reuse** for the three visibility levels. |
| **Help & Support** (in-app), **IT Support and Privacy Notice** (public) | `/hris/help/support/`, `/hris/help/it-support/` | **Link only, never copy.** Help & Support gets one line: "Looking for a form or policy? See HR Documents." |
| **Home HR Services card** | `homepage/templates/homepage/home.html` (branch `p1-home-extras` onward) | The two "Coming soon" rows become links. |
| **Forms the HRMS already handles online** | See the list below | Library rows say "File in the HRMS". |
| **Excel export** | `openpyxl` is already installed | Used for the master list. No new package. |

**Forms the HRMS already handles** (checked in the code). These get a "File in the HRMS" link and no paper copy:

| Form | HRMS page |
|---|---|
| CSC Form No. 6, Application for Leave (regular staff) | Leave, apply |
| BDH-ADM-HR-01F04-A, COSP leave | Leave, apply |
| BDH-ADM-HR-01F04-B, CTO application | CTO |
| BDH-ADM-HR-01F04-C, Exchange of Duty | Exchange of Duty |
| BDH-ADM-AO-01F10 Rev 2, Missed Log Justification (formal attendance correction) | Attendance |
| Travel Order, BDH template with no code (Official Business) | Official Business / Errand / OT |
| BDH-ADM-AO-01F59, Travel Authorization (Local Official Errand) | Official Business / Errand / OT |
| BDH-ADM-AO-01F16, Out-on-Pass slip (from Jan 11, 2027) | Out-on-Pass |
| BDH-ADM-AO-01F50 Rev 2, Duty Schedule | Duty Schedule (Supervisors and HR) |
| Performance rating forms A, B and C | Performance (from Jan 11, 2027) |

**Papers the HRMS asks for but does not produce:** the CTO claim's **Allowed to Work form** and **OT Accomplishment Report**. Their blank copies belong in the library. The library is the right home for exactly this kind of form.

**Codes are not unique.** In the code and notes, one base code covers several different documents:
- **BDH-ADM-AO-01** is the Out-on-Pass policy, and also the base of F10, F16, F50, F54 and F59, which are different forms on different subjects.
- **BDH-ADM-HR-01** is the base of F04-A, F04-B and F04-C.

So a document is identified by **code + revision + kind** together. The test database has no document table yet, so there are no stored duplicates to report. No real code is copied into the mock-ups; they use made-up "MOCK-" codes.

---

## 2. KEEP / MODIFY / REMOVE / ADD

| Element | Decision | Why |
|---|---|---|
| Announcements for Office Orders and memos | **KEEP** | They already handle audience, notices and archiving. A second copy in the library would create two versions in circulation. |
| Announcement type "Policy" | **KEEP** | Use it to *announce* a new or revised policy. The policy itself lives in the library. |
| "Write an announcement" after publishing | **ADD (small)** | After publishing, one button opens the existing new-announcement form with the title and a "see HR Documents" line filled in. Nothing is copied and nothing is stored twice. HR may ignore it. |
| HR Services rows "HR Policies and Manuals" and "HR Forms and Templates" | **MODIFY** | They become links to the two tabs. |
| Fifth quick-action tile | **MODIFY (decision D6)** | "My Duty Schedule" was a stand-in until HR documents existed. |
| Help & Support | **MODIFY (one line)** | A pointer to HR Documents, with no copied content. |
| HR Documents page (staff) | **ADD** | The goal of this plan. |
| Manage HR Documents (HR) | **ADD** | List, add, new revision, publish, retire. |
| Master list export (Excel) | **ADD** | About 2 hours of work. It doubles as the ISO-style "master list of documents" for internal audit. |
| "Due for review" date | **DEFER** | No review cycle exists in BDH policy (none found), and inventing one would put dates nobody keeps on every row. The master list can be sorted by effective date. Add it once BDH sets a review rule. |
| "Applies to: All / Regular / COSP" | **DROP** | Information only and not access control. The title already says it ("COSP Leave Application"), and it is one more field to keep up to date. |
| Retired documents | **HR only (D9 = B)** | Staff no longer see a retired document at all; HR sees it with its reason on Manage HR Documents and the master list. Nothing is deleted. |
| Kind "Procedure" | **DROP** | BDH procedures sit inside the manuals. Four kinds are enough: Policy, Manual, Form, Template. Adding a fifth later is a one-line change. |
| Read-and-acknowledge, e-signature, approval workflow, comments, version comparison, download counters, email | **NOT IN VERSION 1** | No real need shown. Approval happens outside the system, and download counts would be monitoring of staff with no use. |
| Online viewer or conversion | **NOT IN VERSION 1** | Files are served exactly as HR supplied them. PDFs open in the browser. |
| Employment records (personal files) | **OUT OF SCOPE** | A separate later item. No employee-specific record is stored here. |

---

## 3. Data model: three tables (no migrations created)

### `HRDocument`: the document itself, which stays the same across revisions

| Field | Purpose | Status |
|---|---|---|
| title | What staff search for and read | Keep |
| kind | Policy, Manual, Form or Template. Decides the tab (Policy and Manual on tab 1; Form and Template on tab 2) and the file types allowed | Keep |
| code | Base code as printed (for example `BDH-ADM-HR-01F07`). Optional (the Travel Order has none). **Not unique** | Keep |
| category | Filter on the staff page. A short list kept in settings (decision D10) | Keep |
| owner | Who keeps it up to date, picked from a short fixed list: the sections (HR shown as "HR") plus "Administrative Office (AO)" and "Office of the Chief of Hospital", because many forms (the AO-coded ones) belong to an office that is not a section. Stored as a choice, not a link to the Section table. Shown as "Kept by" and used to sort the master list | Keep |
| parent | The policy a form belongs to, so the policy page can list its related forms | Keep |
| visibility | All staff / Supervisors and management / HR and management (section 4). **No default:** HR must choose | Keep |
| online_page | For forms the HRMS already handles: which HRMS page ("File in the HRMS"), picked from a fixed list. When set, no file is offered to staff | Keep |
| retired_on, retired_reason | Retired documents disappear from the staff page (D9 = B) and stay on HR's list and the master list with the reason. Nothing is deleted | Keep |
| created_by, created_at | Who added it | Keep |
| applies_to, review_due, approval workflow fields | — | Dropped or deferred (section 2) |

### `HRDocumentRevision`: one file per revision, never overwritten

| Field | Purpose | Status |
|---|---|---|
| document | Which document | Keep |
| revision | As printed: "0", "1", "Rev 2". Unique within one document | Keep |
| effective_date | When it applies. With decision D1, it is also the day it replaces the old one for staff | Keep |
| approval_reference | Typed exactly as on the signed approval (Office Order or memo number). Required to publish | Keep |
| approved_by | Position of the approver as printed (for example "Chief of Hospital"). Required to publish | Keep |
| change_note | One line on what changed (master list, HR history) | Keep |
| file | Stored under a random name in `secure_media/hr_documents/` | Keep |
| file_type, file_size, original_name | File type is PDF, DOCX or XLSX. Size for the "2.4 MB" label. Original name for HR's reference only | Keep |
| sha256 | Fingerprint of the file. Lets a check confirm that each file came back intact after a backup restore (section 6) | Keep |
| status | Draft, Published or Withdrawn. "Current", "Scheduled" and "Superseded" are worked out from status and dates, never stored, so they can't fall out of step | Keep |
| uploaded_by/at, published_by/at | Accountability | Keep |

**Current revision** = the published revision with the latest effective date that is on or before today. **Scheduled** = published, with an effective date still ahead. **Superseded** = published, with a newer current revision. Drafts and withdrawn revisions are never shown to staff.

### `HRDocumentAction`: the log, which feeds the Audit Log ("HR Documents")

Holds the document, the revision (if any), the action, the person, the time, and a note or old→new value. **Actions:** add, edit details, upload revision, publish, withdraw draft, retire, restore, change visibility.

**Reads and downloads are not logged** (as you asked).

---

## 4. Roles and access

**Visibility levels** (three, the fewest that cover the cases):

| Level | Who can open it | Typical documents |
|---|---|---|
| **All staff** | Every logged-in employee | Policies, manuals, everyday forms and templates |
| **Supervisors and management** | Anyone with a Supervisor line in force (OIC included), the AO, the COH and HR | Supervisor tools, for example an incident report template (made-up example) |
| **HR and management** | HR Processors, HR Administrators, the AO and the COH | Blank administrative case forms (decision D4), HRMPSB working sheets |

The absent approver of an OIC keeps view-only access, as everywhere in the HRMS (`viewing=True`). The System Administrator and ICTU Staff see the All staff level only, like any employee.

| Action | Employee | Supervisor | HR Processor | HR Administrator | AO / COH | System Administrator |
|---|---|---|---|---|---|---|
| View current documents (by level) | All staff | + Supervisors level | All | All | All | All staff |
| View drafts, scheduled, superseded, retired, history | — | — | Yes | Yes | — | — |
| Add a document; upload a revision as a **draft**; edit details | — | — | Yes | Yes | — | — |
| **Publish** a revision; **retire**; **change visibility** | — | — | — (decision D2) | Yes | — | — |
| Export the master list | — | — | Yes | Yes | — | — |

**Two-person check:** I agree it's too heavy. With 100-150 documents, a full log and published files never overwritten, a mistake is easy to see and undo. The rule "only the HR Administrator publishes" already puts a second pair of eyes on most uploads, since HR Processors prepare drafts. An HR Administrator may publish their own upload; the log shows it.

**Enforced on the server:**
- Every page and every file download checks the person against the document's level.
- A staff member asking for a draft, a superseded revision or a document above their level gets "not found" (404), not a hint that it exists.
- Files have no public address.
- The access level can only be narrowed by default (HR picks one on every document). Publishing something to "All staff" is a choice HR makes per document, and it is logged.

---

## 5. Screens (mock-ups in `docs/plan-hr-documents/`)

| File | Screen |
|---|---|
| `staff-policies-light.png` / `-dark.png` | **HR Documents**, Policies and Manuals tab (staff) |
| `staff-forms-light.png` / `-dark.png` | Forms and Templates tab: "File in the HRMS", "Download (DOCX)", "Open PDF" (retired forms are not shown to staff, D9 = B) |
| `policy-page-light.png` / `-dark.png` | A policy page with its details, Open PDF, **related forms**, and "Earlier revisions (HR only)" |
| `hr-list-light.png` / `-dark.png` | **Manage HR Documents** (HR): every document with status Draft / Scheduled / Current / Retired and its visibility |
| `hr-upload-light.png` / `-dark.png` | Upload a new revision: revision, effective date, approval reference, approved by, file, what changed; Save as draft or Save and publish |

**Rules for the screens:**
- **Page name:** "HR Documents", since HR is how the section is shown.
- **Layout:** two tabs, a category filter, and search by title or code. Each row shows title, code, revision and effective date, with **one** action: Open PDF, Download (DOCX/XLSX), or File in the HRMS.
- **First screen at 1366x768:** the tabs, the filter and six or more rows. Checked in the mock-up.
- **No sub-menus.** The filter is a plain form, so it works on old PCs without scripts.
- **Phones:** one column, with the table's "scroll sideways" hint as on other pages.
- **Look and behaviour:** light and dark mode with 4.5:1 text contrast using the existing colour tokens; keyboard-only use works (tabs and buttons are links and buttons); Django templates only, with no CDN.

**Menu placement (recommended, D5): no new sidebar link.**
- **HR Documents** joins the **Home** group (next to Announcements). It is reached from the Home HR Services card, the quick-action tile (D6), the "Go to a page" box and Help & Support.
- **Manage HR Documents** joins **HR Admin** (Settings row).

| Role | Sidebar links today | With option A (recommended) | With option B (new link) |
|---|---|---|---|
| Employee / COSP | 5 (Home, My Requests, Duty Schedule, Activities, Performance) | 5 | 6 |
| Supervisor | 6 (+ Approvals) | 6 | 7 |
| ICTU Staff | 6 (Approvals for attendance validation) | 6 | 7 |
| AO / COH | 7 (+ Reports) | 7 | 8 |
| HR Processor / Administrator | 8 (+ HR Admin) | 8 | 9 |
| System Administrator | 7 | 7 | 8 |

These counts come from the menu definition and its flags, with Performance counted from Jan 11.

---

## 6. File handling and security

- **Types:**
  - Policies and manuals: **PDF only**.
  - Forms and templates: **PDF, DOCX, XLSX**.
  - **Refused:** DOC, XLS (old binary formats that can carry macros), DOCM, XLSM, executables and anything else.
- **Checked by content, not by name:**
  - **PDF:** must start with `%PDF-`.
  - **DOCX / XLSX:** must be a real Office file: a ZIP with `[Content_Types].xml` and `word/document.xml` or `xl/workbook.xml`.
  - **Refused inside a DOCX/XLSX:** macros (`vbaProject.bin`), ActiveX parts, embedded objects, or an unpacked size over 100 MB (protects against "zip bombs").
  - This uses Python's built-in `zipfile`, with nothing installed. It extends the same first-bytes check already used for uploads.
- **Size limit: 25 MB per file** (setting `HR_DOCUMENT_MAX_MB`). Scanned signed manuals can be large; announcements already allow 50 MB.
- **Storage:**
  - Files go in `secure_media/hr_documents/<random>.<ext>`.
  - A file is never overwritten: a new revision is a new file.
  - Superseded and retired files are kept, never deleted.
  - The folder is already outside git.
- **Serving:**
  - Files are served untouched, exactly as HR supplied them, with no conversion and no stamping.
  - PDFs open in the browser. DOCX and XLSX download.
  - The download name is built from code, revision and title, for example `MOCK-HR-01F07 Rev 0 - Sample Allowed-to-Work Form.docx`.
  - Django's existing "no type sniffing" header stays on.
- **PDF content:** the plan does not try to clean PDFs. A PDF can contain scripts, and reliably finding them needs extra tools. Files come only from HR, an HR Administrator publishes them, and the server's antivirus should scan the folder (ask ICTU, below). This is a known limit, not a gap the code hides.
- **No real BDH documents in GitHub:**
  - Tests make dummy files in memory with "MOCK-" codes and made-up titles.
  - Mock-ups use made-up data.
  - A test fails if any file under `hr_documents/` is tracked by git.
- **Nothing from the internet:** no outside scripts, fonts, images or links.
- **Backup and restore:**
  - The files and the database must be restored **from the same night**. Otherwise a revision may point to a file that isn't there.
  - A read-only command, `check_hr_documents`, lists any revision whose file is missing or whose fingerprint does not match. ICTU runs it after every restore test.
- **Retention (owner, Dec 6, from the Records Officer): superseded versions are kept 3 years.** I read this as *at least 3 years after the date a version was replaced*; tell me if it is counted another way. Version 1 never deletes anything by itself: superseded files stay, and the master list shows the date each version was replaced, so HR can see which ones are past 3 years. Any disposal after that follows the hospital's records procedure, by a person, and is not built here. Retired documents follow the same rule from their retirement date.

**Questions for ICTU:**
1. Does the nightly backup include `secure_media/` (all sub-folders), and is it taken the same night as the database dump?
2. Can ICTU do one restore test on the test PC (database + folder) and run `check_hr_documents`?
3. Does the server's antivirus (for example Windows Defender real-time protection) scan files written to `secure_media/`, with no exclusion on that folder?
4. Is there disk room for about 1-2 GB in the first year?
5. Can only the HRMS service account write the folder, with no network share exposing it?

---

## 7. Loading the first content

| Method | HR time | Build time | Risk |
|---|---|---|---|
| **One by one** (recommended), with "Save and add another" keeping category, owner, approval reference and visibility filled in | About 3-5 minutes each: **6-12 hours** for 100-145 documents, shared among HR staff over 1-2 weeks | 0 extra | Low: every document is seen once by a person |
| **Bulk load** (a folder plus a spreadsheet) | About 3-6 hours (the spreadsheet still has to be typed) | 5-7 hours, tried on the TEST database, then run on the live server by you or ICTU | Higher: one wrong column affects many rows, and a live-server run is needed |

**Recommended: one by one.** The real work is typing the facts per document, and the spreadsheet needs that typing too. The bulk tool saves little and adds a live-server step.

**Intake sheet:** `docs/plan-hr-documents/HR_Documents_Intake_Sheet.xlsx` (Excel; three tabs: How to fill in, Intake, Lists). Yellow cells to fill in, dropdowns for Kind, Owner, Category, Visible to, Filed in the HRMS? and Format, a made-up example on row 5, room for 200 documents, and an automatic **Check** column that says OK only when the required columns are filled in, a file name and format are given for uploaded files, policies and manuals are PDF, and the same code + revision + kind does not appear twice. The headings and Check column are locked (no password); sorting and filtering still work. The columns are:

| Column | Example (made-up) |
|---|---|
| No. | 1 |
| Title (as printed) | Sample Allowed-to-Work Form |
| Kind | Form |
| Document code (as printed; blank if none) | MOCK-HR-01F07 |
| Revision (as printed) | 0 |
| Effective date | 2026-12-01 |
| Approved by (position) | Chief of Hospital |
| Approval reference | Office Order No. MOCK-0002, s. 2026 |
| Owner (kept by) | HR |
| Category | Leave and Attendance |
| Visible to | All staff / Supervisors and management / HR and management |
| Belongs to (parent policy code and title) | MOCK-HR-01 Sample Leave Administration Policy |
| Filed in the HRMS? (No / which page) | No |
| File name of the final file | MOCK-HR-01F07_Rev0.docx |
| Format | PDF / DOCX / XLSX |
| Replaces (older revision or document, if any) | — |
| Notes | — |

**Owner checklist, before a document is loaded:**
- [ ] Final, approved file (not a draft). Policies as PDF; editable forms as DOCX or XLSX with no macros
- [ ] Code and revision exactly as printed on the document
- [ ] Effective date
- [ ] Approval reference and approver, from the signed approval. **Never guessed:** if unknown, the document waits
- [ ] Owner section
- [ ] Visibility level chosen on purpose
- [ ] For a form the HRMS handles: mark "Filed in the HRMS", with no file
- [ ] Old paper copies in the sections replaced or withdrawn (the HRMS can't do this; see the risks)

---

## 8. Build stages, hours, branches, and where they fit

**Base branch:** `main` after Deploy 2 and the homepage branches are merged, because the HR Services card and the quick tile exist only there. If they aren't merged yet, build from `p1-home-landing`.

| Stage | Branch | Contents | Hours |
|---|---|---|---|
| D1 | `hrdocs-1-manage` | App `hrdocs`, 3 tables, file checks, storage, Manage HR Documents (list, add, new revision, publish, retire, visibility), log + Audit Log module, menu item, tests | **12-16** |
| D2 | `hrdocs-2-staff` | HR Documents page (tabs, filter, search), document page with related forms, permission-checked downloads, Home links and tile, page jump, Help & Support line, tests, screenshots | **8-11** |
| D3 | `hrdocs-3-masterlist` | Master list Excel export, `check_hr_documents`, "Write an announcement" pre-fill, DEPLOYMENT.md note for ICTU | **3-5** |
| | | **Total** | **23-32** |

**Must be ready first:**
1. **Content:** the intake sheet and final files, at least for the 20-30 most-used items.
2. **ICTU:** answers to the backup questions and one restore test.
3. **Base branch:** the homepage branches merged.
4. **Decisions:** your answers below.

**Placement options** (nothing scheduled before go-live):

| Option | When | What moves | Comment |
|---|---|---|---|
| **1** | Feb 1 - about Feb 19, before Job Order | Job Order and everything after slip about 2.5-3 weeks (Vehicles to about late May, Per Diem to June) | Staff get documents sooner, but HR content is rarely ready by Feb 1 |
| **2 (recommended)** | Mar 15 - Apr 2, inside the homepage Stage 3 slot | Stage 3a is **already built** (Dec 6), which frees 9-12 hours. Stage 3b (20-26 h) plus this (23-32 h) is 43-58 h in about 3 weeks, so at 10-20 h a week Vehicles slips about **1-2 weeks** | HR gathers content in Feb-Mar while Job Order is built, so files are ready when the code is |
| **3** | After Per Diem, from Jun 1 | Nothing moves | "Coming soon" stays on Home for about 5 months, which invites the paper versions to keep circulating |

---

## 9. Tests (made-up data only)

**Access**
- Access by role and level: each role opens what its level allows, and gets 404 otherwise, on both pages and downloads.
- Staff can never open drafts, scheduled, superseded, withdrawn, **retired** or above-level documents, by page or by direct file link; retired documents are not listed for staff (D9 = B) but stay on HR's list with the reason.
- A download needs a login (anonymous users are sent to the login page); there is no public file address.
- An OIC in force sees the Supervisors level, and the absent approver keeps view-only access.

**Files**
- PDF, DOCX and XLSX are accepted by content.
- Refused: renamed files, DOC/XLS/DOCM/XLSM, a DOCX with `vbaProject.bin` or embedded objects, an oversized unpacked ZIP, and files over the size limit.
- A policy accepts PDF only.

**Revisions**
- Replacing a file creates a new revision. The old file and row are kept unchanged and stay reachable by HR.
- Nothing is ever deleted (retire and withdraw only).

**Effective date (decision D1)**
- A revision with a future date stays hidden from staff while the previous one stays current.
- On the effective date it becomes current with no action needed (tested with a fixed "today").

**Online forms**
- A document with `online_page` shows "File in the HRMS" and offers no file.

**Audit and safety**
- Every add, edit, upload, publish, withdraw, retire, restore and visibility change appears in the Audit Log. Reading and downloading leave no entry.
- No file under `secure_media/` is tracked by git, and the tests use in-memory dummy files only.

**Screens**
- The Home HR Services rows link to the tabs and are no longer "Coming soon".
- The page jump lists HR Documents.
- Contrast is 4.5:1 in dark mode.

---

## 10. Risks

| Risk | What could happen | How the plan handles it | What it can't do |
|---|---|---|---|
| **Stale documents** | The library shows a policy BDH has since changed | Each document has an owner section; the master list shows effective dates, and HR can sort by oldest | Nobody is reminded automatically ("due for review" deferred); HR reviews the master list, for example yearly |
| **Two versions in circulation** | Old paper copies, Google Drive folders or Facebook posts keep the old version alive | Staff see one current version; Office Orders stay in Announcements and link, never copy; retired forms disappear from the staff page (HR keeps the reason) | **Old copies outside the HRMS are BDH's to withdraw.** A short memo after loading ("the HRMS is the official source") does more than any code |
| **Wrong visibility** | A blank administrative case form opened to all staff | HR must pick a level (no default); only an HR Administrator publishes or changes it; every change is logged; the master list shows each level | A person can still choose the wrong level; the log only makes it traceable |
| **Wrong approval reference** | A typo makes a document look approved by the wrong order | Required, typed from the signed paper, shown on the document page and the master list | The system can't verify it against the paper |
| **File and database restored from different nights** | A row points to a missing file | Same-night backups, plus `check_hr_documents` after a restore | Depends on ICTU's backup setup |
| **Downtime** | The HRMS is down when a form is needed | See decision D3 | If the server is down, the library is down too |

---

## 11. Decisions (all settled by the owner, Dec 6, 2026)

| D1 | D2 | D3 | D4 | D5 | D6 | D7 | D8 | D9 | D10 |
|---|---|---|---|---|---|---|---|---|---|
| A | A | A | A | A | A | Option 2 | A | **B** | A |

Only D9 differs from my recommendation: retired documents are seen by HR only. The options as they were put:

**D1. When does a revision with a future effective date appear?**
- OPTION A: It appears to staff on its effective date. Until then, the current version stays current and HR sees it as "Scheduled".
- OPTION B: It is visible early, next to the current one, labelled "Takes effect Jan 1, 2027".
- RECOMMENDED: **A.** Only one version is ever shown, so nobody files under the wrong one. To prepare staff early, use an announcement with the signed PDF, which already works.

**D2. Who publishes?**
- OPTION A: HR Processors and HR Administrators prepare drafts; only an HR Administrator publishes, retires or changes visibility.
- OPTION B: Any HR person publishes.
- RECOMMENDED: **A.** It matches Announcements (HR Administrator only), and it gives a second look without a formal two-person step.

**D3. Blank copies of forms the HRMS already handles, for downtime?**
- OPTION A: No blank copies in the library. HR keeps a small printed downtime set (or ICTU keeps one on a shared folder), noted on the master list.
- OPTION B: Keep a blank PDF in the library, visible to HR only, labelled "Downtime copy".
- RECOMMENDED: **A.** When the HRMS is down, the library is down too, so a downtime copy stored inside it can't be reached when it is needed.

**D4. Who may open the blank administrative case forms (Notice to Explain, Formal Charge, Decision, Preventive Suspension Order)?**
- OPTION A: HR and management (HR, AO, COH).
- OPTION B: Supervisors and management (adds every Supervisor).
- RECOMMENDED: **A.** These start or carry a disciplinary case, which goes through HR and the disciplining authority. A Supervisor reports an incident on an incident report, which can be at the Supervisors level. Tell me if your manual has Supervisors issuing the Notice to Explain; then B.

**D5. Menu placement?**
- OPTION A: No new sidebar link. HR Documents sits in the Home group, reached from the Home card, the quick tile, the page jump and Help & Support. Manage HR Documents goes under HR Admin.
- OPTION B: A new sidebar link "HR Documents" for everyone (one more link for every role; see section 5).
- RECOMMENDED: **A.** The sidebar stays as it is. Staff reach HR Documents from Home, where they land every time.

**D6. Fifth quick-action tile?**
- OPTION A: It becomes "HR Documents", as in the original mock-up. My Duty Schedule stays reachable from the sidebar and from the Duty Schedule card on Home (Stage 3a).
- OPTION B: It stays "My Duty Schedule".
- RECOMMENDED: **A**, as long as Stage 3a is live before or with this feature. Otherwise B until it is.

**D7. When to build?**
- OPTION 1: Feb 1-19, before Job Order (Job Order slips about 3 weeks).
- OPTION 2: Mar 15 - Apr 2, in the homepage Stage 3 slot (Vehicles slips about 1-2 weeks).
- OPTION 3: After Per Diem, June (nothing slips; "Coming soon" stays about 5 months).
- RECOMMENDED: **Option 2.**

**D8. First load?**
- OPTION A: One by one, with "Save and add another".
- OPTION B: Bulk tool from a folder and a spreadsheet, tried on TEST, run on live by you or ICTU.
- RECOMMENDED: **A.**

**D9. Retired documents for staff?**
- OPTION A: Listed at the bottom of their tab under "Retired", with the reason and no download.
- OPTION B: Hidden from staff, visible to HR only.
- RECOMMENDED: **A.** Staff looking for an old form learn why it's gone instead of asking HR.

**D10. Who keeps the category list?**
- OPTION A: A short fixed list in settings (for example Leave and Attendance, Recruitment and Selection, Learning and Development, Performance, Rewards and Recognition, Discipline, Employee Welfare, General). A change is a one-line edit by ICTU.
- OPTION B: A list HR keeps on a screen (one more table and page).
- RECOMMENDED: **A.** Categories rarely change, and it keeps the build to three tables.

---

## 12. Action lists

**You (owner)**
1. Answer D1-D10.
2. Give HR the intake sheet (`docs/plan-hr-documents/HR_Documents_Intake_Sheet.xlsx`) and ask them to fill it in, starting with the 20-30 most-used items. Final files only; approval references from the signed papers.
3. Confirm the category list (D10); it is on the sheet's "Lists" tab.
4. ~~Ask the Records Officer about retention~~ Done: 3 years (Dec 6). Confirm only that it is counted from the date a version was replaced.
5. After loading, consider a short memo naming the HRMS as the official source and withdrawing old copies.
6. Give the separate "build" go-ahead when ready.

**ICTU**
1. Confirm that the nightly backup includes `secure_media/` and all its sub-folders, taken the same night as the database.
2. Do one restore test on the test PC (database + folder) and run `check_hr_documents` once it exists.
3. Confirm that antivirus scans `secure_media/` and that the folder is not excluded.
4. Confirm disk room (about 1-2 GB in year one) and that only the HRMS service account can write the folder, with no network share exposing it.

---

**Approved by the owner, Dec 6, 2026. Build starts only on a separate written go-ahead.**
