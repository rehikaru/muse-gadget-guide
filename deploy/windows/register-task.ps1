# 予定タスク「MuseGadget」を登録して動かす（組み合わせが済んでから）。
#   ふつうの PowerShell で（管理者でなくてよい）。リポジトリのフォルダーで:
#   powershell -NoProfile -ExecutionPolicy Bypass -File deploy\windows\register-task.ps1
#     -StateDir  … 状態のフォルダー（setup.ps1 の -StateDir と同じ物。既定: MUSEGADGET_STATE_DIR か %USERPROFILE%\.musegadget）
#                  予定タスクの常駐に、MUSEGADGET_STATE_DIR の代わりに「run --state-dir」で渡す
# 中身: 自分がサインインしたときに .venv の pythonw で「gadget.cli run」を動かす。
#       「失敗したら 1 分ごとに動かし直す（最大 999 回）」の設定を入れる（本当に動き直すかは未確認）。
#       同時に 2 つは動かさない。
# 戻し方: deploy\windows\unregister-task.ps1
param([string]$StateDir = '')
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$python = Join-Path $root '.venv\Scripts\pythonw.exe'
if (-not (Test-Path $python)) { throw ".venv がありません: $python （先に deploy\windows\setup.ps1）" }
if (-not $StateDir -and $env:MUSEGADGET_STATE_DIR) { $StateDir = $env:MUSEGADGET_STATE_DIR }
$argument = '-X utf8 -m gadget.cli run'
if ($StateDir) { $argument += ' --state-dir "' + $StateDir.TrimEnd('\') + '"' }
$action = New-ScheduledTaskAction -Execute $python -Argument $argument -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
    -MultipleInstances IgnoreNew -StartWhenAvailable
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName 'MuseGadget' -Action $action -Trigger $trigger -Settings $settings `
    -Principal $principal -Description 'Muse gadget (Windows): keeps this PC connected to Muse.' | Out-Null
Start-ScheduledTask -TaskName 'MuseGadget'
'予定タスク MuseGadget を登録して、動かしました'
