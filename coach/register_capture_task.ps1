# Register the nightly capture job (Google Form -> Anki cards) in Windows Task Scheduler.
# Runs coach\nightly.py (capture, button rule, today's pick) every day at 23:00 with pythonw (no window).
# If the PC was off at 23:00, it runs as soon as possible after the PC starts (StartWhenAvailable).
# Log: %LOCALAPPDATA%\AnkiCoach\coach.log
# Usage:   powershell -ExecutionPolicy Bypass -File coach\register_capture_task.ps1
# Remove:  powershell -Command "Unregister-ScheduledTask -TaskName 'AnkiCoach Capture' -Confirm:$false"
param([string]$Time = "23:00", [string]$Python = "C:\Python314\pythonw.exe")

$script = Join-Path $PSScriptRoot "nightly.py"
if (-not (Test-Path $Python)) { throw "pythonw not found: $Python" }
if (-not (Test-Path $script)) { throw "nightly.py not found: $script" }

# nightly.py runs capture.py --apply, button_rule.py --apply, today_pick.py --apply in order (2026-12-08)
$action = New-ScheduledTaskAction -Execute $Python -Argument "`"$script`"" -WorkingDirectory (Split-Path $PSScriptRoot)
$trigger = New-ScheduledTaskTrigger -Daily -At $Time
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -DontStopIfGoingOnBatteries -AllowStartIfOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 4) -MultipleInstances IgnoreNew
# 4 hours: media sync may wait up to 90 min, plus AI calls and two collection syncs (review item 25, 2026-12-08)
Register-ScheduledTask -TaskName "AnkiCoach Capture" -Action $action -Trigger $trigger -Settings $settings `
    -Description "Nightly coach: capture, button rule, today's pick, guide card (coach/nightly.py). Log: %LOCALAPPDATA%\AnkiCoach\coach.log" -Force | Out-Null
Get-ScheduledTask -TaskName "AnkiCoach Capture" | Select-Object TaskName, State
