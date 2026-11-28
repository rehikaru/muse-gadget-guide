# 自宅 PC を Muse のガジェットにする（Claude Code につなぐ）

チャットの AI「Muse」（スマホの Muse アプリ）から、自宅 PC の「Claude Code」に頼みごとを渡すための、手順書とコードです。
PC を Muse の「ガジェット」（Muse につながる機械）にします。
つなぐと「チャットで頼む → PC が作業する → 答えがチャットに返る」ができます。

- Muse が PC で使える命令は、決めた 4 つ（頼む・答えを取る・様子を見る・PC の状態）だけです。好きな命令は打てません
- 頼みは、PC の受付（`front.sh`）が順番に Claude Code に渡します
- 最初に 1 回だけ、USB の Bluetooth でスマホと組み合わせます。そのあとはインターネットでつながります

> **非公式の物です。** 個人が作りました。Meta（Muse）・Anthropic（Claude）ほか、名前が出る会社とは関係ありません。各社が作った物でも、認めた物でもありません。
> 自分のための、お金をとらない使い方を前提にしています。使うときは、Muse の Gadget SDK の規約（https://gadgets.muse.ai/sdk-terms ）を読んでください。

## どの手順書を読むか

| PC | 手順書 | 状況 |
|---|---|---|
| Windows 11 | [docs/windows.md](docs/windows.md) | できています |
| Mac（macOS 13 以降。Apple シリコンだけ。Intel は対象外） | [docs/macos.md](docs/macos.md) | 作りました。本物の Mac ではまだ動かしていません（手順書の 10 章） |

初めての人は、手順書を上から順に進めます。各手順の最後の「確かめ」が通ってから、次へ進みます。

## このリポジトリの中身

| ファイル・フォルダ | 中身 |
|---|---|
| `README.md` | この説明 |
| `docs/windows.md` | Windows の手順書 |
| `docs/macos.md` | Mac の手順書 |
| `frontdesk/front.sh` | 受付スクリプト（PC の `~/frontdesk/` に置く 1 ファイル）。元の手順書（SSH 版）の物と同じ |
| `gadget/` | ガジェットの本体（Python）。どの PC でも同じ部分（`commands.py`・`settings.py`・`cli.py`）と、Windows の部分（`win_*.py`）と、Mac の部分（`mac_*.py`）に分けてある |
| `gadget/guide.md` | Muse に見せるガジェットの使い方（Muse 向けなので英語） |
| `vendor/musegadget/` | Muse の公式の Gadget SDK（Linux 版）の Python 部品。1 文字も変えていない写し。版は `vendor/README.md` |
| `deploy/windows/` | Windows で入れる・置く・登録する・消すための台本と、部品の版を決めたファイル（`requirements*.lock`。Mac も同じ物を使う） |
| `deploy/macos/` | Mac で入れる・置く・登録する・消すための台本と、front.sh 用の `timeout`・`sha256sum` の代わり（`bin/`） |
| `ble-firmware/` | USB の Bluetooth 用のファームウェアの置き場所（中身は同梱しない。Windows は `get-firmware.ps1`、Mac は `get-firmware.sh` が公式から取る） |
| `musegadget-win.cmd` | ガジェットの命令（`doctor`・`info`・`ble-check`・`pair` など） |
| `musegadget-mac.sh` | Mac のガジェットの命令（同じ命令。`bash musegadget-mac.sh doctor` のように使う） |
| `tests/` | 自動の試験。Python の試験（`pytest`）と、front.sh の試験（`run-tests.sh`・`stub/claude`） |
| `LICENSE`・`NOTICE`・`frontdesk/LICENSE-MIT` | 使用許諾と、上流から何を使い、何を変えたか |
| `.gitignore`・`.gitattributes` | トークンや頼みの記録を上げない決まり・改行の決まり |

## 大事な注意

- **SDK トークン（`mgst_` で始まる）と Claude Code のトークン（`sk-ant-` で始まる）は、パスワードと同じです。** チャットに貼らない・GitHub に上げない。このリポジトリには入っていませんし、入れないでください
- Muse の SDK トークンは、自分で gadgets.muse.ai で作ります。人のトークンを借りたり、配ったりしません
- 組み合わせは、家の、信用できるネットで行います
- USB の Bluetooth のドライバーを入れ替える手順があります。**違う機械を選ぶと、その機械が使えなくなります。** 手順書の番号の確かめを飛ばさないでください（戻し方も書いてあります）

## 試験の動かし方（作る人向け）

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\windows\setup.ps1 -Ble
uv pip install --python .venv\Scripts\python.exe pytest
.venv\Scripts\python.exe -X utf8 -m pytest tests
& "C:\Program Files\Git\bin\bash.exe" tests/run-tests.sh
```

本物の Muse・Bluetooth・Claude Code は使いません。結果と、本物で確かめたことは、手順書の 10 章にあります。

## OS ごとの部分（作る人向け）

- OS に依る所は、`gadget/platform_parts.py`（命令の実行・PC の状態）で OS ごとに分けています。上流の差し替えは、Windows は `gadget/_bootstrap.py`、Mac は `gadget/mac_patch.py` です
- Mac の常駐（`mac_service.py`）は上流の Service をそのまま使い、組み合わせ（`mac_ble.py`）は `win_ble.py` の Bumble の部分をそのまま使います（くわしくは `NOTICE`）

## 使用許諾

- このリポジトリ: Apache License 2.0（`LICENSE`）
- `vendor/musegadget/`: Muse Gadget SDK、Copyright (c) Meta Platforms, Inc. and affiliates、Apache License 2.0（`vendor/LICENSE`）。上流から変えた所・差し替えた所は `NOTICE` に書き、変えたファイルの先頭にも書いています
- `frontdesk/front.sh` と、その試験: MIT License（`frontdesk/LICENSE-MIT`）
- 入れる部品（PyPI）・ファームウェア（linux-firmware）は、それぞれの使用許諾に従います
