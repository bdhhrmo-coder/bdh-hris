# Deploying BDH HRIS (Windows Server, on-prem)

This covers CLAUDE.md §2's deployment target: Waitress + WhiteNoise, run as
a Windows Service via NSSM, on the hospital's local network only (HTTP,
no internet exposure, no HTTPS required). No IIS, no nginx, no Docker -
deliberately, so a small IT team without a dedicated sysadmin can run and
maintain it.

Read this top to bottom once before starting; it's written as a checklist.

---

## 1. Prerequisites

Install these on the Windows Server first:

- **Python 3.11 or later** (from python.org - check "Add python.exe to PATH"
  during install)
- **PostgreSQL 14+** (from postgresql.org) - create a database and a login
  role for the app now; you'll need the name/user/password below
- **Git** (to pull the code) - or copy the project folder some other way
- **NSSM** ("the Non-Sucking Service Manager") - download the zip from
  https://nssm.cc/download, unzip it somewhere permanent, e.g.
  `C:\Tools\nssm-2.24\`. There is no installer; you'll either add its `win64`
  folder to your PATH or point the install script at it directly.

- **LibreOffice** (free, from libreoffice.org) - needed only for printing the
  leave forms (CSC Form 6 and the COSP Leave form) as PDF. Without it,
  everything else works, but "Print" on a leave application shows a
  message asking the user to contact the System Administrator. The app
  looks for `soffice.exe` on PATH and in the usual install folders
  (`C:\Program Files\LibreOffice\program\`). If you installed it
  somewhere else, set `BDH_HRIS_LIBREOFFICE_PATH` in `.env` (see step 3).

You do **not** need IIS, nginx, or Docker Desktop.

---

## 2. Get the code and set up the virtualenv

From an ordinary (non-admin) command prompt or PowerShell:

```powershell
cd C:\
git clone <your-repo-url> BDH-HRIS
cd BDH-HRIS

py -3 -m venv .venv
.venv\Scripts\pip install --upgrade pip
.venv\Scripts\pip install -r requirements.txt
```

## 3. Configure the app

```powershell
copy .env.example .env
notepad .env
```

Fill in, at minimum:

- `BDH_HRIS_SECRET_KEY` - generate one:
  ```powershell
  .venv\Scripts\python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
  ```
- `BDH_HRIS_DEBUG=0` - debug is **off by default** if this line is missing;
  never set it to `1` on the real server
- `BDH_HRIS_ALLOWED_HOSTS` - the hostname(s)/IP staff will use to reach it,
  e.g. `bdh-hris,10.20.30.40`
- `BDH_HRIS_DB_NAME`, `BDH_HRIS_DB_USER`, `BDH_HRIS_DB_PASSWORD` - matching
  the PostgreSQL database/role from step 1
- `BDH_HRIS_MEDIA_ROOT` - a folder for uploaded supporting documents
  (medical certificates, IDs). These are confidential (CLAUDE.md §10); put
  this outside any web-served folder and restrict its NTFS permissions to
  the account the service runs as.
- `BDH_HRIS_BACKUP_DIR` - see §8 below
- `BDH_HRIS_LIBREOFFICE_PATH` - **optional.** Full path to `soffice.exe`,
  only if LibreOffice is installed in a non-standard folder, e.g.
  `C:\Tools\LibreOffice\program\soffice.exe`. Leave blank otherwise.

See every setting's comment in `.env.example` for details - don't guess at
one that isn't clear; ask the project owner.

## 4. Initialize the database and static files

(On a brand-new empty database there is nothing to back up yet. Every
migrate after real data exists must be preceded by a backup - see §9.)

```powershell
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py collectstatic --noinput
.venv\Scripts\python manage.py createsuperuser
```

`createsuperuser` creates the very first login - use it to sign in and set
up the first real System Administrator / HR Administrator employee records
and role assignments from inside the app afterward.

## 5. Test it before installing as a service

```powershell
.venv\Scripts\python serve.py
```

You should see `BDH HRIS: serving on http://0.0.0.0:8000 (8 threads)`.
From another machine on the same network, browse to
`http://<server-hostname-or-ip>:8000/hris/login/` and confirm the login page
loads with the BDH logo and styling (not a plain, unstyled page - if it
looks unstyled, `collectstatic` didn't run, or `BDH_HRIS_DEBUG` is still
on and Waitress/WhiteNoise isn't the one serving static files yet).

Press Ctrl+C to stop it once confirmed. Don't leave it running in a console
window long-term - that's what the Windows Service in the next step is for.

## 6. Install as a Windows Service (Waitress + NSSM)

From an **elevated** (Run as Administrator) PowerShell prompt:

```powershell
cd C:\BDH-HRIS\deploy\windows
.\install_service.ps1
```

If `nssm.exe` isn't on your PATH:

```powershell
.\install_service.ps1 -NssmPath "C:\Tools\nssm-2.24\win64\nssm.exe"
```

This registers a service named **BDH-HRIS**, set to start automatically on
boot, logging to `C:\BDH-HRIS\logs\`. Confirm it's running:

```powershell
Get-Service BDH-HRIS
```

and browse to the app again, this time without a console window open.

**To update `.env` later** (a new setting, a rotated password, etc.), edit
the file and restart the service - serve.py loads `.env` itself on every
start, so a plain restart picks up the new values (no need to re-run
`install_service.ps1` unless you're also changing the project location or
Python path). Simple service commands you'll use day to day:

```powershell
nssm restart BDH-HRIS
nssm stop BDH-HRIS
nssm start BDH-HRIS
```

**To remove the service** (e.g. before moving the app to a different
folder): `deploy\windows\uninstall_service.ps1`. This never touches the
database or uploaded files.

## 7. Open the firewall

Staff on the hospital LAN need to reach the port Waitress listens on
(`8000` by default). From an elevated PowerShell prompt:

```powershell
New-NetFirewallRule -DisplayName "BDH HRIS" -Direction Inbound -Protocol TCP -LocalPort 8000 -Action Allow
```

Adjust the port number if you changed `BDH_HRIS_PORT` in `.env`.

### The login link to give staff

The one permanent login link is:

```
http://<server-name-or-IP>:8000/hris/login/
```

for example `http://192.168.1.25:8000/hris/login/`. Older links (`/`,
`/login/`) still work and lead to it. If someone is already signed in, the
link takes them straight to their start page (Dashboard for HR/AO/COH/System
Administrator, Notifications for everyone else).

**Friendly name (optional), e.g. `http://bdh-hris/hris/login/`:**

1. Give the server a fixed IP address (ask whoever manages the network/router).
2. Make the name point to that IP, using one of these:
   - **Best:** add a DNS "A record" `bdh-hris -> <server IP>` on the hospital's
     DNS server or router, if it has one; or
   - **No DNS server:** on *each* staff PC add this line to
     `C:\Windows\System32\drivers\etc\hosts` (edit as Administrator):
     `<server IP>   bdh-hris`
3. In `.env`, add the name to `BDH_HRIS_ALLOWED_HOSTS`, keeping the IP:
   `BDH_HRIS_ALLOWED_HOSTS=bdh-hris,192.168.1.25,localhost`
4. To drop the `:8000` from the link, set `BDH_HRIS_PORT=80` in `.env`, open
   port 80 in the firewall (command above with `-LocalPort 80`), and make sure
   nothing else on the server (IIS, Skype, etc.) uses port 80.
5. Restart the service (`nssm restart BDH-HRIS`).

The link then becomes `http://bdh-hris/hris/login/`.

## 8. Set up the nightly backup

CLAUDE.md §2: a full `pg_dump` every night, saved as a timestamped `.sql`
file, ideally on a different drive than the OS/database. This project ships
`scripts/backup_db.py` (does the dump) and `scripts/run_backup.bat` (a
Task Scheduler-friendly wrapper).

Register it once, from an **elevated** (Run as Administrator) PowerShell
prompt. Change the two paths if the project isn't at `C:\BDH-HRIS`:

```powershell
$name = "BDH HRIS Nightly Backup"
$bat  = 'C:\BDH-HRIS\scripts\run_backup.bat'
$action    = New-ScheduledTaskAction -Execute 'cmd.exe' -Argument "/c `"$bat`"" -WorkingDirectory 'C:\BDH-HRIS\scripts'
$trigger   = New-ScheduledTaskTrigger -Daily -At 2:00AM
$settings  = New-ScheduledTaskSettingsSet -WakeToRun -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 1)
$principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force
```

Why it's set up this way (each of these broke the backup on the test PC):

- **The script path is quoted.** If the project folder has a space in its
  path (e.g. `C:\Users\WINDOWS 11\...`), an unquoted path makes Windows
  look for the wrong file, and the task fails without writing anything to
  `backup.log`. The older `schtasks /create /tr ...` form did exactly this.
- **`-WakeToRun`** lets the task wake the computer if it has gone to sleep.
  Better still, set the server's power plan to **never sleep** - a server
  that sleeps also stops serving the HRIS to staff.
- **`-StartWhenAvailable`** runs a missed backup as soon as the computer is
  back on, instead of skipping that night.
- **SYSTEM** runs it without storing anyone's password. This works because
  `.env` gives the full `pg_dump` path (`BDH_HRIS_PG_DUMP_PATH`) and the
  database password - the SYSTEM account doesn't have PostgreSQL on its PATH.

(`2:00AM` - change to whatever fits the hospital's quiet hours.)

Verify it once **as the task itself**, not just by running the .bat by hand
(running it by hand doesn't test the task's path, account or settings):

```powershell
Start-ScheduledTask -TaskName "BDH HRIS Nightly Backup"
Start-Sleep 25
Get-ScheduledTaskInfo -TaskName "BDH HRIS Nightly Backup" | Select-Object LastRunTime, LastTaskResult, NextRunTime
```

`LastTaskResult` must be `0`. Then, the morning after the first scheduled
night, check that a backup with a ~2:00 AM timestamp exists.

Check `%BDH_HRIS_BACKUP_DIR%\backup.log` afterward for an `OK` line and a
new `hris_backup_YYYY-MM-DD_HHMMSS.sql` file.

**Retention is intentionally manual** (CLAUDE.md §2) - nothing here deletes
old backups automatically. Someone on HR/IT should periodically clear out
backups that are no longer needed; how often and how far back to keep is
an operational decision for the hospital, not something to automate away.

**HR Documents files (owner plan 2026-12-06).** Policies, manuals and blank forms that HR publishes are
stored in `secure_media\hr_documents\` (inside `BDH_HRIS_MEDIA_ROOT`). They are not in the database dump:
back up the **whole** `secure_media` folder **the same night** as the database, and restore both from the
same night. After any restore (and once as a test on the test PC), run:

```powershell
venv\Scripts\python.exe manage.py check_hr_documents
```

It only reads. It lists any file that is missing or changed and ends with `OK` when everything matches.
Please also confirm that the server's antivirus scans `secure_media` (no exclusion on that folder), that
only the HRMS service account can write it, and that no network share exposes it. Expect about 1-2 GB in
the first year. Superseded versions are kept at least 3 years (Records Officer); the HRMS never deletes them.

## 8a. Scheduled CTO jobs and the time zone

**Time zone.** All CTO deadlines (Nov 30 filing, Dec 15 use, Dec 16
carry-over reasons, the 1st-of-month effective dates) roll over at
**midnight Manila time**. The app sets `TIME_ZONE = "Asia/Manila"` with
`USE_TZ = True`, and the CTO code reads "today" with
`django.utils.timezone.localdate()`, so the date follows Manila time even
if the server clock is set to another zone. Still, set the Windows Server
time zone to **(UTC+08:00) Kuala Lumpur, Singapore** (Manila) so Task
Scheduler times below mean Manila time. Some older modules (leave,
exchange) still use the server's own date, which is one more reason to
keep the server on Manila time.

**Jobs.** Each runs through `scripts\run_manage.bat`, which moves to the
project folder (Task Scheduler starts in `C:\Windows\System32`), runs the
command, and appends its output and exit code to
`logs\scheduled-jobs.log`. `manage.py` loads `.env` from its own folder, so
the jobs use the same database as the service.

Register all of them with one script, from an **elevated** (Run as
Administrator) PowerShell prompt. Run it again after any update that adds a
job; a job with the same name is replaced, so nothing is doubled:

```powershell
cd C:\BDH-HRIS\deploy\windows
powershell -ExecutionPolicy Bypass -File .\register_jobs.ps1
```

To see when each job (and the nightly backup) last ran and whether it worked,
changing nothing:

```powershell
powershell -ExecutionPolicy Bypass -File .\register_jobs.ps1 -Status
```

`OK` = worked; `Not run yet` is normal on the first day; for `FAILED`, open
`logs\scheduled-jobs.log`. This replaces the earlier list of
`schtasks /create` lines, which failed when the project folder has a space in
its name and skipped a job when the server was off at that hour.

| Job | Command | When | What it does |
|---|---|---|---|
| CTO year-end | `cto_year_end` | **Daily, 00:30**; does nothing until Dec 17 each year | For credit whose Dec 15 use deadline has passed (and whose Dec 16 reason deadline has passed): carries it over if the COH approved a reason, holds it (not usable) while a reason waits on the COH, otherwise forfeits it and tells the employee. Also closes out credit whose deadline passed in an earlier year (e.g. a separating employee whose status was cleared after Dec 17). Skips separating employees. Running daily makes it self-heal if the server was off on Dec 17. |
| Separation lapse | `cto_separation_lapse` | Daily, **00:45** | For employees whose last day of service has passed: lapses their remaining CTO credit and any CTO claim still in the approval chain. Safe to run again. |
| Performance finalize | `pm_finalize` | Daily, **01:00** | COSP evaluation periods are planned from the contracts and opened 5 days before they end (raters are notified then). Performance results past the 5-working-day contest window become Final; deductions past their review window become Final; development-plan check-ins still not recorded 5 working days after their date are marked missed and an X7 incident is filed against the supervisor (it then follows the normal route). Also runs when the results pages open. |
| Dashboard month figures | `dashboard_snapshot --if-missing` | Daily, **01:15**; saves once a month | Saves the finished month's Dashboard figures for the Trends page, the first night it runs in a new month. Does nothing if the month is already saved or `BDH_HRIS_DASHBOARD_V2` is off. |
| Performance reminders | `pm_reminders` | Daily, **07:15** | One in-app reminder per rater at 50% and 80% of the rating time and 2 days before the due date; check-in reminders to the supervisor and employee 2 days before. |
| Forced Leave reminder | `forced_leave_reminder` | Daily, **07:20**; acts only on Dec 1 | Tells the HR Administrators how many Regular staff with 10 or more VL days have taken fewer than 5 Forced Leave days this year, with a link to the Leave Balance Report (filter "Only staff short of Forced Leave"). Nothing is deducted. Test any day with `--now`. |
| Job Orders daily | `jo_daily` | Daily, **06:30** | Does nothing before the Job Order start date (`BDH_HRIS_JOB_ORDER_START`). Then: creates the preventive maintenance job orders whose date has come (already approved, for GSU / ICTU to assign); tells the AO and GSU / ICTU once about each job order past its target; reminds the office on working days 2 and 5 after work is marked done (it never closes a job order by itself). Safe to run again. |
| License reminders | `license_reminders` | Daily, **06:45** | One in-app reminder to the employee and the HR Administrators 60 and 30 days before a license or certificate lapses, and once after it lapses. Never repeats one. Safe to run again. |
| Per diem reminders | `per_diem_reminders` | Daily, **06:50** | One in-app reminder to the traveller 5 days before a per diem liquidation is due; once overdue, one notice to the traveller and their next-level supervisor. Never repeats one. Safe to run again. |
| Purge form drafts | `formkit_purge_drafts` | Daily, **06:55** | Deletes form drafts nobody changed for `FORMKIT_DRAFT_DAYS` (15) calendar days (CLAUDE.md §28 Part C). Drafts are never requests; nothing else is touched. Safe to run again. |
| Carry-over reminders | `cto_carryover_reminders` | Daily, **07:00** | Does nothing except on the dates in `CTO_CARRYOVER_REMINDER_DATES` (default Dec 1, Dec 10, Dec 16). On those days: Supervisors/Unit Heads (or fallback submitters) and HR get the list of employees with at-risk CTO and no reason; the COH gets the count of reasons waiting for a decision. |

The old yearly task `forfeit_expired_cto` (section 13 of the earlier guide)
no longer exists. If it was scheduled on the server, delete it:
`schtasks /delete /tn "<its name>" /f`. Check with
`schtasks /query | findstr /i cto`.

**Upgrading an existing install:** migration `cto 0006_ot_cto_claims` drops
the old CTO claim and ledger tables (`CTOCreditEntry`,
`CTOCreditTransaction`) and creates the per-line credit tables. Its first
step checks those old tables: if they hold any rows, `migrate` stops with a
message and no CTO data is changed. In that case take a backup and talk to
the project owner. Existing CTO credit is entered as opening lines
(HR Administration -> CTO Opening Balances), not migrated.

## 8b. Speed check (load test)

**Test PC only.** One command; it refuses to run unless `.env` says `BDH_HRIS_TEST_SYSTEM=1`. It makes its own
database (`hris_loadtest_check`) with 200 made-up staff, removes it at the end, and never touches the usual one:

```powershell
.venv\Scripts\python.exe scripts\load_check.py --admin-user postgres
```

It asks for the `postgres` password, then takes about 5 minutes: 5 people printing at once, 30 and 60 people signing in,
opening pages, filing, approving, printing and opening reports, and two people acting on the same request at the same
second. **Pass:** the last line says `LOAD CHECK: PASSED` (95 of 100 pages within 5 seconds, errors under 0.5%, every
simultaneous action counted once).

## 8c. Server check (go-live validation and daily monitoring)

**Go-live validation, test PC only**, about 15 to 20 minutes, from an elevated (Run as Administrator) PowerShell in the
project folder:

```powershell
powershell -ExecutionPolicy Bypass -File .\deploy\windows\server_check.ps1 -Full -AdminUser postgres
```

It writes down the PC's specifications, checks `.env` and the number of threads really running, restarts the service,
registers the 11 daily jobs twice and runs each of them twice, makes a backup and restores it into a separate database,
and runs the speed check above. Send the report it names on its last line (`logs\server_check_<date>.txt`); it holds no
passwords, keys or employee data.

**Every working morning on the live server** (first month; then weekly), one minute, reads only:

```powershell
powershell -ExecutionPolicy Bypass -File .\deploy\windows\server_check.ps1
```

| The last lines say | Do this |
|---|---|
| `ALL OK` | Nothing |
| Service or login page | `Restart-Service BDH-HRIS`; if it does not stay up, read the end of `logs\service-stderr.log` |
| A daily job | Read its lines in `logs\scheduled-jobs.log`, fix the cause, then Task Scheduler -> the job -> Run. Running a job again is safe |
| Backup | Run `scripts\run_backup.bat` and read `backup.log`. No update to the system until a backup works |
| Space on drive | Copy old backups to another drive, then clear them |
| Errors | Send the last lines of `logs\service-stderr.log` (date and time are on each line) |

## 9. Day-to-day operations

**Checking if it's up:** `Get-Service BDH-HRIS`, or just browse to the
login page.

**Logs:**
- App/service output: `C:\BDH-HRIS\logs\service-stdout.log` and
  `service-stderr.log` (rotate automatically at 10 MB)
- Backup history: `<BDH_HRIS_BACKUP_DIR>\backup.log`

**Deploying a code update:**

**Always back up the database first** - a migration changes the database
structure and cannot be casually undone. Run the backup by hand, and check
that a new `.sql` file appeared before continuing:

```powershell
C:\BDH-HRIS\scripts\run_backup.bat
```

Then update:

```powershell
cd C:\BDH-HRIS
git pull
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py collectstatic --noinput
nssm restart BDH-HRIS
```

**Restoring from a backup** goes into a **new, empty** database. The damaged one is kept until everything is checked.
(`scripts\restore_test.py` proves that a backup can be restored without changing anything; run it once a month.)

```powershell
Stop-Service BDH-HRIS
createdb -h localhost -U postgres -O bdh_hris -T template0 -E UTF8 bdh_hris_restored
psql -h localhost -U bdh_hris -d bdh_hris_restored -v ON_ERROR_STOP=1 -f "D:\BDH-HRIS-Backups\hris_backup_<date>.sql"
# In .env: BDH_HRIS_DB_NAME=bdh_hris_restored   (write down the old name)
Start-Service BDH-HRIS
```

Copy back `secure_media` from the same night, run `manage.py check_hr_documents`, sign in and look at one leave and one
balance. Work entered after that backup is not in it: tell the offices from which time to enter it again.

**Going back to the version before an update (rollback):**

1. *Before anyone has used the new version* (the same evening): stop the service, `git checkout <old branch or commit>`,
   restore the backup made just before the update (above), then `collectstatic --noinput` and start the service.
   `collectstatic` is needed in both directions, or pages show an error.
2. *After real work was entered in the new version:* do not restore the old backup, because that work would be lost. Fix
   the fault in the new version. If it cannot wait, stop the service and use the paper forms.

## 9a. Version number (fixed rule, owner decision 2026-12-09)

Every page shows the version in its footer ("Kaagapay v2.4.1"; "HRMS v2.4.1" before the rebrand). The number is
**MAJOR.MINOR.PATCH** and follows one rule:

| Part | Changes when | Example |
|---|---|---|
| MAJOR | Only when the owner decides (a new generation of the system) | 2.x.x -> 3.0.0 |
| MINOR | Every **planned deploy** (Deploy 2, Deploy 3, ...); PATCH goes back to 0 | 2.4.1 -> 2.5.0 |
| PATCH | Every **fix released between planned deploys** (a hotfix) | 2.5.0 -> 2.5.1 |

- A number is used **once**. Never reuse or go back to an older number.
- The number is written in the code of each release (`HRIS_VERSION` in
  `bdh_hris/settings.py`) by the developer, in the same commit that prepares
  the release. ICTU does not type it. Leave `BDH_HRIS_VERSION` out of the
  server's `.env` (it exists only for an emergency override).
- After each update and service restart, ICTU checks that the footer shows the
  new number. If it still shows the old one, the update did not take.
- Record each release below.

| Version | Release | Date | What it holds |
|---|---|---|---|
| 2.4.1 | Deploy 2 | Dec 19-21, 2026 (planned) | Starting number chosen by the owner. The fix-r3 line, 2A stage wording and month browsing, and fix-r4 (document Back buttons, Travel Order printing rules and spacing, page footer) |
| 2.5.0 | Deploy 3 | Jan 8-10, 2027 (planned) | Job Order (jo-1, jo-2) and the go-live build |
| 2.5.1 and up | Fixes after Deploy 3 | as needed | One PATCH per fix release |

---

## 9b. System name: Kaagapay (rebrand-1)

The system shows as **Kaagapay: BDH Integrated Administrative System** (short
name **Kaagapay**). Nothing else changes for ICTU: same service, database,
folders, URLs and `.env` keys; same usernames and passwords.

- The login page shows "Formerly BDH HRMS" under the name **until Dec 31, 2026**;
  from Jan 1, 2027 it disappears by itself (no action needed). To hide it earlier,
  add `BDH_HRIS_SHOW_FORMER_NAME=0` to the server's `.env`; to move the last day,
  `BDH_HRIS_FORMER_NAME_UNTIL=YYYY-MM-DD`. Restart the service after a change.
- After the update, check: the login page says Kaagapay, the browser tab reads
  "Sign in | Kaagapay: BDH Integrated Administrative System", and the footer
  reads "Kaagapay v<version>".

---

## 10. Still outstanding (not blocked on deployment, but not done either)

Carried over from CLAUDE.md - deployment works without these, but they're
open items the project owner already flagged:

- **Email (GovMail SMTP):** CLAUDE.md §2/§11 - whether BDH's GovMail
  (Microsoft 365) tenant allows SMTP AUTH client submission on port 587, or
  needs OAuth2 app registration, hasn't been confirmed with IT/DICT yet. No
  `EMAIL_BACKEND` is configured for real sending yet; in-app notifications
  work today regardless.
- **Real biometric export columns:** the CSV/Excel importer
  (`attendance`) uses a configurable column mapping rather than hardcoded
  headers, so it's ready to be pointed at the real biometric system's
  export format whenever a sample file is available - nothing to change
  in code, just the mapping configuration once IT can provide one.

## 11. Before calling this "live" - a short QC pass

- [ ] Logged in as a test account for each role (Employee, Supervisor, HR
      Processor, HR Administrator, AO, COH, ICTU Staff, System Administrator) and
      confirmed each sees only what CLAUDE.md §3 says they should
- [ ] Submitted one of each request type end-to-end (Leave, CTO, Exchange
      of Duty, Attendance Correction, Official Business/Time/Travel/OT) and
      confirmed it routes and prints correctly
- [ ] Confirmed `BDH_HRIS_DEBUG` is `0` (or absent) in the real `.env` (a
      stray `DEBUG=1` in production would leak internal details in error pages)
- [ ] Ran `.venv\Scripts\python.exe manage.py check_pdf` and it printed **OK**
      (if not, it prints the exact reason: LibreOffice not installed, wrong
      path in `BDH_HRIS_LIBREOFFICE_PATH`, or the conversion error)
- [ ] Printed one CSC Form 6 and one COSP Leave form as PDF **from a browser
      on another PC** while the service is running, and confirmed they open
- [ ] Took a backup before the first `migrate` on the server, and before
      every update after that (see §9)
- [ ] Ran the backup once **as the scheduled task** (`LastTaskResult` 0) and
      confirmed a real `.sql` file appears; the next morning, confirmed the
      ~2:00 AM backup ran on its own
- [ ] Rebooted the server once and confirmed the BDH-HRIS service comes
      back up on its own, with no one needing to log in and start it
- [ ] Set the server's power plan to **never sleep**
- [ ] On the test PC, `server_check.ps1 -Full` ended with `ALL OK` (section 8c); on the live server, the check without
      `-Full` did too
- [ ] Deleted every test account (`test.*`) and any sample data before
      loading real employees

---

## 12. Go-live: loading the real data (HR Tools -> Data Import)

Owner decisions (2026-10-06): in-app notifications only at go-live (email
added once GovMail SMTP is confirmed); **pilot one section first**, then
everyone.

Do these in order, on the real server, after the §11 QC pass:

1. **Back up** the database (§9).
2. **HR Tools -> Data Import -> Download template.** One Excel file with
   instructions, an Employees sheet, an Opening Balances sheet and the exact
   Section/Unit names.
3. **Employees sheet.** One row per employee. An HR Administrator should run
   this import if roles (Supervisor, HR, AO, COH, ICTU) are filled in - an
   HR Processor may import employees but not roles. Upload -> read the
   preview -> fix every red row -> upload again -> **Confirm and save**.
   Nothing is saved while any row has an error.
4. **Print the password slips** shown after the import and hand each one
   to the person personally. Then click "clear slips" - they cannot be
   shown again. (If a slip is lost, the System Administrator sets a new
   password in the admin and ticks "must change password" on the employee.)
5. **Download the template again** (its Opening Balances sheet now lists
   everyone) and fill in each balance **from the leave card, as of one
   cut-over date** - e.g. the last day of the month already credited.
   Upload -> check the preview ("balance now -> leave card") -> Confirm.
6. **Spot-check about 10% of employees**: open their leave balances and
   compare with the paper leave card. HRMO signs off before go-live.
7. **Pilot:** one section uses the HRIS for 2-4 weeks, with paper kept as
   backup. Fix what they find. Then go live for everyone on an announced
   date.

Leave balances are kept to 2 decimal places.
