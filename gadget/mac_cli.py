# Portions adapted from vendor/musegadget/cli.py (Copyright (c) Meta Platforms,
# Inc. and affiliates. Apache License 2.0). MODIFIED by the muse-gadget-guide
# contributors for macOS: `send` uses the service's UNIX socket in the state
# folder; run/pair/doctor use this repository's macOS parts; messages are in
# Japanese. Not made or endorsed by Meta.
"""musegadget-mac: Muse ガジェット（Mac 版）の命令。musegadget-mac.sh から動かす。

  run                         Muse につなぎ続ける（ログイン時の LaunchAgent がこれを動かす）
  doctor [--net]              読むだけの点検（--net は api.muse.ai:443 へつながるかも見る）
  info                        名前・node id・組み合わせの有無（秘密の値は出さない）
  send [--session-id ID] [--wait 秒] [--image ファイル] 文...   Mac から Muse のチャットへ送る（"-" で標準入力）
  ble-check [--transport usb:VID:PID]   USB の Bluetooth を Bumble で開けるか（何も変えない）
  pair [--force] [--transport usb:VID:PID]   Bluetooth の組み合わせを 10 分だけ開く

send と info は gadget/cli.py の物を使い、常駐への道だけを UNIX ソケットに替える。
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import stat
import subprocess
import sys
import time
from pathlib import Path

from gadget import _bootstrap, mac_patch

_bootstrap.setup()

from musegadget import config, identity  # noqa: E402

from gadget import cli as shared_cli  # noqa: E402

DOC = "docs/macos.md"


# -- the local socket (replaces gadget/cli.py's 127.0.0.1 port + local.json) -------------

def _socket_path() -> Path:
    from gadget.mac_service import socket_path

    return socket_path()


def local() -> dict | None:
    """{"socket": path} while the service answers on its socket, else None."""
    path = _socket_path()
    if not hasattr(socket, "AF_UNIX") or not path.exists():
        return None
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(5)
            sock.connect(str(path))
            sock.sendall(json.dumps({"op": "muse_name"}).encode() + b"\n")
            json.loads(sock.makefile("rb").readline())
    except (OSError, ValueError):
        return None
    return {"socket": str(path)}


def send_request(request: dict, timeout: float) -> dict:
    """Send one request to the running service; raises OSError/ValueError."""
    path = _socket_path()
    if not path.exists():
        raise OSError("常駐（run）が動いていません（ソケットがない）")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        sock.connect(str(path))
        sock.sendall(json.dumps(request).encode() + b"\n")
        return json.loads(sock.makefile("rb").readline())


def service_running() -> bool:
    return local() is not None


def _use_socket() -> None:
    # gadget/cli.py's cmd_send / cmd_info look these up when they run.
    shared_cli.send_request = send_request
    shared_cli._local = local
    if hasattr(shared_cli, "_service_running"):
        shared_cli._service_running = service_running


# -- run ------------------------------------------------------------------------------

def _file_logging() -> None:
    """Log to ~/.musegadget/logs/gadget.log only (rotated). launchd's own log file
    (launchd-gadget.log) then only gets what Python prints before or outside logging."""
    import logging
    import logging.handlers

    logs = config.state_dir() / "logs"
    logs.mkdir(mode=0o700, parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(logs / "gadget.log", maxBytes=1_000_000,
                                                   backupCount=5, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        handlers=[handler])


def cmd_run(args) -> int:
    import logging

    from gadget.mac_service import run_service

    _file_logging()
    try:
        token = config.sdk_token()
    except ValueError as exc:
        logging.getLogger("musegadget").error("%s", exc)
        return 1
    run_service(identity.load_or_create(), token)
    return 0


# -- doctor -----------------------------------------------------------------------------

def mode_problem(path: Path, want: int) -> str | None:
    """None if ``path`` is this account's and nobody else can read or write it."""
    try:
        info = path.lstat()
    except OSError:
        return None
    if stat.S_ISLNK(info.st_mode):
        return f"{path} はリンクです"
    if hasattr(os, "getuid") and info.st_uid != os.getuid():
        return f"{path} はほかのアカウントの物です"
    if info.st_mode & 0o077:
        return f"{path} をほかの人も読めます（今 {stat.S_IMODE(info.st_mode):o}、{want:o} にする）"
    return None


def bash_version(bash: Path) -> str | None:
    try:
        out = subprocess.run([str(bash), "-c", 'printf %s "$BASH_VERSION"'], capture_output=True,
                             text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout.strip() or None


def find_on(path_value: str, name: str) -> str | None:
    """Where ``name`` is on ``path_value`` with /usr/bin first, as front.sh searches it."""
    return shutil.which(name, path="/usr/bin:" + path_value)


def agent_loaded(label: str) -> bool | None:
    """Whether launchd has the LaunchAgent loaded (launchctl print only reads). None if unknown."""
    if not hasattr(os, "getuid"):
        return None
    try:
        out = subprocess.run(["launchctl", "print", f"gui/{os.getuid()}/{label}"],
                             capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.returncode == 0


def cmd_doctor(args) -> int:
    from musegadget import tls

    from gadget import mac_launchd, mac_tls
    from gadget.settings import Settings

    failed = False

    def report(status: str, what: str) -> None:
        nonlocal failed
        failed |= status == "NG"
        print(f"[{status}] {what}")

    try:
        import cryptography, websockets  # noqa: F401,E401
        report("OK", "Python の部品（cryptography・websockets）")
    except ImportError as exc:
        report("NG", f"Python の部品がありません: {exc.name}（bash deploy/macos/setup.sh）")
    chosen = mac_tls.ca_file()
    problem = tls.trust_store_problem()
    report("NG" if problem else "OK", problem or f"証明書の束: {chosen[0]}（{chosen[1]}。信用できない根の証明書は外して使う）")
    excluded = mac_tls.excluded_roots()
    if excluded:
        report("注意", f"信用から外した証明書: {', '.join(excluded)}")

    state = config.state_dir()
    if state.is_dir():
        bad = mode_problem(state, 0o700)
        report("NG" if bad else "OK", bad and f"状態のフォルダー: {bad}（bash deploy/macos/setup.sh をもう一度）"
               or f"状態のフォルダーは自分だけが読める: {state}")
        token_file = state / config.SDK_TOKEN_FILE
        if token_file.exists():
            bad = mode_problem(token_file, 0o600)
            if bad:
                report("NG", f"SDK トークンのファイル: {bad}（bash deploy/macos/set-token.sh をもう一度）")
    else:
        report("注意", f"状態のフォルダーがまだありません: {state}（bash deploy/macos/setup.sh）")
    try:
        token = config.sdk_token()
        report("OK" if token else "注意", "SDK トークン: " + ("置いてある" if token else "まだ（bash deploy/macos/set-token.sh）"))
    except ValueError:
        report("NG", "SDK トークンの形が違います（gadgets.muse.ai からコピーし直して set-token.sh）")
    pairing = config.load_json(config.PAIRING_FILE)
    problem = config.pairing_problem(pairing) if pairing else "まだ組み合わせていません（pair）"
    report("注意" if problem else "OK", problem or "組み合わせ済み")
    running = local()
    report("OK" if running else "注意", "常駐（run）: " + ("動いている" if running else "動いていない"))

    s = Settings()
    version = bash_version(s.bash) if s.bash.is_file() else None
    report("OK" if version else "NG", f"bash: {s.bash}（{s.bash_from}）" + (f" {version}" if version else ""))
    report("OK" if s.front.is_file() else "NG", f"front.sh: {s.front}（{s.front_from}）")
    agent_path = mac_launchd.agent_path()
    for name in ("timeout", "sha256sum"):
        where = find_on(agent_path, name)
        report("OK" if where else "NG", f"front.sh が使う {name}: " + (where or "見つからない（bash deploy/macos/setup.sh）"))
    claude = find_on(agent_path, "claude")
    report("OK" if claude else "NG", "claude: " + (claude or f"見つからない（{DOC} の 3-2）"))
    try:
        alive = time.time() - s.alive.stat().st_mtime < 60
    except OSError:
        alive = False
    report("OK" if alive else "注意", "受付の係（front.sh --serve）: " + (
        "動いている" if alive else "動いていない（bash deploy/macos/launch-agents.sh install frontdesk）"))
    for name in ("frontdesk", "gadget"):
        label = mac_launchd.LABELS[name]
        loaded = agent_loaded(label)
        if loaded is not None:
            report("OK" if loaded else "注意", f"LaunchAgent {label}: " + ("読み込み済み" if loaded else "まだ"))
    if args.net:
        from musegadget import network
        report("OK" if network.is_online() else "NG", "api.muse.ai:443 へつながる")
    return 1 if failed else 0


# -- Bluetooth ----------------------------------------------------------------------------

def cmd_ble_check(args) -> int:
    from gadget import mac_ble

    shared_cli._logging(to_file=False)
    return mac_ble.check(args.transport)


def cmd_pair(args) -> int:
    from gadget import mac_ble

    shared_cli._logging(to_file=True)
    return mac_ble.cmd_pair(force=args.force, transport=args.transport)


def main(argv: list[str] | None = None) -> int:
    mac_patch.apply()
    _use_socket()
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="musegadget-mac.sh", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("run").set_defaults(func=cmd_run)
    p = sub.add_parser("send")
    p.add_argument("--session-id")
    p.add_argument("--image")
    p.add_argument("--wait", type=int, choices=range(1, 601), metavar="SECONDS")
    p.add_argument("message", nargs="+")
    p.set_defaults(func=shared_cli.cmd_send)
    sub.add_parser("info").set_defaults(func=shared_cli.cmd_info)
    p = sub.add_parser("doctor")
    p.add_argument("--net", action="store_true")
    p.set_defaults(func=cmd_doctor)
    for name, func in (("ble-check", cmd_ble_check), ("pair", cmd_pair)):
        p = sub.add_parser(name)
        if name == "pair":
            p.add_argument("--force", action="store_true")
        p.add_argument("--transport", default="usb:0")
        p.set_defaults(func=func)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
