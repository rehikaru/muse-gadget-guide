#!/bin/bash
# sha256sum（GNU coreutils の sha256sum の代わり。front.sh が頼み文の指紋に使う分だけ）。
# macOS の shasum -a 256 は、同じ「<照合値>  <ファイル名>」の形で出す。
# setup.sh がこれを .venv/shims/sha256sum に置き、LaunchAgent の PATH に入れる。
exec /usr/bin/shasum -a 256 "$@"
