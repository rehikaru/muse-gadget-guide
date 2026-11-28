#!/bin/bash
# timeout（GNU coreutils の timeout の代わり。front.sh の係が使う分だけ）。
# macOS には timeout が無いので、setup.sh がこれを .venv/shims/timeout に置き、
# LaunchAgent の PATH に入れる。中身は gadget/mac_timeout.py（Python の標準の部品だけ）。
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../.." && pwd)"          # .venv/shims → リポジトリ
exec "$root/.venv/bin/python" -I "$root/gadget/mac_timeout.py" "$@"
