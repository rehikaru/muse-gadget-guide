#!/usr/bin/env bash
# front.sh — 受付スクリプト（Muse から届いた頼みを、PC 上の Claude Code に渡す）
#
# しくみ: 届いた頼み（SSH から、または Muse ガジェットの常駐から）は、jobs フォルダに「順番待ち」として置くだけ。
#         実際に Claude Code を動かすのは、PC にサインインした画面で動き続ける「係」（--serve）。
#         （呼んだ側の接続や処理が途中で切れても、Claude Code が巻き添えで止まらないように）
#
# 置き場所: <ホーム>/frontdesk/front.sh。Claude Code の作業フォルダは <ホーム>/work（frontdesk の外）。
#           Claude Code が、この受付や自分の許可を書き換えられないように、わざと分けてある。
#
# 使い方:
#   front.sh --serve                                   … 係を動かす（PC の画面で。窓は開いたままにする）
#   front.sh --install                                 … PC にサインインしたとき、係が自動で動くようにする
#   front.sh --uninstall                               … 上の自動起動をやめる
#   front.sh --check                                   … 係が動いているか、頼みが何件あるかを見る
#   front.sh <スレッド名> --quick [--id <頼みの ID>] < 頼み文ファイル
#       … 頼みを受け付け、最大 20 秒待つ。終われば答えを、終わらなければ「@@JOB: <番号>」を返す
#   front.sh <スレッド名> --result <番号>
#       … あとから答えを取りに行く
#   front.sh --gate                                    … SSH の鍵の command= に付ける門番（SSH で使うときだけ）。上の受付の形だけを通す
#
# 返す合図の行（Muse はこれらの行だけ消して、残りをそのまま本人に届ける。残りが空なら何も届けない）:
#   @@JOB: <番号>      まだ終わっていない。あとで --result で取りに来る
#   @@FAILED: <番号>   失敗した（理由は次の行に、本人向けの文で書く）
#   @@NOJOB: <番号>    その番号の頼みは無い（説明は次の行）
#   @@ERROR            使い方や環境の間違い（理由は次の行）
#   Claude Code の答えの中に @@ で始まる行があっても、合図と取り違えないよう、頭に空白を 1 つ足して返す。
set -u
CLAUDE_BIN="${FRONT_CLAUDE:-$(command -v claude 2>/dev/null || echo claude)}"   # 先に探す（下の PATH の入れ替えで別の claude を拾わないように）
export PATH="/usr/bin:$PATH"   # Windows 付属の timeout.exe・find.exe と取り違えないため

# ---------- 設定（ふつうは変えなくてよい） ----------
# 変えるときは、下の「:-」の後ろの値を書き換えて保存し、係の窓を閉じてから start-frontdesk で起動し直す。
BASE="$(cd "$(dirname "$0")" && pwd)"                      # このファイルがあるフォルダ（frontdesk）
WORKDIR="${FRONT_WORKDIR:-$BASE/../work}"                  # Claude Code の作業フォルダ（既定: frontdesk の隣の work）
JOBS="$BASE/jobs"                                          # 頼みと答えの置き場
LOCK="$BASE/serve.lock"                                    # 係が 1 人だけ動くための札
ALIVE="$BASE/serve.alive"                                  # 係が生きている印（毎秒さわる）
WAIT_SECS="${FRONT_WAIT_SECS:-20}"                         # その場で待つ秒数
RUN_TIMEOUT="${FRONT_RUN_TIMEOUT:-600}"                    # 1 件に許す最長の秒数（超えたら打ち切る）
KEEP_DAYS="${FRONT_KEEP_DAYS:-7}"                          # 頼みと答えを残す日数
MAX_RUNNING="${FRONT_MAX_RUNNING:-3}"                      # 同時に動かす数（あふれた分は順番待ち）
MAX_QUEUED="${FRONT_MAX_QUEUED:-20}"                       # 順番待ちと動いている頼みの合計の上限（超えたら断る）
# Claude Code に許す道具。ここに無い操作は自動で断られる（dontAsk 方式）。コンマで区切る。
# 既定: 作業フォルダ（work）の中だけを読む・探す・書く、と引数なしの date だけ。work の外は読めない・書けない。
# 命令を足すときは、引数でファイルを読めないか確かめる（例: date -f <ファイル> は中身を出すので、Bash(date *) は許さない）。
ALLOWED_TOOLS="${FRONT_ALLOWED_TOOLS:-Read(./**),Edit(./**),Bash(date)}"
# 読ませない・書かせない物。コンマで区切る。Edit は書き込み全部（Write も）に効く。
#   work の中: Claude Code の設定（CLAUDE.md・CLAUDE.local.md・.mcp.json・.claude）と .env
#   work の外: 受付（~/frontdesk）とガジェットの状態のフォルダー（~/.musegadget）。どちらもトークンが入っている
DENIED_TOOLS="${FRONT_DENIED_TOOLS:-Read(./.claude/**),Edit(./.claude/**),Edit(./CLAUDE.md),Edit(./CLAUDE.local.md),Edit(./.mcp.json),Read(**/.env),Edit(**/.env),Read(~/.musegadget/**),Read(~/frontdesk/**)}"
# 無人で長く動かすための、Claude Code のトークン（claude setup-token で作る。1 年使える）。手順書 3-2 の 6。
# 置かなければ、ふだんのログインで動く。frontdesk の中なので、Claude Code からは読めない。
TOKEN_FILE="$BASE/claude-token"

err() { echo "@@ERROR"; echo "うまく受け付けられませんでした。$*"; exit 2; }
# 名前（スレッド名・ID）: 小文字の英字・数字・- と _ だけ、64 文字まで。先頭は英数字（- で始めて別の指定に化けないように）。
# 大文字は使わない（Windows は大文字と小文字を区別しないので、Main と main が同じフォルダになる）。
# con・prn・aux・nul・com0〜9・lpt0〜9 も使わない（Windows では機械の名前で、フォルダにできない）。
# ガジェットの gadget/commands.py の NAME_RE と同じ決まり。
valid_name() {
  [[ "$1" =~ ^[abcdefghijklmnopqrstuvwxyz0123456789][abcdefghijklmnopqrstuvwxyz0123456789_-]{0,63}$ ]] \
    && ! [[ "$1" =~ ^(con|prn|aux|nul|com[0123456789]|lpt[0123456789])$ ]]
}
for v in WAIT_SECS RUN_TIMEOUT KEEP_DAYS MAX_RUNNING MAX_QUEUED; do
  [[ "${!v}" =~ ^[0-9]+$ ]] || err "設定 $v は数字だけにする（今: ${!v}）"
done
[ "$MAX_RUNNING" -ge 1 ] || err "設定 MAX_RUNNING は 1 以上にする"

set_state() {   # 一気に切り替える。ほかのプログラムが state を開いていて mv が断られたら、少し待って試し直す
  local i
  printf '%s\n' "$2" > "$1/state.tmp" || return 1
  for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do
    mv -f "$1/state.tmp" "$1/state" 2>/dev/null && return 0
    sleep 0.1
  done
  mv -f "$1/state.tmp" "$1/state"   # 最後の 1 回は、断られた理由を係の窓に出す
}
get_state() { local s=""; [ -f "$1/state" ] && s="$(< "$1/state")"; printf '%s' "${s:-queued}"; }
serve_alive() { [ -f "$ALIVE" ] && [ -n "$(find "$ALIVE" -mmin -1 2>/dev/null)" ]; }   # 1 分以内に印がある
not_running_msg="PC の受付の係が動いていません。PC にサインインして、frontdesk の start-frontdesk をダブルクリックしてください（手順書 3-4）"

# =====================================================================
# 門番（SSH で使うときだけ。SSH の鍵に command= で付ける。受付の 3 つの形だけを通す）
# =====================================================================
if [ "${1:-}" = "--gate" ]; then
  read -r -a W <<< "${SSH_ORIGINAL_COMMAND:-}"
  envs=()
  if [[ "${W[0]:-}" =~ ^FRONT_WAIT_SECS=[0-9]{1,3}$ ]]; then envs=("${W[0]}"); W=("${W[@]:1}"); fi
  [ "${W[0]:-}" = "bash" ] && W=("${W[@]:1}")                 # 前に付いた「bash …/front.sh」は読み飛ばす
  case "${W[0]:-}" in *front.sh) W=("${W[@]:1}") ;; esac
  ok=""
  case "${#W[@]}" in
    1) [ "${W[0]}" = "--check" ] && ok=1 ;;
    2) valid_name "${W[0]}" && [ "${W[1]}" = "--quick" ] && ok=1 ;;
    3) valid_name "${W[0]}" && [ "${W[1]}" = "--result" ] && valid_name "${W[2]}" && ok=1 ;;
    4) valid_name "${W[0]}" && [ "${W[1]}" = "--quick" ] && [ "${W[2]}" = "--id" ] && valid_name "${W[3]}" && ok=1 ;;
  esac
  [ -n "$ok" ] || err "この鍵で使えるのは、受付の命令（--quick・--result・--check）だけです"
  exec env "${envs[@]}" bash "$BASE/front.sh" "${W[@]}"
fi

# =====================================================================
# 係（PC の画面で動かし続ける）
# =====================================================================
run_job() {   # $1 = ジョブのフォルダ。頼み文は標準入力で渡す（長い文や先頭が - の文でも壊れない）
  local jd="$1" rc st
  # --setting-sources "": PC の人の設定ファイル（~/.claude や work/.claude）を読ませない。許す道具は下の 2 行だけで決まる
  ( cd "$WORKDIR" && timeout -k 30 "$RUN_TIMEOUT" "$CLAUDE_BIN" -p \
      --setting-sources "" \
      --permission-mode dontAsk \
      --allowedTools "$ALLOWED_TOOLS" \
      --disallowedTools "$DENIED_TOOLS" \
      < "$jd/req" > "$jd/out" 2> "$jd/err" )
  rc=$?
  if   [ "$rc" -eq 0 ];   then st="done"
  elif [ "$rc" -eq 124 ] || [ "$rc" -eq 137 ]; then st="failed:時間切れ（${RUN_TIMEOUT} 秒）"
  else                         st="failed:Claude Code がエラーで終わった（終了コード $rc）"
  fi
  # 係が起動し直して「中止」にした頼みは、上書きしない（出し直しと二重にならないように）
  [ "$(get_state "$jd")" = "running" ] || return 0
  set_state "$jd" "$st"
  echo "$(date '+%m/%d %H:%M:%S') 終わり: ${jd#"$JOBS"/} → ${st%%:*}"
}

stop_children() {   # 係が止まるとき、動いている Claude Code も止める
  local p w
  for p in $(jobs -p); do
    w="$(cat "/proc/$p/winpid" 2>/dev/null)"
    if [ -n "$w" ] && command -v taskkill >/dev/null 2>&1; then
      taskkill //T //F //PID "$w" >/dev/null 2>&1
    fi
    kill "$p" 2>/dev/null
  done
}

if [ "${1:-}" = "--serve" ]; then
  command -v "$CLAUDE_BIN" >/dev/null 2>&1 || { echo "claude コマンドが見つかりません（手順書 3-2 をやり直してください）"; read -r -t 600 _; exit 1; }
  command -v timeout >/dev/null 2>&1 || { echo "timeout コマンドが見つかりません（Git for Windows を入れ直してください）"; read -r -t 600 _; exit 1; }
  [ -d "$WORKDIR" ] || { echo "作業フォルダが見つかりません: $WORKDIR（手順書 3-2 の 4 で作ります）"; read -r -t 600 _; exit 1; }
  mkdir -p "$JOBS" || { echo "jobs フォルダを作れません"; exit 1; }
  if [ -s "$TOKEN_FILE" ]; then
    CLAUDE_CODE_OAUTH_TOKEN="$(tr -d ' \r\n\t' < "$TOKEN_FILE")"; export CLAUDE_CODE_OAUTH_TOKEN   # 貼り付けで入った改行・空白は取る
    login_note="トークン（claude-token）"
  else
    login_note="ふだんのログイン（切れたら手順書 7 章）"
  fi
  # 係は 1 人だけ。前の係が本当に動いているなら、何もせずに終わる
  if ! mkdir "$LOCK" 2>/dev/null; then
    old="$(cat "$LOCK/pid" 2>/dev/null)"
    if [ -n "$old" ] && kill -0 "$old" 2>/dev/null && serve_alive; then
      echo "係はもう動いています。この窓は閉じてかまいません。"; sleep 5; exit 0
    fi
    rm -rf "$LOCK"; mkdir "$LOCK" || { echo "札を作れません"; exit 1; }
  fi
  echo "$$" > "$LOCK/pid"; touch "$ALIVE"
  trap 'stop_children; rm -rf "$LOCK" "$ALIVE"' EXIT
  trap 'exit 0' HUP INT TERM
  # 係が止まっていたあいだに残った頼みは「失敗」にする（PC の再起動など。古い頼みが急に動き出さないように）
  for f in "$JOBS"/*/*/state; do
    [ -f "$f" ] || continue
    case "$(< "$f")" in
      running|queued) set_state "${f%/state}" "failed:係が止まったので中止した（PC の再起動など）。新しい ID で出し直してください" ;;
    esac
  done
  echo "受付の係が動き始めました（$(date '+%Y-%m-%d %H:%M:%S')、ログイン: $login_note）。この窓は閉じないでください（しまうときは最小化）。"
  last_clean=0
  while :; do
    touch "$ALIVE"
    now="$(date +%s)"
    if [ $((now - last_clean)) -ge 3600 ]; then   # 1 時間に 1 回、古い頼みを消す（jobs の中だけ）
      find "$JOBS" -mindepth 2 -maxdepth 2 -type d -mtime +"$KEEP_DAYS" -exec rm -rf {} + 2>/dev/null
      last_clean="$now"
    fi
    running=0; next=""; oldest=""
    for f in "$JOBS"/*/*/state; do
      [ -f "$f" ] || continue
      case "$(< "$f")" in
        running) running=$((running + 1)) ;;
        queued)  t="$(stat -c %Y "$f" 2>/dev/null || echo "$now")"
                 if [ -z "$oldest" ] || [ "$t" -lt "$oldest" ]; then oldest="$t"; next="${f%/state}"; fi ;;
      esac
    done
    if [ -n "$next" ] && [ "$running" -lt "$MAX_RUNNING" ]; then
      # 「動いている」に切り替えられたときだけ動かす（切り替えられないまま動かすと、同じ頼みを何度も動かすため）
      if set_state "$next" "running"; then
        echo "$(date '+%m/%d %H:%M:%S') 開始: ${next#"$JOBS"/}"
        run_job "$next" &
        continue                                    # 続けて次の順番待ちを見る
      fi
      echo "$(date '+%m/%d %H:%M:%S') 切り替えられませんでした（あとで試し直します）: ${next#"$JOBS"/}"
    fi
    sleep 1
  done
fi

# =====================================================================
# 自動起動の登録・解除（PC の Git Bash で 1 回だけ）
# =====================================================================
STARTUP_DIR="${FRONT_STARTUP_DIR:-${APPDATA:-}/Microsoft/Windows/Start Menu/Programs/Startup}"
if [ "${1:-}" = "--install" ] || [ "${1:-}" = "--uninstall" ]; then
  command -v cygpath >/dev/null 2>&1 || { echo "Windows の Git Bash で実行してください"; exit 1; }
  [ -n "${APPDATA:-}${FRONT_STARTUP_DIR:-}" ] && [ -d "$STARTUP_DIR" ] || { echo "スタートアップのフォルダが見つかりません"; exit 1; }
  link="$STARTUP_DIR/muse-frontdesk.cmd"
  starter="$BASE/start-frontdesk.cmd"
  if [ "$1" = "--uninstall" ]; then
    rm -f "$link"; echo "自動起動をやめました（動いている係は、窓を閉じると止まります）"; exit 0
  fi
  [ -d "$WORKDIR" ] || { echo "作業フォルダが見つかりません: $WORKDIR（手順書 3-2 の 4 で作ります）"; exit 1; }
  bash_exe="$(cygpath -w /)bin\\bash.exe"
  [ -f "$(cygpath -u "$bash_exe")" ] || { echo "Git Bash の場所が分かりません: $bash_exe"; exit 1; }
  me="$(cygpath -w "$BASE/front.sh")"
  # .cmd は UTF-8 で書くので、最初に chcp 65001（日本語のフォルダ名でも壊れないように）
  body="$(printf '@echo off\r\nchcp 65001 >nul\r\nstart "muse-frontdesk" /min "%s" -l "%s" --serve\r\n' "$bash_exe" "$me")"
  printf '%s\r\n' "$body" > "$starter" || { echo "start-frontdesk.cmd を作れません"; exit 1; }
  printf '%s\r\n' "$body" > "$link"    || { echo "スタートアップに登録できません"; exit 1; }
  echo "登録しました。次から PC にサインインすると、係が自動で動きます。"
  echo "今すぐ動かすには、エクスプローラーで frontdesk フォルダの start-frontdesk をダブルクリックしてください。"
  exit 0
fi

# =====================================================================
# 状態を見る
# =====================================================================
if [ "${1:-}" = "--check" ]; then
  if serve_alive; then echo "係: 動いています"; else echo "係: 止まっています（$not_running_msg）"; fi
  q=0; r=0
  for f in "$JOBS"/*/*/state; do
    [ -f "$f" ] || continue
    case "$(< "$f")" in queued) q=$((q + 1)) ;; running) r=$((r + 1)) ;; esac
  done
  echo "動いている頼み: $r 件 / 順番待ち: $q 件"
  exit 0
fi

# =====================================================================
# 受付（SSH から、または Muse ガジェットの常駐から呼ばれる）
# =====================================================================
THREAD="${1:-}"
valid_name "$THREAD" || err "使い方: front.sh <スレッド名> --quick [--id ID] < 頼み文 ／ front.sh <スレッド名> --result <番号>（スレッド名は小文字の英字・数字・ハイフン・アンダースコアだけ、64 文字まで。con・nul などは使えない）"
TDIR="$JOBS/$THREAD"
report() {   # $1 = ジョブのフォルダ, $2 = 番号, $3 = まだのときに添える文（空なら添えない）
  local st; st="$(get_state "$1")"
  case "$st" in
    done)
      if [ -s "$1/out" ]; then sed 's/^@@/ @@/' "$1/out"; else echo "（Claude Code の答えが空でした）"; fi ;;
    failed:*)
      echo "@@FAILED: $2"; echo "うまくいきませんでした。${st#failed:}（くわしくは PC の frontdesk/jobs/$THREAD/$2/err）" ;;
    queued|running)
      if ! serve_alive; then
        echo "@@FAILED: $2"; echo "うまくいきませんでした。$not_running_msg。そのあと、新しい ID で出し直してください"
      elif [ "$st" = "running" ] && [ -n "$(find "$1/state" -mmin +$(( (RUN_TIMEOUT + 179) / 60 )) 2>/dev/null)" ]; then
        echo "@@FAILED: $2"; echo "うまくいきませんでした。途中で止まりました（PC の再起動など）。新しい ID で出し直してください"
      else
        echo "@@JOB: $2"; [ -n "$3" ] && echo "$3"
      fi ;;
    *)
      echo "@@FAILED: $2"; echo "うまくいきませんでした。頼みの状態が読めません" ;;
  esac
}

case "${2:-}" in
  --result)
    JOB="${3:-}"
    [ -n "$JOB" ] || err "--result の後ろに番号を付ける"
    valid_name "$JOB" || err "番号は小文字の英字・数字・ハイフン・アンダースコアだけ"
    [ -d "$TDIR/$JOB" ] || { echo "@@NOJOB: $JOB"; echo "番号 $JOB の頼みは見つかりません（7 日たって消えたか、番号の間違いです）"; exit 0; }
    report "$TDIR/$JOB" "$JOB" ""
    exit 0 ;;
  --quick) ;;
  *) err "使い方: front.sh <スレッド名> --quick [--id ID] < 頼み文 ／ front.sh <スレッド名> --result <番号>" ;;
esac

JOB=""
if [ "${3:-}" = "--id" ]; then
  JOB="${4:-}"
  valid_name "$JOB" || err "--id は小文字の英字・数字・ハイフン・アンダースコアだけ（64 文字まで。con・nul などは使えない）"
elif [ -n "${3:-}" ]; then
  err "--quick の後ろに付けられるのは --id <ID> だけ"
fi

mkdir -p "$TDIR" || err "jobs フォルダを作れない"
REQ_FILE="$(mktemp "$TDIR/.req.XXXXXX")" || err "一時ファイルを作れない"
trap 'rm -f "$REQ_FILE"' EXIT
cat > "$REQ_FILE"
[ -n "$(tr -d ' \r\n\t' < "$REQ_FILE")" ] || err "頼み文が空"

old_done() {   # $1 = ジョブのフォルダ。終わってから 10 分たっているか
  local st; st="$(get_state "$1")"
  [ -d "$1" ] && [ -f "$1/state" ] && [ "$st" != queued ] && [ "$st" != running ] \
    && [ -n "$(find "$1/state" -mmin +10 2>/dev/null)" ]
}
drop_old_job() {   # $1 = ジョブのフォルダ。終わって 10 分たった頼みだけを消す
  # 先に別の名前へ移してから、移した物を確かめて消す。同じ文が同時に来て、
  # もう片方がその場所に新しい頼みを置いていても、それを消さないように
  local aside="${1%/*}/.old.${1##*/}.$$.$RANDOM"
  old_done "$1" || return 0
  mv "$1" "$aside" 2>/dev/null || return 0
  if old_done "$aside"; then
    rm -rf "$aside"
  else
    [ -e "$1" ] || mv "$aside" "$1" 2>/dev/null || :   # 新しい頼みだった: 元に戻す（戻せなくても消さない。Mac の mv でも動く書き方）
  fi
}

if [ -z "$JOB" ]; then
  # --id が無いとき: 頼み文の指紋を番号にする
  JOB="h$(sha256sum "$REQ_FILE" | cut -c1-24)"
  # 同じ文でも、終わってから 10 分たった頼みは「新しい頼み」として扱う（「今の時刻は？」のような頼みのため）
  drop_old_job "$TDIR/$JOB"
fi
JD="$TDIR/$JOB"

# 受け付けの途中で切れて、中身の無いフォルダだけが 1 分以上残っていたら、作り直す
if [ -d "$JD" ] && [ ! -f "$JD/state" ] && [ -n "$(find "$JD" -maxdepth 0 -mmin +1 2>/dev/null)" ]; then
  rm -rf "$JD"
fi

# 受付: mkdir は同時に呼ばれても 1 回しか成功しない。成功した 1 回だけが「順番待ち」を置く
if mkdir "$JD" 2>/dev/null; then
  if ! serve_alive; then rmdir "$JD"; err "$not_running_msg"; fi
  waiting=0
  for f in "$JOBS"/*/*/state; do
    [ -f "$f" ] || continue
    case "$(< "$f")" in queued|running) waiting=$((waiting + 1)) ;; esac
  done
  if [ "$waiting" -ge "$MAX_QUEUED" ]; then
    rmdir "$JD"; err "順番待ちが多すぎます（動いている頼みと順番待ちが合わせて $waiting 件。上限 $MAX_QUEUED 件）。いまの頼みが終わってから、もう一度頼んでください"
  fi
  mv "$REQ_FILE" "$JD/req"
  set_state "$JD" "queued"
else
  # もう受け付け済み。同じ ID で別の頼み文が来たら、取り違えないよう断る
  # 先の受付がフォルダを作った直後で、まだ頼み文を置いていないことがある。最大 5 秒待つ
  for _ in 1 2 3 4 5 6 7 8 9 10; do [ -f "$JD/req" ] && break; sleep 0.5; done
  if [ ! -f "$JD/req" ]; then err "ID「$JOB」の受け付けが途中で止まっている。少し待って出し直す"; fi
  if ! cmp -s "$REQ_FILE" "$JD/req"; then
    err "ID「$JOB」は別の頼みで使われている。頼み 1 件ごとに新しい ID を付ける"
  fi
fi

# ---------- 少しだけ待ち、終わっていればその場で返す。終わらなければ番号を返す ----------
end=$(( $(date +%s) + WAIT_SECS ))
while [ "$(date +%s)" -lt "$end" ]; do
  case "$(get_state "$JD")" in done|failed:*) break ;; esac
  serve_alive || break
  sleep 1
done
report "$JD" "$JOB" "調べています。少し待ってください。"
exit 0
