<#
.SYNOPSIS
    Registers every Kaagapay background job in Windows Task Scheduler, or shows how they last ran.

.DESCRIPTION
    One list of jobs in one place (CLAUDE.md section 40; DEPLOYMENT.md section 8a).
    Run it once at go-live, and again after any update that adds a job. Safe to re-run:
    a job with the same name is replaced, nothing else is touched. The nightly backup
    (DEPLOYMENT.md section 8) is registered on its own and is only shown here, not changed.

    Every job runs scripts\run_manage.bat <command> as SYSTEM and writes to
    logs\scheduled-jobs.log. The path is quoted, so a project folder with a space in its
    name works, and a job missed while the server was off runs when it is back on.

.EXAMPLE
    # From an elevated (Run as Administrator) PowerShell prompt:
    cd C:\BDH-HRIS\deploy\windows
    powershell -ExecutionPolicy Bypass -File .\register_jobs.ps1

.EXAMPLE
    # Only show when each job last ran and whether it worked (changes nothing):
    powershell -ExecutionPolicy Bypass -File .\register_jobs.ps1 -Status
#>
param(
    [string]$ProjectDir = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path,
    [switch]$Status
)

$ErrorActionPreference = "Stop"

# Name in Task Scheduler, manage.py command, time (every day, Manila time)
$jobs = @(
    @("BDH HRIS CTO year-end",             "cto_year_end",                     "00:30"),
    @("BDH HRIS CTO separation lapse",     "cto_separation_lapse",             "00:45"),
    @("BDH HRIS Performance finalize",     "pm_finalize",                      "01:00"),
    @("BDH HRIS Dashboard month figures",  "dashboard_snapshot --if-missing",  "01:15"),
    @("BDH HRIS Job Orders daily",         "jo_daily",                         "06:30"),
    @("BDH HRIS License reminders",        "license_reminders",                "06:45"),
    @("BDH HRIS Per diem reminders",       "per_diem_reminders",               "06:50"),
    @("BDH HRIS Purge form drafts",        "formkit_purge_drafts",             "06:55"),
    @("BDH HRIS CTO carry-over reminders", "cto_carryover_reminders",          "07:00"),
    @("BDH HRIS Performance reminders",    "pm_reminders",                     "07:15"),
    @("BDH HRIS Forced Leave reminder",    "forced_leave_reminder",            "07:20")
)

if (-not $Status) {
    $admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator)
    if (-not $admin) { throw "Run this from an elevated prompt: right-click PowerShell, Run as Administrator." }

    $bat = Join-Path $ProjectDir "scripts\run_manage.bat"
    if (-not (Test-Path $bat)) { throw "Could not find $bat. Is -ProjectDir the folder that holds manage.py?" }

    $settings  = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew `
                     -ExecutionTimeLimit (New-TimeSpan -Hours 1)
    $principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
    foreach ($job in $jobs) {
        # cmd needs one extra pair of quotes around the whole line when the path itself is quoted.
        $action  = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c `"`"$bat`" $($job[1])`"" `
                       -WorkingDirectory $ProjectDir
        $trigger = New-ScheduledTaskTrigger -Daily -At $job[2]
        Register-ScheduledTask -TaskName $job[0] -Action $action -Trigger $trigger -Settings $settings `
            -Principal $principal -Force | Out-Null
        Write-Host "Registered: $($job[0]) (daily, $($job[2]))"
    }
    Write-Host ""
}

# Last result 0 = worked. 267011 = has not run yet.
$names = @($jobs | ForEach-Object { $_[0] }) + "BDH HRIS Nightly Backup"
$names | ForEach-Object {
    $task = Get-ScheduledTask -TaskName $_ -ErrorAction SilentlyContinue
    if ($task) {
        $info = $task | Get-ScheduledTaskInfo
        $result = switch ($info.LastTaskResult) { 0 { "OK" } 267011 { "Not run yet" } 267009 { "Running" } default { "FAILED ($_)" } }
        [pscustomobject]@{ Job = $task.TaskName; Result = $result; LastRun = $info.LastRunTime; NextRun = $info.NextRunTime }
    } else {
        [pscustomobject]@{ Job = $_; Result = "NOT REGISTERED"; LastRun = $null; NextRun = $null }
    }
} | Format-Table -AutoSize
