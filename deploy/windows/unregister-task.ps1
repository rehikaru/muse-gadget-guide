# 予定タスク「MuseGadget」を止めて、消す（register-task.ps1 の戻し方）。
#   powershell -NoProfile -ExecutionPolicy Bypass -File deploy\windows\unregister-task.ps1
$ErrorActionPreference = 'Stop'
$task = Get-ScheduledTask -TaskName 'MuseGadget' -ErrorAction SilentlyContinue
if (-not $task) { '予定タスク MuseGadget はありません（もう消えています）'; return }
Stop-ScheduledTask -TaskName 'MuseGadget' -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName 'MuseGadget' -Confirm:$false
'予定タスク MuseGadget を止めて、消しました'
