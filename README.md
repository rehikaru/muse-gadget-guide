# Muse と Claude Code の連携手順（ガジェット版）

[English](README.en.md)

## 概要

スマホの Muse アプリと自宅 PC の Claude Code を連携させる手順書。PC を Muse の「ガジェット」（Muse に接続する機器）として登録し、Muse のチャットから Claude Code へ作業を依頼、結果をチャットで受け取る構成。Windows 11 と macOS（Apple シリコン）に対応。

> **非公式の配布物。** 個人による作成。Meta（Muse）・Anthropic（Claude）ほか記載の各社とは無関係で、各社の作成物・承認物ではない。
> 個人・非営利での利用が前提。利用前に Muse Gadget SDK の規約（https://gadgets.muse.ai/sdk-terms ）の確認が必要。

## 構成

```
利用者 ⇄ Muse（スマホのアプリ）
            │  インターネット経由（Muse 公式の仕組み）
            ▼
        PC のガジェット（常駐プログラム）
            │  依頼文を原文のまま受け渡し
            ▼
        受付（front.sh）→ 係 → Claude Code による作業
            │  結果をファイルに保存
            ▼
        ガジェットが結果を取得し、Muse 経由で利用者へ返信
```

## 前提条件

- 常時起動できる PC（Windows 11、または macOS 13 以降の Apple シリコン搭載 Mac）
- Muse アプリを入れたスマホと Muse のアカウント
- Claude の有料プラン（Claude Code の利用に必要）
- USB の Bluetooth アダプター 1 台（動作確認済み: TP-Link UB500。スマホとの初回接続にのみ使用）

## 手順

### AI による導入（推奨）

PC の Claude Code に次の文を渡すと、Claude Code が [AGENTS.md](AGENTS.md)（AI 向けの導入指示書）に従って導入を進める。人の作業は、スマホの操作・トークンの発行と入力・許可の画面の承認などに限定（一覧は AGENTS.md の「人の作業」）。

```
https://github.com/rehikaru/muse-gadget-guide を ~/muse-gadget に取得し、その AGENTS.md に従って、この PC を Muse のガジェットにして。人の作業が要る所は 1 つずつ指示して。
```

- 事前に必要なもの: Claude Code の導入とログイン（手順 1）
- トークンは、AI に渡さず、AI が示すコマンドを自分のターミナルで実行して入力

### 手順の一覧（人が進める場合も同じ）

| 順 | 作業 | Windows の章 | Mac の章 |
|---|---|---|---|
| 1 | Claude Code の導入（Windows は Git for Windows も） | 3-2 | 3-2 |
| 2 | Muse アプリの Developer mode の有効化と SDK トークンの発行 | 3-3 | 3-3 |
| 3 | 受付（front.sh）の配置と係の起動 | 3-4 | 3-4・3-6 |
| 4 | ガジェット本体の導入 | 3-5 | 3-5 |
| 5 | USB の Bluetooth の準備 | 3-6 | 3-7 |
| 6 | Muse アプリとの接続（ペアリング） | 3-7 | 3-8 |
| 7 | サインイン時の自動起動の設定 | 3-8 | 3-9 |
| 8 | 往復テスト | 3-9 | 3-10 |
| 9 | Muse への運用ルールの受け渡し | 4 章 | 4 章 |

- 手順書: Windows は [docs/windows.md](docs/windows.md)、Mac は [docs/macos.md](docs/macos.md)
- 各手順末尾の「確かめ」の通過後に次の手順へ
- 完了条件: Muse への依頼「PC の pc.ask で、PC の今の時刻を date コマンドで調べて一言で答えて」に対し、PC の時刻がチャットに返信されること

## 注意事項

- Muse から実行可能な操作は 4 種類のみ（依頼・結果取得・稼働確認・PC 状態取得）。任意のコマンドの実行は不可
- Claude Code の読み書きは作業用フォルダ 1 つに限定
- 動作確認の範囲: Windows 版は、本リポジトリの前の形（受付が別の物）で本物の Muse との接続と往復を確認。本リポジトリの形のままでの、本物の Muse・USB の Bluetooth を使った通しの確認は未実施（各手順書の 10 章）
- macOS 版は実機での動作未確認。Intel 搭載の Mac は対象外
- データの流れ: 依頼文と結果は Muse（Meta のサービス）を経由し、依頼文は PC 上の Claude Code から Anthropic のサービスへ送信。自分以外の人に使わせる場合は、使う前にこの流れの説明が必要（Gadget SDK の規約 §3）
- Gadget SDK のトークンはサポート対象外の提供物で、Meta の判断で停止される場合あり（同規約 §5・§6）
- **SDK トークン（`mgst_` で始まる文字列）と Claude Code のトークン（`sk-ant-` で始まる文字列）はパスワードと同等。** チャットへの貼り付け・GitHub への登録は禁止。本リポジトリには非収録
- Muse の SDK トークンは gadgets.muse.ai で各自が発行。他人のトークンの借用・購入・配布は禁止
- スマホとの接続作業は、自宅などの信頼できるネットワークで実施
- USB の Bluetooth のドライバーの入れ替え手順あり。**別の機器を選択すると、その機器が使用不可になる。** 手順書の機器番号の確認は省略不可（元に戻す手順も記載）

## 詳細


### リポジトリの構成

| ファイル・フォルダ | 内容 |
|---|---|
| `docs/windows.md`・`docs/macos.md` | 手順書（Windows・Mac） |
| `AGENTS.md`・`CLAUDE.md` | AI 向けの導入指示書（Claude Code は CLAUDE.md から読み込み） |
| `frontdesk/front.sh` | 受付スクリプト（PC の `~/frontdesk/` に配置） |
| `gadget/` | ガジェット本体（Python）。共通部分・Windows 用（`win_*.py`）・Mac 用（`mac_*.py`） |
| `gadget/guide.md` | Muse 向けのガジェット利用説明（英語） |
| `vendor/musegadget/` | Muse 公式 Gadget SDK の Python 部品（無改変の複製。版は `vendor/README.md`） |
| `deploy/windows/`・`deploy/macos/` | 導入・配置・登録・削除用のスクリプトと、部品の版の固定ファイル |
| `ble-firmware/` | USB の Bluetooth 用ファームウェアの配置先（非同梱。スクリプトで公式から取得） |
| `musegadget-win.cmd`・`musegadget-mac.sh` | ガジェットの操作コマンド（`doctor`・`info`・`pair` など） |
| `tests/` | 自動試験（`pytest`、front.sh 用の `run-tests.sh`） |
| `LICENSE`・`NOTICE`・`frontdesk/LICENSE-MIT` | 使用許諾、上流からの利用部分と変更点 |

### 試験の実行方法（開発者向け）

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\windows\setup.ps1 -Ble
uv pip install --python .venv\Scripts\python.exe pytest
.venv\Scripts\python.exe -X utf8 -m pytest tests
& "C:\Program Files\Git\bin\bash.exe" tests/run-tests.sh
```

本物の Muse・Bluetooth・Claude Code は不使用。試験結果と実機での確認内容は各手順書の 10 章に記載。

### OS ごとの実装（開発者向け）

- OS 依存部分は `gadget/platform_parts.py` で分離。上流の差し替えは、Windows は `gadget/_bootstrap.py`、Mac は `gadget/mac_patch.py`
- Mac の常駐（`mac_service.py`）は上流の Service を流用、接続処理（`mac_ble.py`）は `win_ble.py` の Bumble 部分を流用（詳細は `NOTICE`）

### 使用許諾

- このリポジトリ: Apache License 2.0（`LICENSE`）
- `vendor/musegadget/`: Muse Gadget SDK、Copyright (c) Meta Platforms, Inc. and affiliates、Apache License 2.0（`vendor/LICENSE`）。変更・差し替え箇所は `NOTICE` と各ファイルの先頭に記載
- `frontdesk/front.sh` と試験: MIT License（`frontdesk/LICENSE-MIT`）
- 導入する部品（PyPI）・ファームウェア（linux-firmware）は各使用許諾に準拠
