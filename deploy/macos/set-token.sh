#!/bin/bash
# SDK トークン（gadgets.muse.ai で作った mgst_ で始まる文字列）を、状態のフォルダーに置く。
#   ターミナルで。リポジトリのフォルダーで:  bash deploy/macos/set-token.sh
# 入力は画面に出ない。値はこの台本の外（画面・記録・ほかのファイル）に残さない。
# ファイルは自分だけが読める形（600）。
set -eu
STATE_DIR="${1:-${MUSEGADGET_STATE_DIR:-$HOME/.musegadget}}"
[ -d "$STATE_DIR" ] || { echo "状態のフォルダーがありません: $STATE_DIR （先に bash deploy/macos/setup.sh）" >&2; exit 1; }
umask 077
printf 'SDK トークン（mgst_ で始まる文字列）を貼り付けて Enter: '
IFS= read -rs token || true
echo
token="$(printf '%s' "$token" | tr -d ' \r\n\t')"
if ! [[ "$token" =~ ^mgst_[A-Za-z0-9_-]{42}[AEIMQUYcgkosw048]$ ]]; then
  token=""
  echo "トークンの形が違います（mgst_ ＋ 43 文字）。gadgets.muse.ai からもう一度コピーしてください。" >&2
  exit 1
fi
tmp="$(mktemp "$STATE_DIR/.sdk_token.XXXXXX")"
printf '%s' "$token" > "$tmp"
token=""
chmod 600 "$tmp"
mv -f "$tmp" "$STATE_DIR/sdk_token"
echo "保存しました: $STATE_DIR/sdk_token（中身は表示しません）"
