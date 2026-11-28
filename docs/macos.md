# Mac を Muse のガジェットにする手順書（初めての人向け）

チャットの AI「Muse」（スマホの Muse アプリ）から、自宅の Mac の「Claude Code」に頼みごとを渡す手順です。
Mac を Muse の「ガジェット」（Muse につながる機械）にします。
つなぐと「チャットで頼む → Mac が作業する → 答えがチャットに返る」ができます。
上から順に進めれば、最後まで行けるように書いてあります。

> **大事: この Mac 版は、本物の Mac でまだ一度も動かしていません。** 作った人は Windows の PC で、Mac の部分を試験の代役で確かめただけです（10 章）。
> 動かなかったところは、このリポジトリの Issue で知らせてください。

- かかる時間: 2〜3 時間（USB の Bluetooth の準備に時間がかかります）
- 対象: macOS 13 以降の、Apple シリコン（M1 以降）の Mac と、Muse アプリが入ったスマホ
- Intel の Mac は対象外です。暗号の部品（cryptography）の、知られた弱点が直った版（49 以降）には、Intel の Mac 用がありません（2026-11-28、PyPI で確かめました）。弱点の残る古い版を勧めないため、Intel の Mac では作りません。Intel の Mac の人は、Windows 版を使います
- `<…>` は、自分の値に置き換えます
- 命令は「ターミナル」に、枠の中をまとめて貼り付けて Enter を押します

> この手順書とコードは、個人が作った非公式の物です。Meta（Muse）・Anthropic（Claude）・Apple・Google・TP-Link ほか、名前が出る会社とは関係ありません。各社が作った物でも、認めた物でもありません。

---

## 0. 全体の流れ

1. 要るものをそろえる（3-1）
2. Claude Code を入れる（3-2）
3. Muse アプリの Developer mode と、SDK トークン（3-3）
4. このリポジトリと受付（front.sh）を置く（3-4）
5. ガジェットの本体を入れる（3-5）
6. 受付の係を動かす（3-6）
7. USB の Bluetooth を準備する（3-7）
8. Muse アプリと組み合わせる（3-8）
9. ログインしたら自動で動くようにする（3-9）
10. 往復テスト（3-10）
11. Muse に決まりを渡す（4 章）

各手順の最後に「**確かめ**」があります。そこが通ってから、次へ進みます。

Windows 版（`docs/windows.md`）と、することは同じです。違うのは次の 4 つです。

| | Windows | Mac |
|---|---|---|
| bash（front.sh を動かす物） | Git for Windows を入れる | Mac に元からある `/bin/bash` を使う（何も入れない） |
| 自動で動かすしくみ | 予定タスク・スタートアップ | LaunchAgent（Mac の、ログインで動かすしくみ） |
| USB の Bluetooth | ドライバーを WinUSB に入れ替える（Zadig） | Mac の設定 1 つで、Mac に使わせないようにする（`nvram`） |
| 命令の入口 | `musegadget-win.cmd` | `bash musegadget-mac.sh` |

## 1. 先に知っておく言葉

- **Muse**: スマホのアプリで話す、チャットの AI です。
- **ガジェット**: Muse につながり、Muse から呼ばれる機械です。この手順書では、自分の Mac がガジェットになります。
- **Developer mode**: Muse アプリで、自分で作ったガジェットをつなげるようにする設定です。
- **SDK トークン**: ガジェットを組み合わせるときに要る、自分専用の文字列です。`mgst_` で始まります。パスワードと同じに扱います。
- **組み合わせ**: スマホの Muse アプリと Mac を、最初に 1 回だけ Bluetooth で引き合わせることです。
- **常駐**: Mac の中で動き続け、Muse とつながっている役です（ガジェットの本体）。
- **Claude Code**: Mac の中で動く AI の作業道具です。ファイルを読み書きします。
- **ターミナル**: 命令を打つアプリです。「アプリケーション」→「ユーティリティ」→「ターミナル」にあります。
- **front.sh（受付）**: 頼みを受け取り、順番待ちに置く短いプログラムです。
- **係**: Mac の中で動き続け、順番待ちの頼みを Claude Code に渡す役です。front.sh が兼ねます。
- **LaunchAgent**: Mac にログインしたとき、決めたプログラムを自動で動かすしくみです。止まったら動かし直します。
- **番号（job）**: 頼み 1 件ごとの名札です。時間がかかる頼みは、番号だけ先に返し、あとで答えを取りに行きます。

## 2. 完成形

```
本人 ⇄ Muse（スマホのアプリ）
        │  インターネット経由（Muse の公式のしくみ）
        ▼
      常駐（ガジェットの本体。LaunchAgent が動かす）
        │  pc.ask … 頼みを原文のまま渡す
        ▼
      front.sh（受付）… 頼みを「順番待ち」に置く
        │
        ▼
      係（LaunchAgent が動かす）… Claude Code を動かす
        │  答えをファイルに残す
        ▼
      pc.result … 常駐が答えを取り、Muse がそのまま本人に届ける
```

Muse が Mac で使える命令は、決めた 4 つだけです。

| 命令 | すること |
|---|---|
| `pc.ask` | 頼みを受付に渡す。すぐ終われば答えを、終わらなければ番号を返す |
| `pc.result` | 番号の答えを取る（最大 540 秒待つ） |
| `pc.jobs` | 係が動いているか・何件動いているかを見る（頼みの中身は見せない） |
| `device.health` | Mac の動いている時間・メモリ・ディスクの空きを見る |

Muse は、Mac で好きな命令を打つこと・好きなファイルを読み書きすることはできません。

Mac の中は、3 つのフォルダに分けます（`~` は自分のホームフォルダ `/Users/<名前>` のことです）。

| フォルダ | 中身 | Claude Code から |
|---|---|---|
| `~/frontdesk` | 受付（front.sh）と、頼み・答えの記録 | 読めない・書けない |
| `~/work` | Claude Code の作業場所 | ここだけ読み書きできる |
| `~/muse-gadget` | このリポジトリ（ガジェットの本体） | 読めない・書けない |

ほかに、SDK トークンと組み合わせの鍵は `~/.musegadget` に入ります（自分だけが読める形にします）。

## 3. 導入手順

### 3-1. 要るものをそろえる

**要るもの**

- macOS 13（Ventura）以降の Mac。電源を入れっぱなしにできる物（Claude Code が macOS 13.0 以降を求めます。公式: https://code.claude.com/docs/en/setup ）
- スマホと、Muse アプリ。Muse のアカウント
- Claude の有料プラン（Claude Code を使うため。Pro など）
- **USB の Bluetooth（ドングル）を 1 つ。** Mac に元からある Bluetooth は使いません（下の「なぜ」）
- USB-C の口しかない Mac なら、USB-A を USB-C に変える物
- インターネット（家の、信用できるネット）

**USB の Bluetooth の選び方**（Windows 版と同じ表です）

| 機械 | 番号（VID:PID） | 状況 |
|---|---|---|
| TP-Link UB500 | `2357:0604` | Windows で、組み合わせまで確かめた。**Mac では試していない** |
| Realtek 8761BUV の物（下の番号） | `0bda:8771`・`0bda:877b`・`0bda:a728`・`0bda:a729`・`0b05:190e`・`2230:0016`・`2550:8761`・`2b89:8761`・`2c0a:8761`・`7392:c611` | 使う部品（Bumble）の対応表に載っている。作った人は試していない |

- 迷ったら、Windows で確かめた TP-Link UB500 を選びます
- 上の表に無い機械は、試していません

**なぜ USB の Bluetooth が要るのか:** Muse アプリは、ガジェットが `MuseGadgetXXXXXX` という名前と、組み合わせの印（メーカーのデータ）を Bluetooth の電波で出すのを探します（上流の SDK の Linux 版の作り）。
Mac の Bluetooth のしくみ（Core Bluetooth）は、プログラムが出す電波に入れられる物が 2 つだけです。Apple の説明では「The peripheral manager only supports two keys」で、名前とサービスの番号だけです（https://developer.apple.com/documentation/corebluetooth/cbperipheralmanager/startadvertising(_:) ）。
そこで、USB の Bluetooth を Mac に使わせず、ガジェットが直接動かします（Google の Bumble という部品を使います）。
Mac に元からある Bluetooth（キーボード・イヤホンなど）は、そのまま使えます（3-7 の (3)）。
組み合わせは最初の 1 回だけです。組み合わせのあとは、Mac はインターネットで Muse とつながります。

**自分の値を調べて、メモする**

ターミナルを開きます。次を打ちます。

```bash
echo "$HOME"; uname -m; sw_vers -productVersion
```

| メモする値 | 調べ方 | 例 |
|---|---|---|
| `<名前>` | 1 行目の、`/Users/` より後ろ | `taro` |
| CPU | 2 行目。`arm64` は Apple シリコン、`x86_64` は Intel（対象外） | `arm64` |
| macOS の版 | 3 行目 | `15.6` |

**確かめ:** 3 行出て、3 行目が `13` 以上で始まれば成功です。`12` 以下なら、この形は作れません（Claude Code が動きません）。

### 3-2. Claude Code を入れる

1. ターミナルで、Claude Code を入れます（公式の説明 https://code.claude.com/docs/en/setup の macOS の命令です）。

```bash
curl -fsSL https://claude.ai/install.sh | bash
```

2. ターミナルを閉じて、開き直します。`claude --version` と打ち、番号が出れば入っています。
3. `claude` と打ち、画面の案内に従ってログインします。終わったら `/exit` と打って閉じます。
4. 作業フォルダを作り、Claude Code が答えるか試します。

```bash
mkdir -p ~/work ~/frontdesk
chmod 700 ~/work ~/frontdesk
cd ~/work
claude -p "こんにちは。一言で返事して" < /dev/null
```

5. **無人で長く動かすため、トークンを作ります（強くおすすめ）。** ふだんのログインは、期限が来ると切れます。切れると、すべての頼みが「Claude Code がエラーで終わった」になります。1 年使えるトークンを作って、係に持たせます。

```bash
claude setup-token
```

   - 画面の案内に従ってログインすると、最後に `sk-ant-` で始まる長い文字列が出ます。これがトークンです
   - 次を打ち、トークンを貼り付けて Enter を押します。貼った文字は画面に出ません

```bash
( umask 077; read -rs t; printf %s "$t" > ~/frontdesk/claude-token; unset t )
```

   - トークンはパスワードと同じです。人に見せない・チャットに書かない・GitHub に上げない
   - `( umask 077; … )` で、自分だけが読めるファイルになります。`wc -c ~/frontdesk/claude-token` で、0 でない数が出れば置けています
   - `frontdesk` は Claude Code から読めない場所なので、頼みの中から盗み読まれることはありません
   - 作り直したいときは、もう一度 `claude setup-token` を打ち、同じ命令で上書きして、係を動かし直します（6 章）

**確かめ:** 4 で、Claude Code の返事が 1 行出れば成功です。
`claude: command not found` と出たら、ターミナルを閉じて開き直し、もう一度打ちます。
5 は、3-6 で係を動かしたとき、係の記録に `ログイン: トークン（claude-token）` と出れば成功です。

### 3-3. Muse アプリの Developer mode と、SDK トークン

Windows 版と同じです。

1. スマホの Muse アプリで、**Settings → Devices → Developer mode** をオンにします。
   - アプリが日本語の表示なら、「設定」→「デバイス」→「開発者モード」のような、近い名前を探します
   - Developer mode が出てこないときは、そこで止めます。この形は作れません（7 章）
2. Mac のブラウザで、https://gadgets.muse.ai/settings/sdk-tokens を開き、Muse のアカウントでログインします（画面では Account → SDK tokens）。
3. 先に、規約（Gadget SDK Terms）を読みます: https://gadgets.muse.ai/sdk-terms
   - 自分のための、お金をとらない使い方が前提です
4. SDK トークンを作ります。`mgst_` で始まる文字列が出ます。
5. **すぐに、パスワード管理アプリ（1Password・Bitwarden・Mac の「パスワード」アプリなど）に保存します。**
   - チャット（Muse を含む）・メール・メモに貼りません
   - GitHub に上げません（このリポジトリの `.gitignore` に入れてあります）
   - 漏れたと思ったら、同じページでそのトークンを取り消し、作り直します
6. Mac に置くのは、3-5 の 3 でやります（画面に出ない形で貼ります）。

**確かめ:** パスワード管理アプリに、`mgst_` で始まるトークンが保存されていれば成功です。

### 3-4. このリポジトリと front.sh を置く

#### (1) このリポジトリを Mac に置く

1. このリポジトリのページで「Code」→「Download ZIP」を押します。「ダウンロード」フォルダの ZIP をダブルクリックすると、展開されます（`git clone` でもかまいません）
2. 展開してできたフォルダ（`muse-gadget-guide-main` のような名前）の名前を `muse-gadget` にして、ホームフォルダ（`/Users/<名前>`）に置きます。Finder で「移動」→「ホーム」を開き、そこへ動かします
   - `muse-gadget` を開いたとき、すぐ中に `README.md` と `gadget` が見えれば正しい形です。もう 1 段フォルダがあるときは、その中身を使います
   - `work` の中には置きません（Claude Code に書き換えられないように）
   - 「書類」「デスクトップ」「ダウンロード」・iCloud Drive の中も避けます。裏で動くプログラムがここを読むと、Mac が許可を聞いてきて、止まることがあります。同期でファイルが固まることもあります

#### (2) front.sh を置く

ターミナルで、次を打ちます。

```bash
cp ~/muse-gadget/frontdesk/front.sh ~/frontdesk/front.sh
cd ~/frontdesk
bash -n front.sh && ! grep -q $'\r' front.sh && echo "形は正しいです"
```

- `形は正しいです` と出れば成功です
- 何も出ない・エラーが出るときは、写すのが途中で切れたか、Windows の改行が入っています。(1) からやり直します

**確かめ:** `ls ~/frontdesk` で `front.sh` が出れば成功です（3-2 で置いたなら `claude-token` も出ます）。

### 3-5. ガジェットの本体を入れる

1. **uv を入れます**（Python とその部品を入れる道具）。公式の説明（https://docs.astral.sh/uv/getting-started/installation/ ）にある次の命令を打ちます。

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

   終わったら、ターミナルを閉じて開き直します。`uv --version` と打ち、番号が出れば入っています。

2. **本体の部品を入れます。** 次を打ちます（数分かかります。Python 3.15 も uv が自動で取ってきます）。

```bash
cd ~/muse-gadget
bash deploy/macos/setup.sh --ble
```

   - `muse-gadget` の中に `.venv`（Python の環境）ができます。部品は PyPI の公式から、照合値が合う物だけが入ります
   - Apple シリコンの Mac は、Windows 版と同じ `deploy/windows/requirements-ble.lock` を使います（Mac 用の部品の照合値も入っています）
   - `~/.musegadget`（状態のフォルダー）ができ、自分だけが読める形（`700`）になります
   - front.sh が使う `timeout` と `sha256sum` の代わりを、`.venv/shims` に置きます（macOS には入っていないため）
   - 最後に点検（doctor）の結果が出ます。この時点では、SDK トークン・組み合わせ・常駐・係が `[注意]` で正しいです

   **Intel の Mac のとき:** setup.sh は「Intel の Mac は対象外です」と出して止まります（1 章の「対象」を見てください）。

3. **SDK トークンを置きます。** 次を打ちます。聞かれたら、パスワード管理アプリからトークンをコピーして貼り（`command` + `V`）、Enter を押します（画面には出ません）。

```bash
bash deploy/macos/set-token.sh
```

   `保存しました:` と出れば終わりです。ファイルは自分だけが読める形（`600`）です。

**確かめ:** 次を打ちます。

```bash
bash musegadget-mac.sh doctor
```

- `[OK] SDK トークン: 置いてある` と出れば成功です
- `[OK] 状態のフォルダーは自分だけが読める` と、`[OK] front.sh:` も出ていれば、3-4 とつながっています
- `[OK] front.sh が使う timeout` と `[OK] front.sh が使う sha256sum` が出ていれば、係の準備もできています
- `[NG]` の行に `trust store` と出たら（証明書の束が読めない・危ない根の証明書がある）、7 章を見ます

### 3-6. 受付の係を動かす

front.sh の `--install`（自動で動かす登録）は Windows 用です。Mac では、このリポジトリの LaunchAgent で係を動かします。

```bash
cd ~/muse-gadget
bash deploy/macos/launch-agents.sh install frontdesk
```

- `入れて、動かしました: local.musegadget.frontdesk` と出ます
- これで、Mac にログインするたびに、係が自動で動きます
- 係がエラーで終わったときは、launchd（Mac の、LaunchAgent を動かす役）が動かし直します。前に動き始めてから 60 秒たつまでは動かしません（`ThrottleInterval`）。本物の Mac での動きは未確認です
- 窓は出ません。係の記録は `~/.musegadget/logs/frontdesk.log` に残ります
- macOS 13 以降では、「バックグラウンド項目が追加されました」のような知らせが出ることがあります。これは今入れた物です。「システム設定」→「一般」→「ログイン項目」（版によって名前が少し違います）で、`bash` などがオフになっていたら、オンにします

**確かめ:** 次を打ちます。

```bash
bash ~/frontdesk/front.sh --check
tail -n 3 ~/.musegadget/logs/frontdesk.log
export PATH="$HOME/muse-gadget/.venv/shims:$PATH"
cd ~/frontdesk
echo "Mac の今の時刻を、date コマンドで調べて、一言で答えて" | bash front.sh main --quick --id test-a
```

- 1 つめで `係: 動いています` と出れば成功です
- 2 つめで `受付の係が動き始めました（…、ログイン: トークン（claude-token））` と出れば、3-2 の 5 のトークンも使えています
- 3 つめは、手で front.sh を使うときの準備です（`sha256sum` の代わりを使えるようにします）
- 4 つめで、20 秒ほどで時刻の答えが出れば成功です
- `@@JOB: test-a` と出たときは、Claude Code の起動に時間がかかっています。10 秒ほど待って、`bash front.sh main --result test-a` を打ちます

### 3-7. USB の Bluetooth を準備する

Windows と違い、ドライバーの入れ替えはありません。Mac の設定（NVRAM という、電源を切っても残る設定）を 1 つ変えて、Mac が USB の Bluetooth を使わないようにします。

#### (1) 差して、番号を確かめる

1. USB の Bluetooth を Mac に差します。**ほかの USB の Bluetooth は差しません。**
2. 「アップル」メニュー →「このMacについて」→「詳しい情報」→ 一番下の「システムレポート」を開きます（版によって、すぐ「システムレポート」のボタンが出ます）。
3. 左の「ハードウェア」→「USB」を選び、差した機械（TP-Link・Bluetooth Radio など）を選びます。
4. 「製品 ID」と「製造元 ID」をメモします。`0x0604`・`0x2357` のように出ます。`0x` の後ろの 4 文字を使います（例: VID `2357`、PID `0604`）。

**確かめ:** メモした番号が、3-1 の表にあれば進みます。表に無いときは、ここで止めます（試していない機械です）。

#### (2) ファームウェアを置く

Realtek の部品は、使うたびにファームウェア（中の部品のプログラム）を読み込ませます。Linux カーネルの公式の linux-firmware から取ります。Mac には何も入りません。

```bash
cd ~/muse-gadget
bash deploy/macos/get-firmware.sh
```

**確かめ:** `置きました: rtl8761bu_fw.bin（sha256 一致）` と `置きました: rtl8761bu_config.bin（sha256 一致）` の 2 行が出れば成功です。
「照合値が合いません」と出たら、置かれていません。7 章を見ます。

#### (3) Mac に USB の Bluetooth を使わせない

Bumble の公式の Mac の説明（https://google.github.io/bumble/platforms/macos.html ）に、次の 1 行があります。

> To use the experimental USB HCI support on macOS, you need to tell macOS not to use the USB Bluetooth controller with its internal Bluetooth stack.

（意味:「Mac で USB の Bluetooth を使うには、Mac に、その USB の Bluetooth を Mac のしくみで使わないよう伝える必要があります」。「experimental」は「試しの段階」という意味です）

1. ターミナルで、次を打ちます。Mac のパスワードを聞かれたら打ちます（画面には出ません）。

```bash
sudo nvram bluetoothHostControllerSwitchBehavior=never
```

2. USB の Bluetooth を抜いて、差し直します。Apple の古い説明（Technical Note TN2295、今は「Retired」= 更新されていない物）に「The Bluetooth LE USB adapter must be connected after performing the NVRAM setting.」（設定のあとに差す）とあるためです。
3. 次を打ち、`bluetoothHostControllerSwitchBehavior	never` と出るのを見ます。

```bash
nvram bluetoothHostControllerSwitchBehavior
```

- この設定の意味は、TN2295 に「when a new HCI is connected, the built-in driver stays attached to the built-in HCI」とあります（新しい Bluetooth をつないでも、Mac は元からある Bluetooth を使い続ける）。https://developer.apple.com/library/archive/technotes/tn2295/_index.html
- そのため、Mac に元からある Bluetooth（キーボード・イヤホンなど）は、そのまま使えるはずです（作った人は Mac で確かめていません）
- 再起動は要りません（Bumble の説明: 「A reboot shouldn't be necessary after that.」）

#### (4) 開けるか確かめる

```bash
cd ~/muse-gadget
bash musegadget-mac.sh ble-check --transport usb:<VID>:<PID>
```

`<VID>:<PID>` は (1) の番号です（例: `usb:2357:0604`）。

- **番号を必ず付けます。** 番号なしの `usb:0` だと、差した物とは別の USB の機器を選ぶおそれがあります
- 番号の書き方は Bumble の公式の説明のとおりです（https://google.github.io/bumble/transports/usb.html の `usb:<vendor>:<product>`）

**確かめ:** `bluetoothHostControllerSwitchBehavior: never` と `USB の Bluetooth を開けました（usb:2357:0604）` と `BLE の広告の命令: 使える` が出れば成功です。
「USB の Bluetooth を使えませんでした」と出たら、7 章を見ます。

#### (5) 元に戻す

組み合わせ（3-8）が済めば、USB の Bluetooth は要りません。抜いてかまいません。
Mac の設定も戻すときは、次を打ちます（`nvram` の `-d` は、その設定を消す指定です。`man nvram` の説明。作った人は Mac で試していません）。

```bash
sudo nvram -d bluetoothHostControllerSwitchBehavior
```

- 戻すと、Mac は差した USB の Bluetooth を、また自分で使うようになります（TN2295 の「default」の動き）
- あとで組み合わせをやり直すときは、もう一度 (3) を行います

### 3-8. Muse アプリと組み合わせる

組み合わせは、家の、信用できるネットで行います。
自分で作るガジェットは「community device」（メーカーが確かめていない機械）の扱いです。組み合わせの途中を、近くの悪い人にのぞかれる攻撃は防げません（上流の SDK の説明のとおりです）。

1. ターミナルで、次を打ちます（番号は 3-7 の (1) の物）。

```bash
cd ~/muse-gadget
bash musegadget-mac.sh pair --transport usb:<VID>:<PID>
```

2. 次の 2 行が出ます。`MuseGadget` の後ろの 6 文字をメモします。

```
Setup open for 10 minutes. In the Muse app, add a device
and choose MuseGadgetXXXXXX.
```

   （英語の意味:「組み合わせを 10 分開きました。Muse アプリで機械を足して、MuseGadgetXXXXXX を選んでください」）
3. **10 分以内に**、スマホの Muse アプリで **Settings → Devices → Add Device**（右上の **+**）を押します。
4. 一覧から、2 でメモした `MuseGadgetXXXXXX` を選びます。
5. 「community device」の注意が出ます。自分の Mac なので **Continue** を押します。
6. Wi-Fi を聞かれたら、出ている物を選びます。Mac はもうネットにつながっているので、パスワードは要りません。
7. ターミナルに `組み合わせが終わりました。` と出ます。

**確かめ:** 次を打ち、`組み合わせ: 済み` と出れば成功です。

```bash
bash musegadget-mac.sh info
```

- このあと、USB の Bluetooth は抜いてかまいません（3-7 の (5)）
- 「No SDK token yet」と出たら、3-5 の 3 をやり直します

### 3-9. ログインしたら自動で動くようにする

常駐を LaunchAgent に入れます。

```bash
cd ~/muse-gadget
bash deploy/macos/launch-agents.sh install gadget
```

- `入れて、動かしました: local.musegadget.gadget` と出ます
- 常駐は、ログインで動きます。エラーで終わったときは、係と同じに launchd が動かし直します（未確認）。2 つ同時には動きません
- 窓は出ません。記録は `~/.musegadget/logs/gadget.log` に残ります
- 中身を見たいときは、`bash deploy/macos/launch-agents.sh install gadget --dry-run` で、入れる物（plist）とする命令が出ます（何も変えません）

**確かめ:** 1 分ほど待って、次を打ちます。

```bash
bash musegadget-mac.sh info
bash deploy/macos/launch-agents.sh status
```

- `常駐: 動いている` と出れば成功です
- 2 つめで、2 つとも `読み込み済み` と出れば成功です
- スマホの Muse アプリの Devices で、Mac がオン（つながっている）になっていれば成功です

**Mac を眠らせない:** 眠っている Mac には、Muse から届きません。

- 「システム設定」の「エネルギー」（MacBook は「バッテリー」→「オプション」）で、「ディスプレイがオフのときに自動でスリープさせない」をオンにします（版と機種で、名前と場所が少し違います）
- MacBook は、ふたを閉じると眠ります（外のディスプレイと電源をつないだときを除く）。ふたは開けておきます
- 一時的に眠らせないだけなら、ターミナルで `caffeinate -i -s` を打ち、その窓を開いたままにします（`-s` は電源につないでいるときだけ効きます。`man caffeinate` の説明）。`control` + `C` で終わります
- このリポジトリは、Mac の眠りの設定を変えません

### 3-10. 往復テスト（3 つ全部やる）

スマホの Muse アプリのチャットで頼みます。

#### テスト A: すぐ終わる頼み

> PC の pc.ask で「Mac の今の時刻を、date コマンドで調べて、一言で答えて」を頼んで

**確かめ:** 時刻の答えが返れば成功です。

#### テスト B: 受付の様子

> PC の pc.jobs で、受付の係が動いているか見て

**確かめ:** 「係が動いている（worker: running）」という答えが返れば成功です。

#### テスト C: 時間がかかる頼み

> PC の pc.ask で「work フォルダに test.txt を作って、今の時刻を 1 行書いて。終わったら中身を見せて」を頼んで

**確かめ:** 答えが返り、`~/work/test.txt` ができていれば成功です。
途中で「調べています。少し待ってください。」が返ったときは、Muse が `pc.result` で答えを取りに行きます。そのまま待ちます。

## 4. Muse に渡す決まり（そのまま渡す文）

Windows 版の 4 章と同じ文を使います（`docs/windows.md` の 4 章）。ガジェットの名前は、Mac でも「PC」のままでかまいません。
7 の文（PC につながらないとき）だけ、次のように替えると分かりやすくなります。

```
6. pc.ask が使えない（Mac につながらない）ときは、「Mac につながりません（Mac の電源・スリープ・ログインを確かめてください）」と伝える。
```

## 5. 運用の決まり（両方の AI に読ませる）

Windows 版の 5 章と同じです。

- 頼みは原文のまま渡す。答えはそのまま届ける。途中の AI がまとめ直さない
- 取り消せない操作（送信・投稿・削除・支払い・予約の確定）は、対象と結果を見せて、本人の OK を取ってから
- パスワード・確認コード・SDK トークンは、チャットやファイルに書かない。パスワード管理アプリに保存して使う
- Mac 側の作業は、作業フォルダ（`work`）の中だけ
- お金の入金・出金は AI にさせない
- `.musegadget` フォルダ（SDK トークンと組み合わせの鍵）は、人にも、ほかの AI にも見せない

## 6. ふだんの使い方

- **Mac を再起動したとき:** Mac にログインすれば、常駐と係は自動で動きます。ログインするまでは、Muse から Mac に届きません（FileVault を使っている Mac は、再起動のあと必ずログインが要ります）
- **様子を見たいとき:** `cd ~/muse-gadget` のあと `bash musegadget-mac.sh doctor`（読むだけの点検）
- **常駐を動かし直したいとき:** `launchctl kickstart -k gui/$(id -u)/local.musegadget.gadget`（係は `local.musegadget.frontdesk`）
- **常駐を止めたいとき:** `bash deploy/macos/launch-agents.sh uninstall gadget`（もう一度 `install gadget` で戻ります）。係は `frontdesk`。もう動かさないときは 9 章
- **記録:** `~/.musegadget/logs/` の `gadget.log`（常駐）・`frontdesk.log`（係）・`launchd-gadget.log`（常駐が記録を始める前の出力）
- **頼みと答えの記録:** `~/frontdesk/jobs/` にあり、7 日たつと自動で消えます
- **トークン（claude-token）を作り直したとき:** 3-2 の 5 で上書きして、`launchctl kickstart -k gui/$(id -u)/local.musegadget.frontdesk`
- **Mac から Muse に知らせを送る（使わなくてよい）:** `bash musegadget-mac.sh send "文"`。送った文は、Muse のチャットでは**本人の発言として**扱われます。ほかのプログラムが作った文をそのまま送らないでください
- **Claude Code に許す操作を変える:** front.sh の `ALLOWED_TOOLS=` の行で決まります。最初は `work` の中の読み書きと、`date` だけです。変え方と注意は、Windows 版（`docs/windows.md`）の 6 章の同じ項目と同じです。変えたら係を動かし直します
- **Muse に見せる名前:** 既定は「Mac」です。Mac の名前（「taro の MacBook Air」のように、持ち主の名前が入りやすい物）は出しません。出したいときは、`config.json` に `"show_pc_name": true` を足し、常駐を動かし直します
- **config.json の作り方:** ターミナルで `nano ~/.musegadget/config.json` と打って書き、`control` + `O`・Enter で保存、`control` + `X` で閉じます。「テキストエディット」は、そのままだと別の形（リッチテキスト）で保存するので使いません。中身は 1 つの `{ }` にまとめます（例: `{"show_pc_name": true, "bash": "/opt/homebrew/bin/bash"}`）
- **front.sh を別の場所に置く:** 2 つ直します。
  1. `~/.musegadget/config.json` を作り、`{"front_sh": "/Users/<名前>/somewhere/front.sh"}` と書きます（常駐が読みます）
  2. 係の LaunchAgent を、新しい場所で入れ直します: `MUSEGADGET_FRONT_SH=/Users/<名前>/somewhere/front.sh bash deploy/macos/launch-agents.sh install frontdesk`
  
  そのあと `launchctl kickstart -k gui/$(id -u)/local.musegadget.gadget` で常駐を動かし直します
- **bash:** 既定は Mac の `/bin/bash`（3.2）です。Homebrew などで入れた新しい bash を使いたいときは、同じ `config.json` に `"bash": "/opt/homebrew/bin/bash"` を足します（係の LaunchAgent は `/bin/bash` のままです）

## 7. うまくいかないとき

| 出た言葉・様子 | 原因 | 直し方 |
|---|---|---|
| Muse アプリに Developer mode が無い | アプリが古い・その国やアカウントで使えない | アプリを新しくする。それでも無いなら、この形は作れません |
| 「PC の受付の係が動いていません。… start-frontdesk をダブルクリック…（手順書 3-4）」 | front.sh の文は Windows 向けです。Mac では、係の LaunchAgent が動いていない・Mac にログインしていない | Mac にログインし、`bash deploy/macos/launch-agents.sh install frontdesk`（3-6）。直らないときは `frontdesk.log` の最後の行を見る |
| 「Mac に front.sh が見つかりません」・doctor の `[NG] front.sh` | front.sh の場所が違う | 3-4 の (2) をやり直す。別の場所なら 6 章の「front.sh を別の場所に置く」 |
| 「Mac に bash が見つかりません」 | `config.json` の `"bash"` が違う | `config.json` の `"bash"` を消すか、正しい場所にする（6 章） |
| `frontdesk.log` に「claude コマンドが見つかりません」 | Claude Code が `~/.local/bin` にも Homebrew の場所にも無い | 3-2 の 1 をやり直し、`bash deploy/macos/launch-agents.sh install frontdesk` |
| `frontdesk.log` に「timeout コマンドが見つかりません（Git for Windows を…）」 | `.venv/shims` が無い（文は Windows 向け） | `bash deploy/macos/setup.sh --ble` をもう一度 |
| `frontdesk.log` に「作業フォルダが見つかりません」 | `work` フォルダが無い | 3-2 の 4 をやり直す |
| 「Claude Code がエラーで終わった」 | ログイン切れが多い（`~/frontdesk/jobs/main/<番号>/err` に `Failed to authenticate` と出る） | 3-2 の 5 でトークンを置き、6 章の「トークンを作り直したとき」 |
| 「時間切れ（600 秒）」 | 頼みが重い | 頼みを小さく分ける。長い作業が多いなら、front.sh の `RUN_TIMEOUT` の 600 を増やし、係を動かし直す |
| 「途中で止まりました」「係が止まったので中止した」 | Mac の再起動・係が止まった | 同じ頼みを、新しい id で出し直す |
| 「ID … は別の頼みで使われている」 | 違う頼みに同じ id を付けた | 新しい id を付ける |
| Muse が「PC につながらない」・アプリで Mac がオフ | Mac がスリープ・ログインしていない・常駐が止まっている | Mac を起こしてログイン。`bash musegadget-mac.sh info` で `常駐: 動いていない` なら `bash deploy/macos/launch-agents.sh install gadget`。直らないときは `gadget.log` の最後の行を見る |
| setup.sh で「uv が見つかりません」 | uv を入れたあとターミナルを開き直していない | ターミナルを閉じて開き直す。だめなら 3-5 の 1 をやり直す |
| setup.sh で「Rosetta」 | ターミナルを Intel のまねで開いている | Finder でターミナルを選び「情報を見る」で「Rosetta を使用して開く」を外し、開き直す |
| doctor の `[NG] 証明書の束` ・「can't read the system trust store」 | 証明書の束のファイルが無い・読めない | Mac の `/etc/ssl/cert.pem` があるか `ls -l /etc/ssl/cert.pem` で見る。`SSL_CERT_FILE` を自分で決めたなら、その場所を直し、`SSL_CERT_FILE=<束の場所> bash deploy/macos/launch-agents.sh install gadget` で常駐も登録し直す（10 章の「証明書」） |
| doctor の `[NG] … still trusts Comodo AAA Services root` などの名前 | 証明書の束に、信用できない根の証明書が入っている | macOS を新しくする。直らないときは、その証明書が入っていない束を `SSL_CERT_FILE` で指す。常駐にも同じ束を使わせるため、`SSL_CERT_FILE=<束の場所> bash deploy/macos/launch-agents.sh install gadget` で登録し直す（ターミナルで設定しただけでは、常駐には効きません） |
| doctor で「ほかの人も読めます」 | 状態のフォルダーやトークンのファイルの、読める人が広い | `bash deploy/macos/setup.sh --ble` をもう一度（`700`・`600` に直します） |
| doctor で「SDK トークンの形が違います」・pair で「No SDK token yet」 | トークンが欠けている・置いていない | パスワード管理アプリからコピーし直し、3-5 の 3 をやり直す |
| 「照合値が合いません」（get-firmware） | linux-firmware の側のファイルが新しくなった | そのファイルは使いません。このリポジトリの Issue で知らせてください |
| ble-check・pair で「設定がまだです … sudo nvram …」 | 3-7 の (3) がまだ | 3-7 の (3) を行い、USB の Bluetooth を差し直す |
| ble-check で「使えませんでした」・`LIBUSB_ERROR_ACCESS`・`LIBUSB_ERROR_BUSY` | Mac がまだ USB の Bluetooth を使っている（設定のあとに差し直していない）など | 3-7 の (3) の 2 で差し直す。だめなら Mac を再起動して、もう一度。それでもだめなら、この Mac ではこの形は作れないかもしれません（Bumble の Mac の USB は「試しの段階」です） |
| ble-check で `No such device`・見つからない | 番号の間違い・差さっていない | 3-7 の (1) で番号を確かめ、`--transport usb:<VID>:<PID>` を直す。USB の口を替える |
| ble-check でファームウェアの言葉が出る | ファームウェアが無い | 3-7 の (2) をやり直す |
| Muse アプリの一覧に `MuseGadget…` が出ない | 10 分過ぎた・Developer mode がオフ・スマホの Bluetooth がオフ・遠い | スマホを Mac の近くに置き、pair からやり直す |
| 「もう組み合わせ済みです」 | 前に組み合わせた | やり直すなら `pair --force`（Muse アプリの Devices から古い Mac を外してから） |
| 「常駐（run）はもう動いています」 | LaunchAgent の常駐が動いている | ふつうの動きです。手で `run` を打つ必要はありません |
| ログインしても動かない | 「ログイン項目」で、バックグラウンドの動きがオフになっている | 「システム設定」→「一般」→「ログイン項目」で、オンにする（3-6） |

## 8. できないこと（正直な注意）

- **この Mac 版は、本物の Mac で一度も動かしていません。** 10 章の「まだ確かめていないこと」に挙げた所は、動かない見込みもあります
- Muse が Mac でできるのは、2 章の 4 つの命令だけです。好きな命令を打つ・好きなファイルを読み書きすることは、わざとできなくしてあります
- 常駐と係は、Mac にログインしているあいだだけ動きます。再起動のあとは、ログインが要ります
- 眠っている Mac には届きません。このリポジトリは眠りの設定を変えません（3-9 の「Mac を眠らせない」）
- 1 回の命令は最長 600 秒です。Claude Code の 1 件は、front.sh の `RUN_TIMEOUT`（既定 600 秒）で打ち切られます
- スレッド名ごとに、会話の続きを覚えることはしません
- `work` の中のファイルは、Claude Code が書き換え・上書きできます。大事な物は `work` に置かないか、控えを取っておきます
- 許可の絞り込みは、Claude Code のしくみに頼っています。本当に守りたい物は、この Mac に置かないのがいちばん確かです
- 組み合わせには、USB の Bluetooth が要ります。Mac に元からある Bluetooth では組み合わせできません（3-1 の「なぜ」）
- Bumble の Mac の USB は、公式の説明で「experimental」（試しの段階）です
- front.sh は、元の手順書の物を 1 文字も変えずに使います。そのため Mac では次のことがあります
  - 係の窓・`start-frontdesk`・Git for Windows のような、Windows 向けの文が出ることがあります（7 章）
  - front.sh は順番待ちの古さを `stat -c` で調べますが、Mac の `stat` はこの書き方を知りません。順番待ちが 4 件以上たまると、古い順ではなく、フォルダの名前の順に動き出すことがあります（3 件までは同時に動くので、順番は関係ありません）
  - `timeout` と `sha256sum` は、このリポジトリの代わりの物（`.venv/shims`）を使います。係が無理やり止められた（`kill -9` など）ときは、動いていた Claude Code が、終わるまで残ることがあります
- Intel の Mac では作れません（1 章）
- このコードは非公式です。Muse の側のしくみが変わると、動かなくなることがあります。上流の SDK の版は `vendor/README.md` の版に固定しています

## 9. 全部消す（元に戻す）

上から順に行います。

1. 常駐と係を止めて、LaunchAgent を消します。

```bash
cd ~/muse-gadget
bash deploy/macos/launch-agents.sh uninstall all
```

2. スマホの Muse アプリの **Settings → Devices** で、Mac を外します。
3. https://gadgets.muse.ai/settings/sdk-tokens で、使った SDK トークンを取り消します。
4. 状態のフォルダー（SDK トークンと組み合わせの鍵）を消します。

```bash
rm -rf ~/.musegadget
```

5. 3-7 の (3) の設定が残っていれば、3-7 の (5) で戻します。
6. 受付を消します: `rm -rf ~/frontdesk`（頼み・答えの記録と `claude-token` も消えます）。
7. このリポジトリのフォルダを消します: `rm -rf ~/muse-gadget`（`.venv` も消えます）。
8. uv・Claude Code は、ほかに使わないなら、それぞれの公式の説明に従って消します（uv: https://docs.astral.sh/uv/getting-started/installation/ の Uninstallation、Claude Code: https://code.claude.com/docs/en/setup の Uninstall Claude Code）。
9. `~/work` は、Claude Code が作った物が入っています。要らなければ消します。

**確かめ:** `ls ~/Library/LaunchAgents | grep musegadget` で何も出ず、`nvram bluetoothHostControllerSwitchBehavior` が「見つからない」という意味の文を出し、Muse アプリの Devices に Mac が無ければ終わりです。

---

## 10. 確かめたこと

**大事: 下の「確かめたこと」は、すべて Windows 11 の PC の上で行いました。本物の Mac では、何も動かしていません。**

**自動の試験（Windows で `.venv\Scripts\python.exe -X utf8 -m pytest tests`）**: Mac の部分の試験は 46 本です（`tests/test_mac_parts.py`・`tests/test_mac_service.py`）。43 本が通り、3 本は Mac・Linux でしか動かない試験なので、Windows では飛ばしました。Windows 版の試験も、Mac の部分を足したあと、通ったままです。本物の Mac・launchctl・Bluetooth・ネットは使わず、代役で確かめました。

- OS の分かれ道（`platform_parts.py`）が、Mac では `mac_proc.py` を選ぶ
- Mac の常駐は、Muse に見せる命令が 4 つ（＋`device.guide`）だけ。`system.run`・`file.read` は断る。front.sh が無いときの文が Mac の手順書を指し、ホームフォルダの名前を `~` で隠す
- Muse に見せる名前は、`config.json` に `"show_pc_name": true` があるときだけ Mac の名前、ほかは「Mac」
- 時間切れのとき、子のプロセスの「組」（process group）全体に止める合図（SIGTERM、残れば SIGKILL）を送る。1 つのプロセスだけに送らない。ふつうに終わったときは何も送らない
- front.sh 用の `timeout` の代わり: front.sh の使い方（`-k 30 600`）を読む。終了の番号（答えのまま・124・137・125・127）。止まった係の下に Claude Code を残さない
- 証明書: 1 つの束のファイルを選び、その中だけを信用する。上流と同じ「信用できない根の証明書」の決まりで、危ない物があれば接続を断り、引退した物は外して注意を出す。読めないときは断る。選ぶ順番（`SSL_CERT_FILE`・Python の既定・`/etc/ssl/cert.pem`）
- LaunchAgent の中身（ログインで動く・エラーで動き直す・1 分あける・記録の場所・PATH）。`launch-agents.sh --dry-run` を Git Bash で動かし、するはずの `launchctl` の命令と plist が出て、何も書かないこと
- `set-token.sh` を Git Bash で動かし、正しい形のトークンだけを置き、画面に出さず、一時ファイルを残さないこと
- `nvram` は読むだけで、書き換えないこと。設定が `never` でないと、組み合わせは Bluetooth にさわる前に止まること
- 組み合わせの部品（Bumble の GATT の部分）は Windows 版と同じ物を使う（写しではない）
- 点検（doctor）は何も書き換えないこと

**front.sh の試験（Git Bash で `bash tests/run-tests.sh`）**: 全部通りました（2026-11-28 の時点で 83 本）。ただし、これは Git for Windows の bash（版 5）と GNU の道具での結果です。Mac の bash 3.2 と BSD の道具では動かしていません。

**台本の形（`bash -n`）**: `musegadget-mac.sh` と `deploy/macos/` の台本を、Git Bash の `bash -n` で確かめました。shellcheck は、この PC に入っていないので使っていません。

**front.sh を Mac の bash 3.2 で動かせるか（文字で読んで確かめた。動かしてはいない）**

- 使っている書き方（`${!v}`・`[[ … =~ … ]]`・`read -r -a`・`<<<`・配列の `"${W[@]:1}"`・`$(< file)`）は、bash 3.2 にもあります。bash 4 からの書き方（`declare -A`・`mapfile`・`${v,,}` など）は使っていません
- `--gate`（SSH の門番）だけは、bash 3.2 では空の配列と `set -u` で止まる見込みです。Mac 版は `--gate` を使いません
- `timeout` と `sha256sum` は macOS に無いので、代わりの物を置きます（3-5）。`stat -c` は動かず、順番待ちの順番だけが変わります（8 章）
- `find -mmin`・`mktemp`・`sed`・`tr`・`cut`・`cmp`・`sleep 0.5` は、Mac の物でも同じ書き方で使えるはずです（確かめていません）

**Bluetooth について、公式の説明から分かったこと**

- Bumble の Mac の説明: USB の Bluetooth を使うには、Mac に使わせない設定（`sudo nvram bluetoothHostControllerSwitchBehavior="never"`）が要る。試しの段階。再起動は要らないはず（https://google.github.io/bumble/platforms/macos.html ）
- Bumble の USB の説明: libusb は `libusb_package` で自動で入る。番号の書き方は `usb:<vendor>:<product>`（https://google.github.io/bumble/transports/usb.html ）。部品の版のファイルに、Mac 用の `libusb_package` の照合値が入っていることを確かめました
- Apple の TN2295（更新されていない古い説明）: `never` は、新しい Bluetooth をつないでも Mac が元の Bluetooth を使い続ける設定
- Mac に元からある Bluetooth を、このガジェットに使う方法は、Bumble の説明にも Apple の説明にも書かれていません（未確認。使えない物として扱います）

**証明書について**

- python.org の Mac の Python は、自分の OpenSSL を持ち、「Install Certificates.command」を動かすまで証明書を持たない（python.org の Mac の説明）
- uv が入れる Python（python-build-standalone）が、Mac でどこの証明書を読むかは、公式の説明が見つかりませんでした（未確認）。そのため、どの Python でも同じに動くよう、束のファイルを 1 つ自分で選んで確かめます
- Mac の `/etc/ssl/cert.pem` は、Mac に元からある証明書の束です。Mac の「キーチェーンアクセス」で外した信用は、ここには入りません（未確認）

**まだ確かめていないこと（全部、本物の Mac が要る物）**

- Mac で、setup.sh・set-token.sh・launch-agents.sh・get-firmware.sh を動かすこと
- `sudo nvram … =never` と、`sudo nvram -d …` で戻すこと
- LaunchAgent が、ログインで動き、止まったら動き直すこと。「ログイン項目」の知らせと設定の名前
- front.sh と係を、Mac の `/bin/bash`（3.2）と BSD の道具で動かすこと。代わりの `timeout`・`sha256sum` を、本物の front.sh から使うこと
- uv が Mac に Python 3.15 を入れること
- 証明書の束の選び方が、実際の Mac で `/etc/ssl/cert.pem` を選び、api.muse.ai につながること
- `nvram` の設定が、Apple シリコンの Mac・新しい macOS でも効くこと。設定のあと、Mac に元からある Bluetooth がそのまま使えること
- Bumble が、Mac で USB の Bluetooth（TP-Link UB500 ほか）を開き、本物の Muse アプリと組み合わせられること
- 本物の Muse・Claude Code と、Mac で往復すること
- システムレポートの「製品 ID」「製造元 ID」の名前
- 眠りの設定の名前と場所
