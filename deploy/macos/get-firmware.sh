#!/bin/bash
# Realtek 8761B 系の USB の Bluetooth 用のファームウェア 2 つを、ble-firmware/ に置く（Windows 版の get-firmware.ps1 と同じ物）。
#   Linux カーネルの公式の linux-firmware（git.kernel.org）の決まった版から取り、照合値（sha256）が合う物だけを残す。
#   bash deploy/macos/get-firmware.sh
#   --from-folder <フォルダー> … ネットから取らず、手で取った 2 つのファイルを照合して写す
# ファームウェアは USB の Bluetooth の中の部品に、使うたびに読み込ませる物で、Mac には何も入れない。
set -eu
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
DEST="$ROOT/ble-firmware"
FROM=""
[ "${1:-}" = "--from-folder" ] && FROM="${2:?--from-folder の後ろにフォルダー}"
BASE='https://git.kernel.org/pub/scm/linux/kernel/git/firmware/linux-firmware.git/plain/rtl_bt/'
COMMIT='1de22a39246513ce431de0971a6376093a94c5c1'   # 決まった版（Windows 版の get-firmware.ps1 と同じ）
mkdir -p "$DEST"
for pair in \
  "rtl8761bu_fw.bin 1d7a9597349ad89344fa16c1913d3e39e9a12e966e417ca16871bc79bbe59edb" \
  "rtl8761bu_config.bin 6c28a3f07c6a30ed208c4b64862a23f02b7d93543ea980edd24df16bab45095f"; do
  name="${pair%% *}"; want="${pair#* }"
  tmp="$DEST/$name.download"
  if [ -n "$FROM" ]; then
    cp -f "$FROM/$name" "$tmp"
  else
    curl -fsSL --proto '=https' --tlsv1.2 -o "$tmp" "$BASE$name?id=$COMMIT"
  fi
  got="$(/usr/bin/shasum -a 256 "$tmp" | cut -d' ' -f1)"
  if [ "$got" != "$want" ]; then
    rm -f "$tmp"
    echo "$name の照合値が合いません（$got）。置きませんでした。linux-firmware が新しくなった可能性があります。docs/macos.md の 7 章を見てください。" >&2
    exit 1
  fi
  mv -f "$tmp" "$DEST/$name"
  echo "置きました: $name（sha256 一致）"
done
