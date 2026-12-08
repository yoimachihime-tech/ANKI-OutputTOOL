# Register the nightly capture job (Google Form -> Anki cards) in Windows Task Scheduler.
# Runs coach\nightly.py (the night set in SETS) every day at 23:00 with pythonw (no window).
# If the PC was off at 23:00, it runs as soon as possible after the PC starts (StartWhenAvailable).
# Log: %LOCALAPPDATA%\AnkiCoach\coach.log
# Usage:   powershell -ExecutionPolicy Bypass -File coach\register_capture_task.ps1
# Remove:  powershell -Command "Unregister-ScheduledTask -TaskName 'AnkiCoach Capture' -Confirm:$false"
param([string]$Time = "23:00", [string]$Python = "C:\Python314\pythonw.exe")

$script = Join-Path $PSScriptRoot "nightly.py"
if (-not (Test-Path $Python)) { throw "pythonw not found: $Python" }
if (-not (Test-Path $script)) { throw "nightly.py not found: $script" }

# nightly.py runs the steps of its night set in order (see SETS in nightly.py)
$action = New-ScheduledTaskAction -Execute $Python -Argument "`"$script`"" -WorkingDirectory (Split-Path $PSScriptRoot)
$trigger = New-ScheduledTaskTrigger -Daily -At $Time
# -WakeToRun: wake the PC from sleep at 23:00 (the night set must finish before the morning set at 04:30)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun -DontStopIfGoingOnBatteries -AllowStartIfOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 9) -MultipleInstances IgnoreNew
# 9 hours: the step limits of the night set in nightly.py (450 min) + the lock wait (60 min) + room.
# coach/test_nightly.py checks this against SETS (completion review, 2026-12-08).
Register-ScheduledTask -TaskName "AnkiCoach Capture" -Action $action -Trigger $trigger -Settings $settings `
    -Description "Nightly coach: night set of coach/nightly.py (capture, weak cards, stories, button rule, today's pick, publish). Log: %LOCALAPPDATA%\AnkiCoach\coach.log" -Force | Out-Null
Get-ScheduledTask -TaskName "AnkiCoach Capture" | Select-Object TaskName, State
