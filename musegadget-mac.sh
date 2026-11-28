#!/bin/bash
# Muse ガジェット（Mac 版）の命令。例: bash musegadget-mac.sh doctor / info / ble-check / pair / send "文"
# LaunchAgent（deploy/macos/launch-agents.sh）は「bash musegadget-mac.sh run」を動かす。
cd "$(dirname "$0")" || exit 1
exec "./.venv/bin/python" -X utf8 -m gadget.mac_cli "$@"
