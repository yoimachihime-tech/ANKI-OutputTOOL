# Register the morning coach job (00 board name and today's plan card) in Windows Task Scheduler.
# Runs coach\nightly.py morning (the morning set in SETS: deck moves and limits, stories, board) every day at 04:30 with pythonw (no window).
# 04:30 = after Anki's day rollover (04:00), so yesterday's answers are complete.
# If the PC was off at 04:30, it runs as soon as possible after the PC starts (StartWhenAvailable).
# Log: %LOCALAPPDATA%\AnkiCoach\coach.log
# Usage:   powershell -ExecutionPolicy Bypass -File coach\register_morning_task.ps1
# Remove:  powershell -Command "Unregister-ScheduledTask -TaskName 'AnkiCoach Morning' -Confirm:$false"
param([string]$Time = "04:30", [string]$Again = "12:00", [string]$Python = "C:\Python314\pythonw.exe")
# A second run at 12:00 picks up a missed morning (night run held the lock, PC asleep) and late iPhone syncs.
# When nothing changed it only logs "nothing to change" (review list 3, 2026-12-08).

$script = Join-Path $PSScriptRoot "nightly.py"
if (-not (Test-Path $Python)) { throw "pythonw not found: $Python" }
if (-not (Test-Path $script)) { throw "nightly.py not found: $script" }

$action = New-ScheduledTaskAction -Execute $Python -Argument "`"$script`" morning" -WorkingDirectory (Split-Path $PSScriptRoot)
$trigger = @((New-ScheduledTaskTrigger -Daily -At $Time), (New-ScheduledTaskTrigger -Daily -At $Again))
# 5 hours: the step limits of the morning set in nightly.py (180 min) + the lock wait (60 min) + room.
# coach/test_nightly.py checks this against SETS (completion review, 2026-12-08).
# -WakeToRun: wake the PC from sleep at 04:30, so the deck settings are written before the iPhone studies
# (deck_limits.py and move_shuujuku.py do not write after the day's first answer; 2026-12-08 review 1).
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun -DontStopIfGoingOnBatteries -AllowStartIfOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 5) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName "AnkiCoach Morning" -Action $action -Trigger $trigger -Settings $settings `
    -Description "Morning coach: 00 board name and plan card (coach/nightly.py morning). Log: %LOCALAPPDATA%\AnkiCoach\coach.log" -Force | Out-Null
Get-ScheduledTask -TaskName "AnkiCoach Morning" | Select-Object TaskName, State
