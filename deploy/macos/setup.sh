#!/bin/bash
# Muse ガジェット（Mac 版）: Python の環境（.venv）と、状態のフォルダーを作る。
#   ターミナルで（sudo は要らない）。リポジトリのフォルダーで:
#   bash deploy/macos/setup.sh --ble
#     --ble        … Bluetooth の組み合わせ用の部品（bumble）も入れる（最初は付ける）
#     --uv <場所>   … uv の場所（PATH か ~/.local/bin にあれば要らない）
#     --state-dir <場所> … 状態のフォルダー（既定: ~/.musegadget）
# 入れる物は PyPI 公式（https://pypi.org/simple）から、requirements*.lock の版と照合値（sha256）が合う物だけ。
#   Apple シリコンだけ: Windows 版と同じ deploy/windows/requirements*.lock（Mac 用の部品の照合値も入っている）
#   Intel の Mac は対象外（暗号の部品 cryptography の、弱点の直った版に Intel の Mac 用が無いため。docs/macos.md の 1 章）
# front.sh 用の timeout と sha256sum を .venv/shims に置く（macOS には無いため。中身は bin/*.sh）。
# LaunchAgent の登録・トークンの保存はしない（別の手順）。何度動かしてもかまわない。
set -eu
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
BLE=""; UV=""; STATE_DIR="${MUSEGADGET_STATE_DIR:-$HOME/.musegadget}"
while [ $# -gt 0 ]; do
  case "$1" in
    --ble) BLE=1 ;;
    --uv) UV="${2:?--uv の後ろに場所}"; shift ;;
    --state-dir) STATE_DIR="${2:?--state-dir の後ろに場所}"; shift ;;
    *) echo "知らない指定です: $1" >&2; exit 2 ;;
  esac
  shift
done
die() { echo "$*" >&2; exit 1; }

[ "$(uname -s)" = "Darwin" ] || die "Mac で動かします（今: $(uname -s)）"
if [ -z "$UV" ]; then
  UV="$(command -v uv 2>/dev/null || true)"
  [ -n "$UV" ] || { [ -x "$HOME/.local/bin/uv" ] && UV="$HOME/.local/bin/uv"; } || true
fi
[ -n "$UV" ] && [ -x "$UV" ] || die "uv が見つかりません。docs/macos.md の 3-5 の 1 で入れて、ターミナルを開き直してください。"

ARCH="$(uname -m)"
if [ "$(sysctl -n sysctl.proc_translated 2>/dev/null || echo 0)" = "1" ]; then
  die "ターミナルが Rosetta（Intel のまね）で動いています。Rosetta を使わないターミナルで動かし直してください。"
fi
case "$ARCH" in
  arm64)  LOCK="$ROOT/deploy/windows/requirements" ;;
  x86_64) die "Intel の Mac は対象外です。暗号の部品（cryptography）の、弱点の直った版（49 以降）に Intel の Mac 用がないためです。Apple シリコンの Mac か、Windows 版（docs/windows.md）を使ってください。" ;;
  *) die "この Mac の CPU（$ARCH）には対応していません" ;;
esac
if [ -n "$BLE" ]; then LOCK="$LOCK-ble.lock"; else LOCK="$LOCK.lock"; fi
VENV="$ROOT/.venv"
PY="$VENV/bin/python"
[ -f "$LOCK" ] || die "部品の版のファイルがありません: $LOCK"

if [ ! -x "$PY" ]; then
  "$UV" venv --python 3.15 "$VENV" || die "uv venv がうまくいきませんでした"
fi
"$UV" pip install --python "$PY" --require-hashes --index-url https://pypi.org/simple -r "$LOCK" \
  || die "uv pip install がうまくいきませんでした"

# front.sh 用の timeout と sha256sum（LaunchAgent の PATH に入る場所）
SHIMS="$VENV/shims"
mkdir -p "$SHIMS"
for name in timeout sha256sum; do
  sed 's/\r$//' "$ROOT/deploy/macos/bin/$name.sh" > "$SHIMS/$name.tmp"
  chmod 755 "$SHIMS/$name.tmp"
  mv -f "$SHIMS/$name.tmp" "$SHIMS/$name"
done
chmod 755 "$ROOT/musegadget-mac.sh" "$ROOT"/deploy/macos/*.sh

# 状態のフォルダー: SDK トークンと組み合わせの鍵が入る。自分だけが読める形（700）にする
umask 077
mkdir -p "$STATE_DIR"
chmod 700 "$STATE_DIR"
[ -f "$STATE_DIR/sdk_token" ] && chmod 600 "$STATE_DIR/sdk_token"

MUSEGADGET_STATE_DIR="$STATE_DIR" bash "$ROOT/musegadget-mac.sh" doctor || true
echo "準備ができました（上の [NG] はまだ済んでいない手順です。docs/macos.md を続けてください）"
