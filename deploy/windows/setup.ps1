# Muse ガジェット（Windows 版）: Python の環境（.venv）と、状態のフォルダーを作る。
#   ふつうの PowerShell で（管理者でなくてよい）。リポジトリのフォルダーで:
#   powershell -NoProfile -ExecutionPolicy Bypass -File deploy\windows\setup.ps1 -Ble
#     -Ble       … Bluetooth の組み合わせ用の部品（bumble）も入れる（最初は付ける）
#     -Uv        … uv.exe の場所（PATH にあれば要らない）
#     -StateDir  … 状態のフォルダー（既定: %USERPROFILE%\.musegadget）
# 入れる物は PyPI 公式（https://pypi.org/simple）から、requirements*.lock の版と照合値（sha256）が合う物だけ。
# 予定タスクの登録・トークンの保存はしない（別の手順）。何度動かしてもかまわない。
param([switch]$Ble, [string]$Uv = '', [string]$StateDir = '')
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
if (-not $Uv) {
    $cmd = Get-Command uv -ErrorAction SilentlyContinue
    if (-not $cmd) { throw 'uv が見つかりません。docs/windows.md の 3-5 の 1 で入れて、PowerShell を開き直してください。' }
    $Uv = $cmd.Source
}
if (-not $StateDir) { $StateDir = if ($env:MUSEGADGET_STATE_DIR) { $env:MUSEGADGET_STATE_DIR } else { Join-Path $env:USERPROFILE '.musegadget' } }
$venv = Join-Path $root '.venv'
$py = Join-Path $venv 'Scripts\python.exe'
$lock = if ($Ble) { Join-Path $PSScriptRoot 'requirements-ble.lock' } else { Join-Path $PSScriptRoot 'requirements.lock' }

if (-not (Test-Path $py)) {
    & $Uv venv --python 3.15 $venv
    if ($LASTEXITCODE -ne 0) { throw "uv venv がうまくいきませんでした（$LASTEXITCODE）" }
}
& $Uv pip install --python $py --require-hashes --index-url https://pypi.org/simple -r $lock
if ($LASTEXITCODE -ne 0) { throw "uv pip install がうまくいきませんでした（$LASTEXITCODE）" }

# 状態のフォルダー: SDK トークンと組み合わせの鍵が入る。自分・SYSTEM・Administrators だけが読める形にする
if (-not (Test-Path $StateDir)) { New-Item -ItemType Directory -Path $StateDir | Out-Null }
& icacls $StateDir /inheritance:r /grant:r "$($env:USERNAME):(OI)(CI)F" "SYSTEM:(OI)(CI)F" "*S-1-5-32-544:(OI)(CI)F" | Out-Null
if ($LASTEXITCODE -ne 0) { throw "icacls がうまくいきませんでした（$LASTEXITCODE）" }

$env:MUSEGADGET_STATE_DIR = $StateDir
& (Join-Path $root 'musegadget-win.cmd') doctor
'準備ができました（上の [NG] はまだ済んでいない手順です。docs/windows.md を続けてください）'
