# Portions adapted from vendor/musegadget/cli.py (Copyright (c) Meta Platforms,
# Inc. and affiliates. Apache License 2.0). MODIFIED by the muse-gadget-guide
# contributors: `send` talks to the service's 127.0.0.1 port with the token
# from local.json instead of a UNIX socket; run/pair/info/doctor use this
# repository's Windows parts; messages are in Japanese. Not made or endorsed by Meta.
"""musegadget-win: Muse ガジェット（Windows 版）の命令。

  run                         Muse につなぎ続ける（ログオン時の予定タスクがこれを動かす）
  doctor [--net]              読むだけの点検（--net は api.muse.ai:443 へつながるかも見る）
  info                        名前・node id・組み合わせの有無（秘密の値は出さない）
  send [--session-id ID] [--wait 秒] [--image ファイル] 文...   PC から Muse のチャットへ送る（"-" で標準入力）
  ble-check [--transport usb:0]      USB の Bluetooth を Bumble で開けるか（何も変えない）
  pair [--force] [--transport usb:0] Bluetooth の組み合わせを 10 分だけ開く
"""

from __future__ import annotations

import argparse
import json
import logging
import logging.handlers
import os
import socket
import subprocess
import sys
import time

from gadget import _bootstrap

_bootstrap.setup()

from musegadget import config, identity  # noqa: E402

EXIT_NO_ANSWER = 3


def _logging(to_file: bool) -> None:
    # pythonw.exe (the scheduled task) has no stderr; log to the file only then.
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stderr)] if sys.stderr is not None else []
    if to_file:
        logs = config.state_dir() / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.handlers.RotatingFileHandler(
            logs / "gadget.log", maxBytes=1_000_000, backupCount=5, encoding="utf-8"))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        handlers=handlers)


def cmd_run(args) -> int:
    if args.state_dir:                    # register-task.ps1 -StateDir: the task's own state folder
        os.environ["MUSEGADGET_STATE_DIR"] = args.state_dir
    from gadget import win_service

    _logging(to_file=True)
    try:
        token = config.sdk_token()
    except ValueError as exc:
        logging.getLogger("musegadget").error("%s", exc)
        return 1
    win_service.run_service(identity.load_or_create(), token)
    return 0


def _local() -> dict | None:
    data = config.load_json("local.json")
    if not data or not isinstance(data.get("port"), int) or not isinstance(data.get("token"), str):
        return None
    return data


def _service_running() -> bool:
    """local.json is there and its pid really runs (a crash can leave local.json behind)."""
    from gadget import platform_parts

    local = _local()
    pid = local.get("pid") if local else None
    return isinstance(pid, int) and not isinstance(pid, bool) and platform_parts.is_running(pid)


def send_request(request: dict, timeout: float) -> dict:
    """Send one request to the running service; raises OSError/ValueError."""
    local = _local()
    if local is None:
        raise OSError("常駐（run）が動いていません（local.json がない）")
    with socket.create_connection(("127.0.0.1", local["port"]), timeout=timeout) as sock:
        sock.sendall(json.dumps({**request, "auth": local["token"]}).encode() + b"\n")
        return json.loads(sock.makefile("rb").readline())


def cmd_send(args) -> int:
    from musegadget.cli import _read_image
    from musegadget.link_client import printable

    message = sys.stdin.read() if args.message == ["-"] else " ".join(args.message)
    request: dict = {"message": message}
    if args.session_id:
        request["session_id"] = args.session_id
    if args.image:
        image = _read_image(args.image)
        if image is None:
            return 1
        request["image"] = image
    if args.wait:
        request["wait"] = args.wait
    try:
        reply = send_request(request, args.wait + 30 if args.wait else 90)
    except (OSError, ValueError) as exc:
        print(f"常駐につながりません: {exc}", file=sys.stderr)
        return 1
    if not reply.get("ok"):
        prefix = "届いていないかもしれません" if reply.get("sent") == "unknown" else "届きませんでした"
        print(f"{prefix}: {reply.get('error') or reply}", file=sys.stderr)
        return 1
    if args.wait:
        text, detail = reply.get("reply"), printable(str(reply.get("detail") or ""))
        if not isinstance(text, str):
            print(f"Muse に送りましたが、答えがありませんでした: {detail}", file=sys.stderr)
            return EXIT_NO_ANSWER
        if text:
            print(text)
        else:
            print("Muse は文の答えなしで終わりました。", file=sys.stderr)
        if reply.get("partial"):
            print(f"Muse はまだ答えている途中でした: {detail}", file=sys.stderr)
            return EXIT_NO_ANSWER
        return 0
    print("Muse に送りました。")
    return 0


def cmd_info(args) -> int:
    ident = identity.load_or_create()
    pairing = config.load_json(config.PAIRING_FILE)
    try:
        token_state = config.sdk_token_fingerprint(config.sdk_token())
    except ValueError:
        token_state = "形が違う"
    print(f"状態のフォルダー: {config.state_dir()}")
    print(f"Bluetooth の名前: {ident.ble_name}")
    print(f"node id:          {ident.node_id}")
    print(f"SDK トークン:     {token_state}")
    print(f"組み合わせ:       {'済み' if pairing else 'まだ'}")
    print(f"常駐:             {'動いている' if _service_running() else '動いていない'}")
    return 0


def _acl_principals(path) -> list[str]:
    try:
        out = subprocess.run(["icacls", str(path)], capture_output=True, text=True, timeout=15,
                             encoding="mbcs", errors="replace").stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    names = []
    for line in out.splitlines():
        line = line.replace(str(path), "").strip()
        if ":" in line and "(" in line:
            names.append(line.split(":", 1)[0].strip())
    return names


def cmd_doctor(args) -> int:
    from gadget import win_tls
    from gadget.settings import Settings
    from musegadget import tls

    failed = False

    def report(status: str, what: str) -> None:
        nonlocal failed
        failed |= status == "NG"
        print(f"[{status}] {what}")

    try:
        import cryptography, websockets  # noqa: F401,E401
        report("OK", "Python の部品（cryptography・websockets）")
    except ImportError as exc:
        report("NG", f"Python の部品がありません: {exc.name}（deploy\\windows\\setup.ps1）")
    problem = tls.trust_store_problem()
    report("NG" if problem else "OK", problem or "Windows の証明書ストア（信用できない根の証明書は外して使う）")
    excluded = win_tls.excluded_roots()
    if excluded:
        report("注意", f"信用から外した証明書: {', '.join(excluded)}")

    state = config.state_dir()
    if state.is_dir():
        principals = _acl_principals(state)
        user = os.environ.get("USERNAME", "")
        others = [p for p in principals
                  if not (p.endswith("\\" + user) or p.endswith("SYSTEM") or p.endswith("\\Administrators"))]
        report("注意" if others else "OK",
               f"状態のフォルダーを読める人: {', '.join(principals) or '?'}"
               + ("（ほかの人も読めます。setup.ps1 をもう一度）" if others else ""))
    else:
        report("注意", f"状態のフォルダーがまだありません: {state}（deploy\\windows\\setup.ps1）")
    try:
        token = config.sdk_token()
        report("OK" if token else "注意", "SDK トークン: " + ("置いてある" if token else "まだ（deploy\\windows\\set-token.ps1）"))
    except ValueError:
        report("NG", "SDK トークンの形が違います（gadgets.muse.ai からコピーし直して set-token.ps1）")
    pairing = config.load_json(config.PAIRING_FILE)
    problem = config.pairing_problem(pairing) if pairing else "まだ組み合わせていません（pair）"
    report("注意" if problem else "OK", problem or "組み合わせ済み")
    running = _service_running()
    report("OK" if running else "注意", "常駐（run）: " + ("動いている" if running else "動いていない"))

    s = Settings()
    report("OK" if s.bash.is_file() else "NG", f"bash: {s.bash}（{s.bash_from}）")
    report("OK" if s.front.is_file() else "NG", f"front.sh: {s.front}（{s.front_from}）")
    try:
        alive = time.time() - s.alive.stat().st_mtime < 60
    except OSError:
        alive = False
    report("OK" if alive else "注意", "受付の係（front.sh --serve）: " + (
        "動いている" if alive else "動いていない（frontdesk の start-frontdesk をダブルクリック）"))
    if args.net:
        from musegadget import network
        report("OK" if network.is_online() else "NG", "api.muse.ai:443 へつながる")
    return 1 if failed else 0


def cmd_ble_check(args) -> int:
    from gadget import win_ble

    _logging(to_file=False)
    return win_ble.check(args.transport)


def cmd_pair(args) -> int:
    from gadget import win_ble

    _logging(to_file=True)
    return win_ble.cmd_pair(force=args.force, transport=args.transport)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="musegadget-win", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run")
    p.add_argument("--state-dir", help="状態のフォルダー（既定: %%USERPROFILE%%\\.musegadget）")
    p.set_defaults(func=cmd_run)
    p = sub.add_parser("send")
    p.add_argument("--session-id")
    p.add_argument("--image")
    p.add_argument("--wait", type=int, choices=range(1, 601), metavar="SECONDS")
    p.add_argument("message", nargs="+")
    p.set_defaults(func=cmd_send)
    sub.add_parser("info").set_defaults(func=cmd_info)
    p = sub.add_parser("doctor")
    p.add_argument("--net", action="store_true")
    p.set_defaults(func=cmd_doctor)
    p = sub.add_parser("ble-check")
    p.add_argument("--transport", default="usb:0")
    p.set_defaults(func=cmd_ble_check)
    p = sub.add_parser("pair")
    p.add_argument("--force", action="store_true")
    p.add_argument("--transport", default="usb:0")
    p.set_defaults(func=cmd_pair)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
