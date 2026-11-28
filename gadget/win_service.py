# Portions adapted from vendor/musegadget/service.py and cli.py
# (Copyright (c) Meta Platforms, Inc. and affiliates. Apache License 2.0).
# MODIFIED by the muse-gadget-guide contributors for Windows: the local socket
# is a 127.0.0.1 TCP port with a shared secret instead of a UNIX socket, the
# command table is gadget/commands.py, and there are no POSIX signals or child
# reaper. Not made or endorsed by Meta.
"""`musegadget-win run`: keep this PC connected to the owner's Muse."""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import msvcrt
import os
import secrets
import socket
from dataclasses import dataclass, field

from gadget import _bootstrap

_bootstrap.setup()

from musegadget import __version__, config, error_report  # noqa: E402
from musegadget.service import MAX_LOCAL_REQUEST, Service, _discard_line  # noqa: E402

from gadget.commands import Commands, show_pc_name  # noqa: E402

log = logging.getLogger("musegadget")

MODEL_ID = "home-pc-gadget"
MODEL_NAME = "Windows PC gadget"
LOCAL_FILE = "local.json"
LOCK_FILE = "run.lock"


def display_name() -> str:
    """The name Muse shows for this PC: the PC's own name only if the owner opted in
    (config.json "show_pc_name": true); otherwise a neutral one."""
    return socket.gethostname() if show_pc_name() else "Windows PC"


def default_guide() -> str:
    from pathlib import Path

    from musegadget import device_guide

    return device_guide.check((Path(__file__).with_name("guide.md")).read_text(encoding="utf-8"))


@dataclass
class WinService(Service):
    model_id: str = MODEL_ID
    model_name: str = MODEL_NAME
    guide: str | None = field(default_factory=default_guide)
    _local_token: str = field(default_factory=lambda: secrets.token_hex(32), init=False, repr=False)

    # -- Local port (replaces the UNIX socket) -----------------------------------

    async def serve_local(self, path=None) -> asyncio.AbstractServer:
        """Accept messages for Muse from programs on this PC, on 127.0.0.1 only.

        Same requests as upstream, plus ``"auth"``: the token in local.json in
        the state folder, which only the service account (and SYSTEM) can read.
        """
        server = await asyncio.start_server(self._handle_local, "127.0.0.1", 0, limit=MAX_LOCAL_REQUEST)
        port = server.sockets[0].getsockname()[1]
        config.save_json(LOCAL_FILE, {"port": port, "token": self._local_token, "pid": os.getpid()})
        log.info("accepting messages on 127.0.0.1:%d", port)
        return server

    async def _handle_local(self, reader, writer) -> None:
        too_long = False
        try:
            try:
                line = await asyncio.wait_for(reader.readline(), 10)
            except ValueError:
                too_long = True
                reply = {"ok": False, "error": f"the request is over {MAX_LOCAL_REQUEST // (1024 * 1024)} MiB"}
            else:
                request = json.loads(line)
                if not isinstance(request, dict) or not isinstance(request.get("auth"), str) \
                        or not hmac.compare_digest(request["auth"], self._local_token):
                    reply = {"ok": False, "error": "not allowed"}
                else:
                    request.pop("auth")
                    if request.get("op") == "subscribe_chat":
                        await self._local_subscribe(request, reader, writer)
                        return
                    if request.get("op") == "muse_name":
                        reply = self._local_muse_name()
                    else:
                        reply = await self._local_request(json.dumps(request).encode())
        except Exception as exc:
            reply = {"ok": False, "error": f"{type(exc).__name__}"}
        writer.write(json.dumps(reply).encode() + b"\n")
        try:
            await writer.drain()
            if too_long:
                await _discard_line(reader)
        finally:
            writer.close()


class SingleInstance:
    """A lock file in the state folder: a second `run` exits instead of fighting for the pairing."""

    def __init__(self) -> None:
        self._file = None

    def __enter__(self) -> "SingleInstance":
        path = config.state_dir() / LOCK_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        self._file = open(path, "a+b")
        try:
            msvcrt.locking(self._file.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            self._file.close()
            raise SystemExit("常駐（run）はもう動いています（2 つ目は動かしません）")
        return self

    def __exit__(self, *exc) -> None:
        if self._file:
            try:
                msvcrt.locking(self._file.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
            self._file.close()


def run_service(identity, sdk_token: str | None) -> None:
    async def main() -> None:
        service = WinService(identity=identity, executor=Commands(), sdk_token=sdk_token,
                             display_name=display_name())
        server = await service.serve_local()
        try:
            await service.run()
        finally:
            server.close()
            config.delete_json(LOCAL_FILE)

    with SingleInstance():
        with error_report.watch_run(__version__):
            try:
                asyncio.run(main())
            except KeyboardInterrupt:
                pass
