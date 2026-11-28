#!/bin/bash
# LaunchAgent（ログインしたら自動で動く物）を入れる・消す・見る。sudo は要らない。
#   bash deploy/macos/launch-agents.sh install   [gadget|frontdesk|all]   … 入れて、すぐ動かす
#   bash deploy/macos/launch-agents.sh uninstall [gadget|frontdesk|all]   … 止めて、消す
#   bash deploy/macos/launch-agents.sh status    [gadget|frontdesk|all]   … 読み込まれているか（読むだけ）
#   --dry-run を最後に付けると、何もせずに、することだけを出す
# 中身（gadget/mac_launchd.py が作る）:
#   local.musegadget.frontdesk … bash ~/frontdesk/front.sh --serve（受付の係）
#   local.musegadget.gadget    … bash <リポジトリ>/musegadget-mac.sh run（常駐）
#   ログインで動き、エラーで止まったら 1 分あけて動かし直す。記録は ~/.musegadget/logs
# 置き場所: ~/Library/LaunchAgents/local.musegadget.*.plist
set -u
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
PY="${MUSEGADGET_PYTHON:-$ROOT/.venv/bin/python}"
ACTION="${1:-}"; WHICH="${2:-all}"; DRY=""
for a in "$@"; do [ "$a" = "--dry-run" ] && DRY=1; done
[ "$WHICH" = "--dry-run" ] && WHICH=all
case "$WHICH" in
  all) NAMES="frontdesk gadget" ;;
  gadget|frontdesk) NAMES="$WHICH" ;;
  *) echo "gadget・frontdesk・all のどれかを指定します（$WHICH）" >&2; exit 2 ;;
esac
case "$ACTION" in install|uninstall|status) ;; *) sed -n '2,12p' "$0" >&2; exit 2 ;; esac
[ -x "$PY" ] || [ -n "$DRY" ] || { echo ".venv がありません（先に bash deploy/macos/setup.sh）" >&2; exit 1; }
DOMAIN="gui/$(id -u)"

run() {   # することを出してから、する（--dry-run なら出すだけ）
  echo "+ $*"
  [ -n "$DRY" ] || "$@"
}
mod() { (cd "$ROOT" && "$PY" -I -c 'import sys; sys.path.insert(0, "."); from gadget.mac_launchd import main; sys.exit(main(sys.argv[1:]))' "$@"); }

rc=0
for name in $NAMES; do
  label="$(mod label "$name")" || exit 1
  plist="$(mod path "$name")" || exit 1
  case "$ACTION" in
    status)
      if launchctl print "$DOMAIN/$label" >/dev/null 2>&1; then echo "$label: 読み込み済み"; else echo "$label: 読み込まれていない"; rc=1; fi ;;
    uninstall)
      run launchctl bootout "$DOMAIN/$label" 2>/dev/null || echo "  （$label は読み込まれていませんでした）"
      run rm -f "$plist"
      echo "止めて、消しました: $label" ;;
    install)
      if [ "$name" = frontdesk ]; then
        front="${MUSEGADGET_FRONT_SH:-$HOME/frontdesk/front.sh}"
        [ -f "$front" ] || [ -n "$DRY" ] || { echo "front.sh がありません: $front（docs/macos.md の 3-4）" >&2; exit 1; }
      fi
      if [ -n "$DRY" ]; then
        echo "+ （$plist に書く中身）"; mod plist "$name"
      else
        logs="${MUSEGADGET_STATE_DIR:-$HOME/.musegadget}/logs"
        mkdir -p "$(dirname "$plist")" && mkdir -p -m 700 "$logs" || { echo "フォルダーを作れません" >&2; exit 1; }
        tmp="$plist.tmp.$$"
        mod plist "$name" > "$tmp" && chmod 644 "$tmp" && plutil -lint "$tmp" >/dev/null && mv -f "$tmp" "$plist" \
          || { rm -f "$tmp"; echo "plist を作れませんでした: $plist" >&2; exit 1; }
      fi
      run launchctl bootout "$DOMAIN/$label" 2>/dev/null || true     # 前の物が読み込まれていれば外す
      run launchctl enable "$DOMAIN/$label"
      run launchctl bootstrap "$DOMAIN" "$plist" || { echo "launchctl bootstrap がうまくいきませんでした: $label" >&2; exit 1; }
      echo "入れて、動かしました: $label" ;;
  esac
done
exit "$rc"
