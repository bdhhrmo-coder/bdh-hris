<#
.SYNOPSIS
    Checks the Kaagapay server and writes one report file (DEPLOYMENT.md section 8c).

.DESCRIPTION
    Without -Full: a one-minute check that only READS. Safe on the live server. Is the service running, does the page
    answer, is the database reachable, did last night's backup and the 11 daily jobs work, were there errors, is there
    space on the disk, are the .env settings right.

    With -Full: the go-live validation. TEST PC ONLY (it refuses unless .env says BDH_HRIS_TEST_SYSTEM=1). It also
    registers the 11 daily jobs and runs each of them twice, restarts the service, makes a backup and restores it into a
    separate database, and measures the speed with many made-up people. About 15 to 20 minutes.

    The report is logs\server_check_<date>.txt. It holds no passwords, keys or employee data.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\deploy\windows\server_check.ps1

.EXAMPLE
    # Test PC, from an elevated (Run as Administrator) PowerShell. It asks for the postgres password.
    powershell -ExecutionPolicy Bypass -File .\deploy\windows\server_check.ps1 -Full -AdminUser postgres
#>
param(
    [string]$ProjectDir = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path,
    [string]$ServiceName = "BDH-HRIS",
    [string]$AdminUser = "",
    [switch]$Full
)

$ErrorActionPreference = "Continue"
Set-Location $ProjectDir
$python = Join-Path $ProjectDir ".venv\Scripts\python.exe"
New-Item -ItemType Directory -Force -Path (Join-Path $ProjectDir "logs") | Out-Null
$report = Join-Path $ProjectDir ("logs\server_check_{0:yyyy-MM-dd_HHmm}.txt" -f (Get-Date))
$script:problems = @()

function Say([string]$text) { Write-Host $text; Add-Content -Path $report -Value $text -Encoding UTF8 }
function Title([string]$text) { Say ""; Say "== $text" }
function Check([string]$what, [bool]$ok, [string]$detail) {
    if ($ok) { Say "OK       $what  $detail" } else { Say "PROBLEM  $what  $detail"; $script:problems += $what }
}
function Run([string]$exe, [string[]]$arguments) {
    # Runs a program, copies what it says into the report, and leaves its exit code in $script:code.
    & $exe @arguments 2>&1 | ForEach-Object { Say "    $_" }
    $script:code = $LASTEXITCODE
}

# .env, without ever printing a password or key
$envFile = Join-Path $ProjectDir ".env"
$cfg = @{}
if (Test-Path $envFile) {
    foreach ($line in Get-Content $envFile -Encoding UTF8) {
        if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$') { $cfg[$matches[1]] = $matches[2].Trim('"').Trim("'") }
    }
}
$isTest = $cfg["BDH_HRIS_TEST_SYSTEM"] -eq "1"
$port = if ($cfg["BDH_HRIS_PORT"]) { $cfg["BDH_HRIS_PORT"] } else { "8000" }
$wanted = if ($cfg["BDH_HRIS_THREADS"]) { [int]$cfg["BDH_HRIS_THREADS"] } else { 8 }

if ($Full) {
    if (-not $isTest) { throw "Refused: -Full is for the test PC only (BDH_HRIS_TEST_SYSTEM=1 in .env). Nothing was done." }
    $me = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
    if (-not $me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw "Run -Full from an elevated prompt: right-click PowerShell, Run as Administrator. Nothing was done."
    }
}

function Test-Page {
    # Milliseconds the login page took, or -1 when it did not answer.
    try {
        $t = [Diagnostics.Stopwatch]::StartNew()
        $r = Invoke-WebRequest -UseBasicParsing -TimeoutSec 15 -Uri "http://127.0.0.1:$port/hris/login/"
        if ($r.StatusCode -eq 200) { return [int]$t.ElapsedMilliseconds }
    } catch { }
    return -1
}

function Check-Service {
    $svc = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
    if ($svc) { Check "Windows service $ServiceName" ($svc.Status -eq "Running") "$($svc.Status), starts: $($svc.StartType)" }
    else { Check "Windows service $ServiceName" $false "not installed (deploy\windows\install_service.ps1)" }
    $ms = Test-Page
    Check "Login page answers on port $port" ($ms -ge 0) $(if ($ms -ge 0) { "$ms ms" } else { "no answer" })
    $said = Get-Content "logs\service-stdout.log" -ErrorAction SilentlyContinue | Select-String "serving on" | Select-Object -Last 1
    $proc = Get-CimInstance Win32_Process -Filter "Name like 'python%'" | Where-Object { $_.CommandLine -like "*serve.py*" } |
        Sort-Object ThreadCount -Descending | Select-Object -First 1
    $running = if ("$said" -match '\((\d+) threads\)') { [int]$matches[1] } else { 0 }
    Check "Pages handled at once (threads)" ($running -ge 8) ".env asks for $wanted; the running system says $running; Windows counts $($proc.ThreadCount) threads in the program (it adds a few of its own)"
    if ($proc) { Say ("    Memory used by the system: {0:N0} MB; running since {1}" -f ($proc.WorkingSetSize / 1MB), $proc.CreationDate) }
}

$jobNames = @(Select-String -Path (Join-Path $PSScriptRoot "register_jobs.ps1") -Pattern '@\("(BDH HRIS [^"]+)",\s*"([^"]+)",\s*"([^"]+)"\)' |
    ForEach-Object { ,@($_.Matches[0].Groups[1].Value, $_.Matches[0].Groups[2].Value, $_.Matches[0].Groups[3].Value) })

function Check-Jobs([bool]$recent) {
    foreach ($job in $jobNames) {
        $task = @(Get-ScheduledTask -TaskName $job[0] -ErrorAction SilentlyContinue)
        if ($task.Count -ne 1) { Check $job[0] $false "registered $($task.Count) time(s); it must be 1"; continue }
        $info = $task[0] | Get-ScheduledTaskInfo
        $at = ([datetime]$task[0].Triggers[0].StartBoundary).ToString("HH:mm")
        $ok = ($info.LastTaskResult -eq 0) -and ($at -eq $job[2]) -and ($task[0].Principal.UserId -eq "SYSTEM") -and ($task[0].State -ne "Disabled")
        if ($recent) { $ok = $ok -and ($info.LastRunTime -gt (Get-Date).AddHours(-26)) }
        Check $job[0] $ok "result $($info.LastTaskResult), last run $($info.LastRunTime), daily at $at, as $($task[0].Principal.UserId), next $($info.NextRunTime)"
    }
}

Say "Kaagapay server check, $(Get-Date -Format 'yyyy-MM-dd HH:mm'), $(if ($Full) { 'FULL validation' } else { 'daily check (reads only)' })"
Say "Computer: $env:COMPUTERNAME ($(if ($isTest) { 'test system' } else { 'NOT marked as a test system' }))"
Say "Code: $(git rev-parse --abbrev-ref HEAD 2>$null) $(git rev-parse --short HEAD 2>$null)"

Title "Computer"
$os = Get-CimInstance Win32_OperatingSystem
$cpu = @(Get-CimInstance Win32_Processor)
Say "    Windows: $($os.Caption) $($os.Version), $($os.OSArchitecture); last start $($os.LastBootUpTime)"
Say "    Processor: $($cpu[0].Name.Trim()), $(($cpu | Measure-Object NumberOfCores -Sum).Sum) cores, $(($cpu | Measure-Object NumberOfLogicalProcessors -Sum).Sum) logical; load now $($cpu[0].LoadPercentage)%"
Say ("    Memory: {0:N1} GB, free {1:N1} GB" -f ($os.TotalVisibleMemorySize / 1MB), ($os.FreePhysicalMemory / 1MB))
foreach ($d in @(Get-PhysicalDisk -ErrorAction SilentlyContinue)) { Say ("    Disk: {0}, {1}, {2:N0} GB, health {3}" -f $d.FriendlyName, $d.MediaType, ($d.Size / 1GB), $d.HealthStatus) }
foreach ($v in @(Get-CimInstance Win32_LogicalDisk -Filter "DriveType=3")) {
    Check "Space on drive $($v.DeviceID)" ($v.FreeSpace -gt 10GB) ("{0:N0} GB free of {1:N0} GB" -f ($v.FreeSpace / 1GB), ($v.Size / 1GB))
}
foreach ($n in @(Get-NetAdapter -Physical -ErrorAction SilentlyContinue | Where-Object Status -eq "Up")) { Say "    Network: $($n.InterfaceDescription), $($n.LinkSpeed)" }
$tz = Get-TimeZone
Check "Time zone is Manila time (UTC+8)" ($tz.BaseUtcOffset.TotalHours -eq 8) $tz.DisplayName

Title "Programs"
Run $python @("--version")
Run $python @("-m", "pip", "check")
Check "Python packages" ($script:code -eq 0) ""
if ($cfg["BDH_HRIS_PG_DUMP_PATH"]) { Run $cfg["BDH_HRIS_PG_DUMP_PATH"] @("--version") }
Get-Service -Name "postgresql*" -ErrorAction SilentlyContinue | ForEach-Object { Check "Database service $($_.Name)" ($_.Status -eq "Running") "$($_.Status)" }
Run $python @("manage.py", "migrate", "--check")
Check "Database answers and is up to date with the code" ($script:code -eq 0) ""
Run $python @("manage.py", "check_pdf")
Check "Forms can be printed (LibreOffice)" ($script:code -eq 0) ""

Title "Settings (.env)"
Check ".env file" (Test-Path $envFile) ""
Check "Own secret key is set" (($cfg["BDH_HRIS_SECRET_KEY"]).Length -ge 40 -and $cfg["BDH_HRIS_SECRET_KEY"] -notlike "django-insecure*") "(the key itself is not shown)"
Check "Debug is off" ($cfg["BDH_HRIS_DEBUG"] -ne "1") ""
Check "Database name is set" ([bool]$cfg["BDH_HRIS_DB_NAME"]) "$($cfg['BDH_HRIS_DB_NAME'])"
Check "BDH_HRIS_THREADS is 8 or blank" ($wanted -ge 8) "now: $wanted"
if ($Full -and (Get-Service -Name $ServiceName -ErrorAction SilentlyContinue)) {
    Title "Restart of the service"
    $t = [Diagnostics.Stopwatch]::StartNew()
    Restart-Service -Name $ServiceName -Force
    while ((Test-Page) -lt 0 -and $t.Elapsed.TotalSeconds -lt 90) { Start-Sleep 1 }
    Check "The page is back after a restart" ((Test-Page) -ge 0) ("{0:N0} seconds" -f $t.Elapsed.TotalSeconds)
}
Title "Service"
Check-Service

if ($Full) {
    Title "The 11 daily jobs: register twice, run twice"
    foreach ($round in 1, 2) {
        Run "powershell.exe" @("-ExecutionPolicy", "Bypass", "-File", (Join-Path $PSScriptRoot "register_jobs.ps1"), "-ProjectDir", $ProjectDir)
    }
    Check "Number of jobs in the list" ($jobNames.Count -eq 11) "$($jobNames.Count)"
    $counts = @{}
    foreach ($round in 1, 2) {
        foreach ($job in $jobNames) {
            $before = (Get-ScheduledTaskInfo -TaskName $job[0]).LastRunTime
            Start-ScheduledTask -TaskName $job[0]
            $t = [Diagnostics.Stopwatch]::StartNew()
            do { Start-Sleep 1; $state = (Get-ScheduledTask -TaskName $job[0]).State; $last = (Get-ScheduledTaskInfo -TaskName $job[0]).LastRunTime
            } while (($state -eq "Running" -or $last -eq $before) -and $t.Elapsed.TotalSeconds -lt 300)
        }
        Say "    Results after round ${round}:"
        Check-Jobs $true
        $counts[$round] = @(& $python scripts/row_counts.py)
    }
    $changed = @(Compare-Object $counts[1] $counts[2] | Where-Object SideIndicator -eq "=>" | ForEach-Object InputObject)
    Check "Running the jobs again adds nothing twice" ($changed.Count -eq 0 -and $counts[1].Count -gt 50 -and $counts[2].Count -eq $counts[1].Count) "$($counts[2].Count) tables compared $($changed -join '; ')"
    & (Join-Path $ProjectDir "scripts\run_manage.bat") "no_such_job" | Out-Null
    Check "A job that fails is reported as failed" ($LASTEXITCODE -ne 0) "exit code $LASTEXITCODE for a job that does not exist (made on purpose)"
    Say "    Last lines of logs\scheduled-jobs.log:"
    Get-Content "logs\scheduled-jobs.log" -Tail 12 | ForEach-Object { Say "    $_" }
} else {
    Title "The 11 daily jobs"
    Check-Jobs $true
}

Title "Backup"
$dir = if ($cfg["BDH_HRIS_BACKUP_DIR"]) { $cfg["BDH_HRIS_BACKUP_DIR"] } else { Join-Path $ProjectDir "backups" }
$nightly = Get-ScheduledTask -TaskName "BDH HRIS Nightly Backup" -ErrorAction SilentlyContinue
Check "Nightly backup is registered" ([bool]$nightly) "(DEPLOYMENT.md section 8)"
if ($Full) {
    $more = @("scripts/restore_test.py"); if ($AdminUser) { $more += @("--admin-user", $AdminUser) }
    Say "    Making a backup and restoring it into a separate database. Type the $AdminUser password if asked."
    Run $python $more
    Check "A backup can be restored" ($script:code -eq 0) ""
}
$newest = Get-ChildItem $dir -Filter "hris_backup_*.sql" -ErrorAction SilentlyContinue | Sort-Object LastWriteTime | Select-Object -Last 1
Check "Backup from the last 26 hours" ($newest -and $newest.LastWriteTime -gt (Get-Date).AddHours(-26) -and $newest.Length -gt 0) $(if ($newest) { "{0}, {1:N1} MB" -f $newest.Name, ($newest.Length / 1MB) } else { "none in $dir" })
Say "    Uploaded files (secure_media) are not in this backup: ICTU copies that folder the same night."

if ($Full) {
    Title "Speed with many made-up people"
    $more = @("scripts/load_check.py"); if ($AdminUser) { $more += @("--admin-user", $AdminUser) }
    Say "    About 5 minutes. Type the $AdminUser password if asked."
    Run $python $more
    Check "Speed, printing and simultaneous actions" ($script:code -eq 0) ""
}

Title "Errors in the last 24 hours (logs\service-stderr.log)"
$since = (Get-Date).AddHours(-24).ToString("yyyy-MM-dd HH:mm:ss")
$errors = @(Get-Content "logs\service-stderr.log" -Tail 5000 -ErrorAction SilentlyContinue | Where-Object {
    $_ -match '^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),\d+ (ERROR|CRITICAL) ' -and $matches[1] -ge $since })
Check "No errors" ($errors.Count -eq 0) "$($errors.Count) found"
$errors | Select-Object -Last 10 | ForEach-Object { Say "    $_" }

Title "Result"
if ($script:problems.Count) { Say "$($script:problems.Count) PROBLEM(S): $($script:problems -join '; ')" } else { Say "ALL OK" }
Say "Report: $report"
exit [int]($script:problems.Count -gt 0)
