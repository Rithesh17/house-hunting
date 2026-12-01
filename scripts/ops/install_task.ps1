# Register (or re-register) the scheduled house-hunting refresh for the current user.
#   powershell -ExecutionPolicy Bypass -File scripts\ops\install_task.ps1          # install / update
#   powershell -ExecutionPolicy Bypass -File scripts\ops\install_task.ps1 -Remove  # uninstall
# Triggers (user, 2026-12-01): at every log-on (machine turned on; 3-minute delay for the network)
# and every 4 hours after that while the session stays up. "Run only when logged on" because the
# by-hand browser stages need a desktop for headful Chrome. A missed run (asleep/off) starts when
# the machine is available again; a run still going blocks the next one (IgnoreNew).
param([switch]$Remove)

$NAME    = 'HouseHunting-Refresh'
$SCRIPT  = (Resolve-Path (Join-Path $PSScriptRoot 'win_refresh.ps1')).Path
$PROJECT = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path

if (Get-ScheduledTask -TaskName $NAME -ErrorAction SilentlyContinue) {
    Unregister-ScheduledTask -TaskName $NAME -Confirm:$false
}
if ($Remove) { "Removed $NAME."; return }

$user   = "$env:USERDOMAIN\$env:USERNAME"
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -WorkingDirectory $PROJECT `
          -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$SCRIPT`""

$logon = New-ScheduledTaskTrigger -AtLogOn -User $user
$logon.Delay = 'PT3M'
# repeat every 4 hours for as long as the session stays up (no Duration = indefinitely)
$logon.Repetition = (New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Hours 4)).Repetition

# plus a plain 4-hourly clock from install time, so the current session is covered without a
# re-logon (win_refresh.ps1 skips a run that starts within 90 min of the previous one)
$clock = New-ScheduledTaskTrigger -Once -At (Get-Date).AddHours(4) -RepetitionInterval (New-TimeSpan -Hours 4)

$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew `
            -ExecutionTimeLimit (New-TimeSpan -Hours 3) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $NAME -Action $action -Trigger @($logon, $clock) -Settings $settings `
    -Principal $principal -Description 'House hunting: fetch + headless Claude vet + best-of-run Telegram (logon, then every 4h)' | Out-Null
Get-ScheduledTask -TaskName $NAME | Select-Object TaskName, State
(Get-ScheduledTask -TaskName $NAME).Triggers | Select-Object Delay, @{n='Every';e={$_.Repetition.Interval}}, @{n='For';e={$_.Repetition.Duration}}
