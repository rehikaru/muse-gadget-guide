# SDK トークン（gadgets.muse.ai で作った mgst_ で始まる文字列）を、状態のフォルダーに置く。
#   ふつうの PowerShell で。リポジトリのフォルダーで:
#   powershell -NoProfile -ExecutionPolicy Bypass -File deploy\windows\set-token.ps1
# 入力は画面に出ない。値はこの台本の外（画面・記録・ほかのファイル）に残さない。
param([string]$StateDir = '')
$ErrorActionPreference = 'Stop'
if (-not $StateDir) { $StateDir = if ($env:MUSEGADGET_STATE_DIR) { $env:MUSEGADGET_STATE_DIR } else { Join-Path $env:USERPROFILE '.musegadget' } }
if (-not (Test-Path $StateDir)) { throw "状態のフォルダーがありません: $StateDir （先に deploy\windows\setup.ps1）" }
$secure = Read-Host -AsSecureString 'SDK トークン（mgst_ で始まる文字列）を貼り付けて Enter'
$bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try {
    $token = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr).Trim()
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
}
if ($token -cnotmatch '^mgst_[A-Za-z0-9_-]{42}[AEIMQUYcgkosw048]$') {
    $token = $null
    throw 'トークンの形が違います（mgst_ ＋ 43 文字）。gadgets.muse.ai からもう一度コピーしてください。'
}
$path = Join-Path $StateDir 'sdk_token'
[IO.File]::WriteAllText($path, $token, (New-Object Text.UTF8Encoding($false)))
$token = $null
'保存しました: ' + $path + '（中身は表示しません）'
