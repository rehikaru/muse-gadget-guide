# Realtek 8761B 系の USB の Bluetooth 用のファームウェア 2 つを、ble-firmware\ に置く。
#   Linux カーネルの公式の linux-firmware（git.kernel.org）の決めた版（コミット）から取り、照合値（sha256）が合う物だけを残す。
#   版: 1de22a39246513ce431de0971a6376093a94c5c1（2023-05-03「rtl_bt: Update RTL8761B BT USB firmware to 0xDFC6_D922」）。
#   2026-11-28 に、この版の 2 つのファイルを取り、sha256 が下の値と一致することを確かめた。
#   powershell -NoProfile -ExecutionPolicy Bypass -File deploy\windows\get-firmware.ps1
#   -FromFolder <フォルダー> … ネットから取らず、手で取った 2 つのファイルを照合して写す
# ファームウェアは USB の Bluetooth の中の部品に、使うたびに読み込ませる物で、PC には何も入れない。
param([string]$FromFolder = '')
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$dest = Join-Path $root 'ble-firmware'
$commit = '1de22a39246513ce431de0971a6376093a94c5c1'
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
        # ブラウザーのふりをしない名前で取る（PowerShell の既定の名前だと、git.kernel.org はロボット確認の画面を返す）
        Invoke-WebRequest -UseBasicParsing -UserAgent 'muse-gadget-guide-get-firmware (PowerShell)' -Uri ($base + $name + '?id=' + $commit) -OutFile $tmp
    }
    $hash = (Get-FileHash -Algorithm SHA256 -LiteralPath $tmp).Hash.ToLower()
    if ($hash -ne $files[$name]) {
        Remove-Item -LiteralPath $tmp -Force
        throw "$name の照合値が合いません（$hash）。置きませんでした。取るのが途中で切れたか、別の中身が届いています。docs/windows.md の 7 章を見てください。"
    }
    Move-Item -LiteralPath $tmp -Destination (Join-Path $dest $name) -Force
    "置きました: $name（sha256 一致）"
}
