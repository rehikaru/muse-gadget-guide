#!/usr/bin/env bash
# front.sh の自動の試験。本物の Claude Code は使わない（tests/stub/claude が代わりに答える）。
# 使い方（Windows の Git Bash でも Linux でも）:  bash tests/run-tests.sh
# 最後に「合格 N / 不合格 M」を出す。不合格が 1 つでもあれば終了コード 1。
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
SRC="$HERE/../frontdesk/front.sh"
T="$(mktemp -d)/home with space"          # 空白の入ったフォルダ名でも動くか
D="$T/frontdesk"
mkdir -p "$D" "$T/work" "$T/stubbin"
sed '1s/^\xEF\xBB\xBF//; s/\r$//' "$SRC" > "$D/front.sh"
sed 's/\r$//' "$HERE/stub/claude" > "$T/stubbin/claude"; chmod +x "$T/stubbin/claude"
export FRONT_CLAUDE="$T/stubbin/claude" STUB_LOG="$T/stub.log" FRONT_STARTUP_DIR="$T"   # 本物の claude と自動起動には触らない
: > "$STUB_LOG"
F=(bash "$D/front.sh")
pass=0; fail=0
ok()  { pass=$((pass + 1)); echo "  合格: $1"; }
ng()  { fail=$((fail + 1)); echo "  不合格: $1"; echo "    出力: $(printf '%s' "$2" | head -c 300)"; }
has() { case "$2" in *"$3"*) ok "$1" ;; *) ng "$1" "$2" ;; esac; }     # 名前 出力 含むはずの文字
not() { case "$2" in *"$3"*) ng "$1" "$2" ;; *) ok "$1" ;; esac; }     # 名前 出力 含まないはずの文字
starts() { grep -c '^start' "$STUB_LOG"; }
SP=""
serve() { "${F[@]}" --serve > "$T/serve.out" 2>&1 & SP=$!; for _ in $(seq 1 50); do grep -q '動き始めました' "$T/serve.out" 2>/dev/null && return; sleep 0.2; done; }
stop()  { [ -n "$SP" ] && kill "$SP" 2>/dev/null; wait "$SP" 2>/dev/null; SP=""; sleep 1; }
trap 'stop; rm -rf "$(dirname "$T")"' EXIT
wait_done() { for _ in $(seq 1 30); do r="$("${F[@]}" main --result "$1")"; case "$r" in "@@JOB: $1"*) sleep 1 ;; *) printf '%s' "$r"; return ;; esac; done; printf '%s' "$r"; }

echo "== 係が動いていないとき"
o="$(echo hello | "${F[@]}" main --quick --id t0)"; has "係なしの頼みは @@ERROR" "$o" "@@ERROR"
[ ! -d "$D/jobs/main/t0" ] && ok "係なしの頼みはジョブを残さない" || ng "係なしの頼みはジョブを残さない" "$(ls "$D/jobs/main")"
has "--check が止まっていると言う" "$("${F[@]}" --check)" "係: 止まっています"

echo "== 係を動かす"
serve
has "--check が動いていると言う" "$("${F[@]}" --check)" "係: 動いています"
has "2 人目の係は動かない" "$(timeout 10 "${F[@]}" --serve)" "係はもう動いています"
has "起動の記録にログインの種類が出る" "$(cat "$T/serve.out")" "ふだんのログイン"

echo "== 即答と、同じ頼みを 2 回動かさない"
o="$(echo "時刻を教えて" | "${F[@]}" main --quick --id t2)"; has "即答が返る" "$o" "ANSWER: 時刻を教えて"
n1="$(starts)"; o="$(echo "時刻を教えて" | "${F[@]}" main --quick --id t2)"
has "同じ ID の出し直しは同じ答え" "$o" "ANSWER: 時刻を教えて"; [ "$(starts)" = "$n1" ] && ok "同じ ID の出し直しで 2 回動かない" || ng "同じ ID の出し直しで 2 回動かない" "starts=$(starts)"
has "同じ ID で別の頼みは断る" "$(echo "別の頼み" | "${F[@]}" main --quick --id t2)" "別の頼みで使われている"
n1="$(starts)"; echo "指紋の頼み" | "${F[@]}" main --quick >/dev/null; echo "指紋の頼み" | "${F[@]}" main --quick >/dev/null
[ "$(starts)" = "$((n1 + 1))" ] && ok "ID なしでも同じ文は 1 回だけ動く" || ng "ID なしでも同じ文は 1 回だけ動く" "starts=$(starts)"
n1="$(starts)"; ( echo "par" | "${F[@]}" main --quick --id par1 > "$T/p1" & echo "par" | "${F[@]}" main --quick --id par1 > "$T/p2" & wait )
[ "$(starts)" = "$((n1 + 1))" ] && ok "同時に 2 回呼んでも 1 回だけ動く" || ng "同時に 2 回呼んでも 1 回だけ動く" "starts=$(starts)"

echo "== Claude Code に渡す指定"
a="$(grep '^start' "$STUB_LOG" | tail -1)"
has "設定ファイルを読ませない（--setting-sources）" "$a" "--setting-sources"
has "許可は dontAsk" "$a" "--permission-mode dontAsk"
has "作業フォルダ work で動く" "$a" "cwd=work"
has "date は引数なしだけ許す" "$a" "Bash(date)"; not "date に引数を許さない（date -f でファイルが読めるため）" "$a" "Bash(date *)"
for d in 'Edit(./CLAUDE.md)' 'Edit(./CLAUDE.local.md)' 'Edit(./.mcp.json)' 'Edit(./.claude/**)' 'Read(~/.musegadget/**)' 'Read(~/frontdesk/**)'; do
  has "断る道具に $d" "$a" "$d"
done

echo "== 時間がかかる頼み"
o="$(echo "slow job" | FRONT_WAIT_SECS=1 "${F[@]}" main --quick --id t4)"
has "待ちきれないと番号を返す" "$o" "@@JOB: t4"; has "待ちの文を添える" "$o" "少し待ってください"
has "すぐ取りに行くと番号だけ" "$("${F[@]}" main --result t4)" "@@JOB: t4"
has "終わってから取ると答え" "$(wait_done t4)" "ANSWER: slow job"

echo "== 失敗・空・合図の行"
has "失敗は @@FAILED" "$(echo boom | "${F[@]}" main --quick --id t5)" "@@FAILED: t5"
has "空の答えはそう言う" "$(echo empty | "${F[@]}" main --quick --id t5b)" "答えが空でした"
o="$(echo signal | "${F[@]}" main --quick --id t13)"
has "答えの中の @@ 行は頭に空白" "$o" " @@JOB: fake"; not "答えの中の @@ 行を合図にしない" "$(printf '%s\n' "$o" | grep '^@@')" "@@"

echo "== 間違った使い方"
has "番号に ../ は断る" "$("${F[@]}" main --result ../../x)" "@@ERROR"
has "無い番号は @@NOJOB" "$("${F[@]}" main --result nai)" "@@NOJOB: nai"
has "スレッド名に ../ は断る" "$(echo x | "${F[@]}" '../a' --quick)" "@@ERROR"
has "知らない指定は断る" "$(echo x | "${F[@]}" main --quick --idd z)" "@@ERROR"
has "空の頼みは断る" "$(printf '  \n' | "${F[@]}" main --quick --id t7)" "頼み文が空"
has "先頭が - の頼みも渡せる" "$(echo "-p --help" | "${F[@]}" main --quick --id t8)" "ANSWER: -p --help"
has "大文字のスレッド名は断る" "$(echo x | "${F[@]}" Main --quick)" "@@ERROR"
has "大文字の番号は断る" "$("${F[@]}" main --result T4)" "@@ERROR"
for n in nul con com1 lpt9; do
  has "Windows の予約名 $n はスレッド名にしない" "$(echo x | "${F[@]}" "$n" --quick)" "@@ERROR"
  has "Windows の予約名 $n は ID にしない" "$(echo x | "${F[@]}" main --quick --id "$n")" "@@ERROR"
done

echo "== 順番待ちの上限"
mkdir -p "$D/jobs/capt/c1" "$D/jobs/capt/c2"; printf 'running
' > "$D/jobs/capt/c1/state"; printf 'running
' > "$D/jobs/capt/c2/state"
o="$(echo "上限の頼み" | FRONT_MAX_QUEUED=2 "${F[@]}" main --quick --id cap1)"
has "上限を超える頼みは @@ERROR" "$o" "@@ERROR"; has "上限の理由を言う" "$o" "順番待ち"
[ ! -d "$D/jobs/main/cap1" ] && ok "上限で断った頼みはジョブを残さない" || ng "上限で断った頼みはジョブを残さない" "$(ls "$D/jobs/main")"
has "上限の内なら受け付ける" "$(echo "上限の頼み" | FRONT_MAX_QUEUED=3 "${F[@]}" main --quick --id cap1)" "ANSWER: 上限の頼み"
rm -rf "$D/jobs/capt"

echo "== 同じ文の古い頼み"
n1="$(starts)"; echo "古い頼み" | "${F[@]}" main --quick >/dev/null
hj="$(grep -l "古い頼み" "$D"/jobs/main/h*/req | head -1)"; hj="${hj%/req}"
touch -d "20 minutes ago" "$hj/state"
has "10 分たった同じ文は、もう一度動かす" "$(echo "古い頼み" | "${F[@]}" main --quick)" "ANSWER: 古い頼み"
[ "$(starts)" = "$((n1 + 2))" ] && ok "古い同じ文は 2 回目も動く" || ng "古い同じ文は 2 回目も動く" "starts=$(starts)"
mkdir -p "$T/dj/fresh" "$T/dj/old"; printf 'queued
' > "$T/dj/fresh/state"; printf 'done
' > "$T/dj/old/state"; touch -d "20 minutes ago" "$T/dj/old/state"
( eval "$(sed -n '/^get_state()/p; /^old_done()/,/^}/p; /^drop_old_job()/,/^}/p' "$D/front.sh")"; drop_old_job "$T/dj/fresh"; drop_old_job "$T/dj/old" ) 2>/dev/null
[ -f "$T/dj/fresh/state" ] && ok "古い頼みを消すとき、同時に来た新しい頼みは消さない" || ng "古い頼みを消すとき、同時に来た新しい頼みは消さない" "$(ls -a "$T/dj")"
[ "$(ls -A "$T/dj")" = "fresh" ] && ok "古い頼みは消え、一時の名前も残らない" || ng "古い頼みは消え、一時の名前も残らない" "$(ls -A "$T/dj")"

echo "== 同時に来た、同じ ID・違う頼み"
( echo "先の頼み" | "${F[@]}" main --quick --id race1 > "$T/r1" & echo "後の頼み" | "${F[@]}" main --quick --id race1 > "$T/r2" & wait )
r="$(cat "$T/r1" "$T/r2")"
has "片方は答えが返る" "$r" "ANSWER:"; has "もう片方は断る（黙って別の答えを返さない）" "$r" "別の頼みで使われている"

echo "== 門番（SSH の鍵の command=）"
touch "$T/muse-frontdesk.cmd"   # 自動起動の印（門番の抜け道で消されないかを見る）
g() { SSH_ORIGINAL_COMMAND="$1" "${F[@]}" --gate; }
has "門番: --check は通す" "$(g "bash ~/frontdesk/front.sh --check" < /dev/null)" "係: 動いています"
has "門番: --quick は通す" "$(echo "門番の頼み" | g "bash ~/frontdesk/front.sh main --quick --id gq1")" "ANSWER: 門番の頼み"
has "門番: FRONT_WAIT_SECS だけは通す" "$(echo "slow g" | g "FRONT_WAIT_SECS=1 bash ~/frontdesk/front.sh main --quick --id gq2")" "@@JOB: gq2"
has "門番: --result は通す" "$(g "bash ~/frontdesk/front.sh main --result gq1" < /dev/null)" "ANSWER: 門番の頼み"
for bad in "whoami" "cat ~/.ssh/config" "bash ~/frontdesk/front.sh main --quick; whoami" "FRONT_ALLOWED_TOOLS=Bash bash ~/frontdesk/front.sh main --quick" "bash ~/frontdesk/front.sh --serve" "bash ~/frontdesk/front.sh --install" "" \
           "--uninstall --quick" "--install --quick" "--serve --quick" "--gate --quick" "bash ~/frontdesk/front.sh --uninstall --quick" "-x --result y" "main --result -y"; do
  has "門番: 「${bad:-（空）}」は断る" "$(timeout 10 bash -c 'SSH_ORIGINAL_COMMAND="$1" bash "$2" --gate' _ "$bad" "$D/front.sh" < /dev/null)" "受付の命令（--quick・--result・--check）だけ"
done
[ -f "$T/muse-frontdesk.cmd" ] && ok "門番を通して自動起動を消せない" || ng "門番を通して自動起動を消せない" "消えた"

echo "== トークン（claude-token）"
stop
printf 'tok-123 \r\n' > "$D/claude-token"     # 貼り付けで入る空白と改行
serve
has "起動の記録がトークンと言う" "$(cat "$T/serve.out")" "トークン（claude-token）"
echo "tok test" | "${F[@]}" main --quick --id tk1 >/dev/null
has "Claude Code にトークンを渡す（空白と改行は取る）" "$(grep '^start' "$STUB_LOG" | tail -1)" "token=tok-123|"
rm -f "$D/claude-token"

echo "== 時間切れと、係が止まったとき"
stop
FRONT_RUN_TIMEOUT=3 "${F[@]}" --serve > "$T/serve.out" 2>&1 & SP=$!; sleep 2
has "時間切れは @@FAILED と理由" "$(echo "hang" | FRONT_WAIT_SECS=10 "${F[@]}" main --quick --id t11)" "時間切れ（3 秒）"
echo "slow restart" | FRONT_WAIT_SECS=1 "${F[@]}" main --quick --id t15 >/dev/null
stop
has "係が止まったあとの答え取りは理由付きで失敗" "$("${F[@]}" main --result t15)" "係が動いていません"
[ ! -e "$D/serve.lock" ] && ok "係が止まると札が消える" || ng "係が止まると札が消える" "$(ls "$D")"
serve
has "係を起動し直すと、止まった頼みは中止" "$("${F[@]}" main --result t15)" "係が止まったので中止した"
sleep 7
has "中止した頼みは、あとで終わっても上書きしない" "$("${F[@]}" main --result t15)" "中止した"

echo
echo "合格 $pass / 不合格 $fail"
[ "$fail" -eq 0 ]
