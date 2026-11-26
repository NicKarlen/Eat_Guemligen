# Registers a Windows scheduled task that runs the menu job on weekdays.
#
#   powershell -ExecutionPolicy Bypass -File scraper\install_windows_task.ps1
#   powershell -ExecutionPolicy Bypass -File scraper\install_windows_task.ps1 -Times 06:00,09:00
#
# Every run uses --retry-missing: the first run of the day (no data for today yet)
# fetches everything; later runs only retry restaurants that had no menu online yet
# and never overwrite a menu that was already found. Runs with nothing new don't commit.
#
# The task runs as the current user, only while that user is logged on. That is
# deliberate: `claude` (your Claude login) and `git push` (your Git credentials)
# both live in the user's profile. Keep the user logged in (lock the screen, don't
# sign out). "Wake to run" is enabled, so sleep is fine; shutdown is not.

param(
    [string[]]$Times = @("06:00", "08:30", "10:30"),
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

$action = New-ScheduledTaskAction -Execute $python -Argument "scraper\run_daily.py --retry-missing" -WorkingDirectory $repo
$days = "Monday", "Tuesday", "Wednesday", "Thursday", "Friday"
$triggers = $Times | ForEach-Object { New-ScheduledTaskTrigger -Weekly -DaysOfWeek $days -At $_ }
# MultipleInstances IgnoreNew: if a run is still busy when the next one is due, skip the new one
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun -ExecutionTimeLimit (New-TimeSpan -Minutes 45) `
    -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $triggers -Settings $settings `
    -Principal $principal -Description "Fetches Gümligen lunch menus, extracts them with Claude Code, pushes docs/data to GitHub." -Force | Out-Null

Write-Host "Registered '$TaskName' (Mon-Fri $($Times -join ', ')) in $repo"
Write-Host "Test it now with:  Start-ScheduledTask -TaskName '$TaskName'"
Write-Host "Logs:              $repo\scraper\logs\"
