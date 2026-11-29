# スマホの Muse から、家の PC の Claude Code に仕事を頼む

スマホの Muse に話しかけるだけで、家の PC の Claude Code が作業し、答えがチャットに返ってきます。
このリポジトリには、そのための手順書（Windows・Mac）と、動かすためのコードが入っています。

> **非公式の物です。** 個人が作りました。Meta（Muse）・Anthropic（Claude）ほか、名前が出る会社とは関係ありません。
> 自分のための、お金をとらない使い方が前提です。使う前に Muse の Gadget SDK の規約（https://gadgets.muse.ai/sdk-terms ）を読んでください。

## なぜ作ったか

Muse は話しやすい AI ですが、家の PC の中のファイルを読んだり、作業したりはできません。
Claude Code は PC の中で作業できますが、PC の前にいないと頼めません。

外出中でも、スマホから「PC のあのファイルをまとめて」と頼みたい。
そのために、Muse と Claude Code を、安全な形でつなぎました。

## 何ができるか

- **チャットで頼むと、PC が作業する**: 頼みは原文のまま Claude Code に届きます
- **長い作業も待てる**: すぐ終わらない作業は番号が返り、あとで答えを受け取れます
- **PC の様子を見られる**: 作業が動いているか、PC のメモリやディスクの空きを聞けます

**できないこと**
- Muse が PC で好きな命令を打つことはできません。使える命令は、決めた 4 つだけです（頼む・答えを取る・様子を見る・PC の状態）
- Claude Code が読み書きできるのは、作業用のフォルダ 1 つだけです
- Mac 版は、本物の Mac ではまだ動かしていません。Intel の Mac は対象外です

## どうやって動くか

```
あなた ⇄ Muse（スマホのアプリ）
            │  インターネット経由（Muse の公式のしくみ）
            ▼
        PC のガジェット（常に動いている小さなプログラム）
            │  頼みを原文のまま渡す
            ▼
        受付（front.sh）→ 係 → Claude Code が作業
            │  答えをファイルに残す
            ▼
        ガジェットが答えを取り、Muse があなたに届ける
```

PC は「ガジェット」（Muse につながる機械）として登録します。
登録のとき 1 回だけ、USB の Bluetooth でスマホと組み合わせます。そのあとはインターネットでつながります。

## 今すぐ始めるには

**要る物**（時間は 2〜3 時間。半分は USB の Bluetooth の準備です）
- 電源を入れっぱなしにできる PC（Windows 11、または macOS 13 以降の Apple シリコンの Mac）
- Muse アプリが入ったスマホと、Muse のアカウント
- Claude の有料プラン（Claude Code を使うため）
- USB の Bluetooth を 1 つ（確かめた機械: TP-Link UB500）

**手順**
1. 自分の PC の手順書を開く: Windows は [docs/windows.md](docs/windows.md)、Mac は [docs/macos.md](docs/macos.md)
2. 手順書の「3-1」から順に進める。各手順の最後の「確かめ」が通ってから、次へ進む
3. 最後の「往復テスト」で、Muse に「PC の pc.ask で、PC の今の時刻を date コマンドで調べて一言で答えて」と頼む
   - 確かめ: チャットに PC の時刻が返ってくれば完成

## 大事な注意

- **SDK トークン（`mgst_` で始まる）と Claude Code のトークン（`sk-ant-` で始まる）は、パスワードと同じです。** チャットに貼らない・GitHub に上げない。このリポジトリには入っていません
- Muse の SDK トークンは、自分で gadgets.muse.ai で作ります。人のトークンを借りたり、買ったり、配ったりしません
- 組み合わせは、家の信用できるネットで行います
- USB の Bluetooth のドライバーを入れ替える手順があります。**違う機械を選ぶと、その機械が使えなくなります。** 手順書の番号の確かめを飛ばさないでください（戻し方も書いてあります）

## くわしく

### このリポジトリの中身

| ファイル・フォルダ | 中身 |
|---|---|
| `docs/windows.md`・`docs/macos.md` | 手順書（Windows・Mac） |
| `frontdesk/front.sh` | 受付（PC の `~/frontdesk/` に置く 1 ファイル） |
| `gadget/` | ガジェットの本体（Python）。共通の部分・Windows の部分（`win_*.py`）・Mac の部分（`mac_*.py`） |
| `gadget/guide.md` | Muse に見せるガジェットの使い方（Muse 向けなので英語） |
| `vendor/musegadget/` | Muse の公式の Gadget SDK の Python 部品。1 文字も変えていない写し（版は `vendor/README.md`） |
| `deploy/windows/`・`deploy/macos/` | 入れる・置く・登録する・消すための台本と、部品の版を決めたファイル |
| `ble-firmware/` | USB の Bluetooth のファームウェアの置き場所（中身は同梱しない。台本が公式から取る） |
| `musegadget-win.cmd`・`musegadget-mac.sh` | ガジェットの命令（`doctor`・`info`・`pair` など） |
| `tests/` | 自動の試験（`pytest` と、front.sh の `run-tests.sh`） |
| `LICENSE`・`NOTICE`・`frontdesk/LICENSE-MIT` | 使用許諾と、上流から何を使い、何を変えたか |

### 試験の動かし方（作る人向け）

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\windows\setup.ps1 -Ble
uv pip install --python .venv\Scripts\python.exe pytest
.venv\Scripts\python.exe -X utf8 -m pytest tests
& "C:\Program Files\Git\bin\bash.exe" tests/run-tests.sh
```

本物の Muse・Bluetooth・Claude Code は使いません。結果と、本物で確かめたことは、各手順書の 10 章にあります。

### OS ごとの部分（作る人向け）

- OS に依る所は `gadget/platform_parts.py` で分けています。上流の差し替えは、Windows は `gadget/_bootstrap.py`、Mac は `gadget/mac_patch.py` です
- Mac の常駐（`mac_service.py`）は上流の Service をそのまま使い、組み合わせ（`mac_ble.py`）は `win_ble.py` の Bumble の部分を使います（くわしくは `NOTICE`）

### 使用許諾

- このリポジトリ: Apache License 2.0（`LICENSE`）
- `vendor/musegadget/`: Muse Gadget SDK、Copyright (c) Meta Platforms, Inc. and affiliates、Apache License 2.0（`vendor/LICENSE`）。変えた所・差し替えた所は `NOTICE` と、変えたファイルの先頭に書いています
- `frontdesk/front.sh` とその試験: MIT License（`frontdesk/LICENSE-MIT`）
- 入れる部品（PyPI）・ファームウェア（linux-firmware）は、それぞれの使用許諾に従います
