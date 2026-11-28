# vendor/musegadget（Muse ガジェット SDK の Linux 版の Python 部品・無改変の写し）

- 取得元: https://github.com/facebookincubator/muse-gadget-sdk の `linux/src/musegadget`
- 版: コミット `a5f809f621c4cbdbd37336fe17e7cdb74cebf3fe`（2026-11-26）
- 使用許諾: Apache License 2.0（このフォルダーの `LICENSE`）。Copyright (c) Meta Platforms, Inc. and affiliates.
- このフォルダーのファイルは**1 文字も変えていません**（`__pycache__` を除いて写しただけ）。
- Windows で動かない所は、`gadget/_bootstrap.py` などで外から差し替えています（何を差し替えたかは、リポジトリの一番上の `NOTICE`）。
- 更新するとき: 上流の新しい版の `linux/src/musegadget` でこのフォルダーを丸ごと入れ替え、`tests` を全部通します。上の版の行も書き換えます。
