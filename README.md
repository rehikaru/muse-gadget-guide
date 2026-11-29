# Muse ガジェット連携による Claude Code 遠隔実行 手順書

スマホの Muse アプリから自宅 PC の Claude Code へ作業を依頼し、結果をチャットで受け取る仕組みの手順書とコード一式（Windows・macOS）。

> **非公式の配布物。** 個人による作成。Meta（Muse）・Anthropic（Claude）ほか記載の各社とは無関係で、各社の作成物・承認物ではない。
> 個人・非営利での利用が前提。利用前に Muse Gadget SDK の規約（https://gadgets.muse.ai/sdk-terms ）の確認が必要。

## 背景・目的

- Muse 単体では、自宅 PC 内のファイル参照・作業が不可
- Claude Code は PC 内で作業可能だが、PC の前でのみ依頼可能
- 外出先のスマホからの作業依頼を、安全な形で実現することが目的

## 機能

- **作業依頼**: チャットの依頼文を原文のまま Claude Code へ受け渡し
- **長時間の作業への対応**: 即時に終わらない作業は受付番号を返却し、後から結果を取得
- **状態の確認**: 作業の稼働状況、PC のメモリ・ディスク空き容量の取得

## 制限事項

- Muse から実行可能な操作は 4 種類のみ（依頼・結果取得・稼働確認・PC 状態取得）。任意のコマンドの実行は不可
- Claude Code の読み書きは作業用フォルダ 1 つに限定
- macOS 版は実機での動作未確認。Intel 搭載の Mac は対象外

## 仕組み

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

- PC を Muse の「ガジェット」（Muse に接続する機器）として登録
- 登録時のみ USB の Bluetooth でスマホと接続。以降はインターネット経由で通信

## 導入手順（概要）

**必要なもの**（所要時間: 2〜3 時間。うち半分は USB の Bluetooth の準備）
- 常時起動できる PC（Windows 11、または macOS 13 以降の Apple シリコン搭載 Mac）
- Muse アプリを入れたスマホと Muse のアカウント
- Claude の有料プラン（Claude Code の利用に必要）
- USB の Bluetooth アダプター 1 台（動作確認済み: TP-Link UB500）

**手順**
1. OS に合った手順書の参照: Windows は [docs/windows.md](docs/windows.md)、Mac は [docs/macos.md](docs/macos.md)
2. 手順書の「3-1」から順に実施。各手順末尾の「確かめ」の通過後に次の手順へ
3. 最終手順の往復テストとして、Muse へ「PC の pc.ask で、PC の今の時刻を date コマンドで調べて一言で答えて」と依頼
   - 完了条件: PC の時刻がチャットに返信されること

## 注意事項

- **SDK トークン（`mgst_` で始まる文字列）と Claude Code のトークン（`sk-ant-` で始まる文字列）はパスワードと同等。** チャットへの貼り付け・GitHub への登録は禁止。本リポジトリには非収録
- Muse の SDK トークンは gadgets.muse.ai で各自が発行。他人のトークンの借用・購入・配布は禁止
- スマホとの接続作業は、自宅などの信頼できるネットワークで実施
- USB の Bluetooth のドライバーの入れ替え手順あり。**別の機器を選択すると、その機器が使用不可になる。** 手順書の機器番号の確認は省略不可（元に戻す手順も記載）

## 詳細


### リポジトリの構成

| ファイル・フォルダ | 内容 |
|---|---|
| `docs/windows.md`・`docs/macos.md` | 手順書（Windows・Mac） |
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
