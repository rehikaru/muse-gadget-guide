# 予定タスク「MuseGadget」を登録して動かす（組み合わせが済んでから）。
#   ふつうの PowerShell で（管理者でなくてよい）。リポジトリのフォルダーで:
#   powershell -NoProfile -ExecutionPolicy Bypass -File deploy\windows\register-task.ps1
# 中身: 自分がサインインしたときに .venv の pythonw で「gadget.cli run」を動かす。
#       止まったら 1 分後に動かし直す。同時に 2 つは動かさない。
# 戻し方: deploy\windows\unregister-task.ps1
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$python = Join-Path $root '.venv\Scripts\pythonw.exe'
if (-not (Test-Path $python)) { throw ".venv がありません: $python （先に deploy\windows\setup.ps1）" }
$action = New-ScheduledTaskAction -Execute $python -Argument '-X utf8 -m gadget.cli run' -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
    -MultipleInstances IgnoreNew -StartWhenAvailable
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName 'MuseGadget' -Action $action -Trigger $trigger -Settings $settings `
    -Principal $principal -Description 'Muse gadget (Windows): keeps this PC connected to Muse.' | Out-Null
Start-ScheduledTask -TaskName 'MuseGadget'
'予定タスク MuseGadget を登録して、動かしました'
