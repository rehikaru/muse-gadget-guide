# Portions adapted from vendor/musegadget/service.py (Copyright (c) Meta
# Platforms, Inc. and affiliates. Apache License 2.0). MODIFIED by the
# muse-gadget-guide contributors for macOS: run_service uses this repository's
# command table (gadget/commands.py), model name and guide, keeps the local
# UNIX socket inside the owner-only state folder, and holds a lock file so a
# second `run` exits. Not made or endorsed by Meta.
"""`musegadget-mac.sh run`: keep this Mac connected to the owner's Muse.

The service is upstream's own Service, unchanged: on macOS its UNIX socket,
signals and os.kill(pid, 0) work as on Linux. Only where things live differs:
the socket is ``<state folder>/musegadget.sock`` (the folder is 0700, so only
this account can reach it) instead of /run/musegadget, and the commands are
gadget/commands.py instead of upstream's Executor.
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import socket
import stat
from dataclasses import dataclass, field
from pathlib import Path

from gadget import _bootstrap, mac_patch

_bootstrap.setup()     # vendor/ on the path; run_service applies the macOS stand-ins

from musegadget import __version__, config, error_report  # noqa: E402
from musegadget.service import Service  # noqa: E402

from gadget.commands import Commands  # noqa: E402
from gadget.settings import Settings  # noqa: E402

log = logging.getLogger("musegadget")

MODEL_ID = "home-pc-gadget"
MODEL_NAME = "Mac gadget"
SOCKET_FILE = "musegadget.sock"
LOCK_FILE = "run.lock"
DOC = "docs/macos.md"
CONFIG_FILE = "config.json"
DEFAULT_DISPLAY_NAME = "Mac"
MAX_SOCKET_PATH = 103          # sockaddr_un.sun_path on macOS is 104 bytes with the NUL


def default_guide() -> str:
    from musegadget import device_guide

    return device_guide.check((Path(__file__).with_name("guide.md")).read_text(encoding="utf-8"))


def socket_path() -> Path:
    """The local socket: MUSEGADGET_SOCKET if set, else in the state folder."""
    if os.environ.get(config.SOCKET_ENV):
        return Path(os.environ[config.SOCKET_ENV])
    return config.state_dir() / SOCKET_FILE


def short_path(path: Path) -> str:
    """``path`` with the home folder shown as ~, so a text for Muse never holds the account name."""
    home = Path.home()
    try:
        return "~/" + path.relative_to(home).as_posix()
    except ValueError:
        return str(path)


def display_name() -> str:
    """The name Muse shows for this Mac: "Mac", or the Mac's own name if config.json says
    {"show_pc_name": true} (the computer name often holds the owner's name)."""
    try:
        from gadget.commands import show_pc_name      # the shared rule, where there is one
    except ImportError:
        def show_pc_name() -> bool:
            data = config.load_json(CONFIG_FILE)
            return isinstance(data, dict) and data.get("show_pc_name") is True
    return socket.gethostname() if show_pc_name() else DEFAULT_DISPLAY_NAME


class MacCommands(Commands):
    """gadget/commands.py's commands; only the "not found" texts point at the macOS guide."""

    def _missing(self, s: Settings) -> str | None:
        if not s.front.is_file():
            return f"Mac に front.sh が見つかりません（{short_path(s.front)}）。手順書 {DOC} の 3-4 で置きます"
        if not s.bash.is_file():
            return f"Mac に bash が見つかりません（{short_path(s.bash)}）。手順書 {DOC} の 6 章の「bash」を見ます"
        return None


@dataclass
class MacService(Service):
    model_id: str = MODEL_ID
    model_name: str = MODEL_NAME
    guide: str | None = field(default_factory=default_guide)


def state_dir_problem(path: Path) -> str | None:
    """Why the state folder isn't owner-only, or None. Read-only."""
    try:
        info = path.stat()
    except OSError:
        return None
    if not stat.S_ISDIR(info.st_mode):
        return f"{path} is not a folder"
    if hasattr(os, "getuid") and info.st_uid != os.getuid():
        return f"{path} belongs to another account"
    if info.st_mode & 0o077:
        return f"{path} can be read by others (mode {stat.S_IMODE(info.st_mode):o}; it must be 700)"
    return None


class SingleInstance:
    """A lock file in the state folder: a second `run` exits instead of fighting for the pairing."""

    def __init__(self) -> None:
        self._fd: int | None = None

    def __enter__(self) -> "SingleInstance":
        import fcntl

        path = config.state_dir() / LOCK_FILE
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(self._fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(self._fd)
            self._fd = None
            raise SystemExit("常駐（run）はもう動いています（2 つ目は動かしません）")
        return self

    def __exit__(self, *exc) -> None:
        if self._fd is not None:
            os.close(self._fd)            # closing releases the lock
            self._fd = None


def run_service(identity, sdk_token: str | None) -> None:
    mac_patch.apply()
    problem = state_dir_problem(config.state_dir())
    if problem:
        raise SystemExit(f"状態のフォルダーが自分だけの形ではありません: {problem}（{DOC} の 3-5）")
    path = socket_path()
    if len(os.fsencode(str(path))) > MAX_SOCKET_PATH:
        raise SystemExit(f"ソケットの場所が長すぎます（{len(str(path))} 文字）: {path}")

    async def main() -> None:
        service = MacService(identity=identity, executor=MacCommands(), sdk_token=sdk_token,
                             display_name=display_name())
        loop = asyncio.get_running_loop()
        for signum in (signal.SIGTERM, signal.SIGINT):     # launchctl bootout sends SIGTERM
            loop.add_signal_handler(signum, service.stop)
        server = await service.serve_local(path)
        try:
            await service.run()
        finally:
            server.close()
            try:
                path.unlink()
            except OSError:
                pass

    with SingleInstance():
        with error_report.watch_run(__version__):
            asyncio.run(main())
