# Registers a Windows scheduled task that runs the daily menu job on weekdays.
#
#   powershell -ExecutionPolicy Bypass -File scraper\install_windows_task.ps1            # 05:00
#   powershell -ExecutionPolicy Bypass -File scraper\install_windows_task.ps1 -At 05:30
#
# The task runs as the current user, only while that user is logged on. That is
# deliberate: `claude` (your Claude login) and `git push` (your Git credentials)
# both live in the user's profile. Keep the user logged in (lock the screen, don't
# sign out) and disable sleep, or allow "wake to run" below.

param(
    [string]$At = "05:00",
    [string]$TaskName = "EatGuemligen daily menus"
)

$ErrorActionPreference = "Stop"
$repo = (Resolve-Path "$PSScriptRoot\..").Path
$python = Join-Path $repo ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    throw "No virtualenv found at $python. Run: python -m venv .venv; .venv\Scripts\pip install -r scraper\requirements.txt; .venv\Scripts\python -m playwright install chromium"
}
if (-not (Get-Command claude -ErrorAction SilentlyContinue)) {
    throw "The 'claude' CLI is not on PATH. Install Claude Code and log in once interactively (run: claude)."
}

$action = New-ScheduledTaskAction -Execute $python -Argument "scraper\run_daily.py" -WorkingDirectory $repo
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday, Tuesday, Wednesday, Thursday, Friday -At $At
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun -ExecutionTimeLimit (New-TimeSpan -Hours 1) `
    -RestartCount 2 -RestartInterval (New-TimeSpan -Minutes 15)
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
    -Principal $principal -Description "Fetches Gümligen lunch menus, extracts them with Claude Code, pushes docs/data to GitHub." -Force | Out-Null

Write-Host "Registered '$TaskName' (Mon-Fri $At) in $repo"
Write-Host "Test it now with:  Start-ScheduledTask -TaskName '$TaskName'"
Write-Host "Logs:              $repo\scraper\logs\"
