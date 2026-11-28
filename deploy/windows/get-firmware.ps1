# Realtek 8761B 系の USB の Bluetooth 用のファームウェア 2 つを、ble-firmware\ に置く。
#   Linux カーネルの公式の linux-firmware（git.kernel.org）から取り、照合値（sha256）が合う物だけを残す。
#   powershell -NoProfile -ExecutionPolicy Bypass -File deploy\windows\get-firmware.ps1
#   -FromFolder <フォルダー> … ネットから取らず、手で取った 2 つのファイルを照合して写す
# ファームウェアは USB の Bluetooth の中の部品に、使うたびに読み込ませる物で、PC には何も入れない。
param([string]$FromFolder = '')
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$dest = Join-Path $root 'ble-firmware'
$base = 'https://git.kernel.org/pub/scm/linux/kernel/git/firmware/linux-firmware.git/plain/rtl_bt/'
$files = [ordered]@{
    'rtl8761bu_fw.bin'     = '1d7a9597349ad89344fa16c1913d3e39e9a12e966e417ca16871bc79bbe59edb'
    'rtl8761bu_config.bin' = '6c28a3f07c6a30ed208c4b64862a23f02b7d93543ea980edd24df16bab45095f'
}
if (-not (Test-Path $dest)) { New-Item -ItemType Directory -Path $dest | Out-Null }
foreach ($name in $files.Keys) {
    $tmp = Join-Path $dest ($name + '.download')
    if ($FromFolder) {
        Copy-Item -LiteralPath (Join-Path $FromFolder $name) -Destination $tmp -Force
    } else {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -UseBasicParsing -Uri ($base + $name) -OutFile $tmp
    }
    $hash = (Get-FileHash -Algorithm SHA256 -LiteralPath $tmp).Hash.ToLower()
    if ($hash -ne $files[$name]) {
        Remove-Item -LiteralPath $tmp -Force
        throw "$name の照合値が合いません（$hash）。置きませんでした。linux-firmware が新しくなった可能性があります。docs/windows.md の 3-6 を見てください。"
    }
    Move-Item -LiteralPath $tmp -Destination (Join-Path $dest $name) -Force
    "置きました: $name（sha256 一致）"
}
