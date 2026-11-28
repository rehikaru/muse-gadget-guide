"""A small stand-in for GNU ``timeout``, for front.sh on macOS.

front.sh's worker runs ``timeout -k 30 <seconds> claude ...`` and refuses to
start without a ``timeout`` command; macOS has none of its own (GNU coreutils
isn't part of macOS). deploy/macos/bin/timeout.sh runs this file with the
gadget's Python (standard library only, ``python -I``).

Only what front.sh uses, with GNU timeout's meaning:

  timeout [-k DURATION] [-s SIGNAL] DURATION COMMAND [ARG]...

* COMMAND runs in its own process group (GNU timeout also moves itself into
  one); after DURATION the whole group gets SIGNAL (default TERM), and KILL
  after the -k duration if anything is left.
* Exit status: COMMAND's own; 124 if it timed out; 137 (128 + 9) if KILL was
  needed; 125 if timeout itself failed; 126/127 if COMMAND can't run / isn't found.
* HUP, INT and TERM sent to this process are passed on to the group, and the
  group ends if the process that started this one goes away (front.sh's worker
  stopping), so a stopped worker doesn't leave Claude Code running.

Durations: a number with an optional s/m/h/d suffix ("600", "30s", "1.5m").
"""

from __future__ import annotations

import os
import re
import signal
import subprocess
import sys
import time

EXIT_TIMEDOUT = 124
EXIT_CANCELED = 125
EXIT_CANNOT_INVOKE = 126
EXIT_ENOENT = 127
_UNITS = {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}
_DURATION = re.compile(r"(\d+(?:\.\d*)?|\.\d+)([smhd]?)")
POLL_S = 0.2


class Usage(Exception):
    pass


def duration(text: str) -> float:
    m = _DURATION.fullmatch(text or "")
    if not m:
        raise Usage(f"invalid time interval '{text}'")
    return float(m.group(1)) * _UNITS[m.group(2)]


def signal_number(text: str) -> int:
    name = text.upper()
    if name.isdigit():
        return int(name)
    if not name.startswith("SIG"):
        name = "SIG" + name
    number = getattr(signal, name, None)
    if not isinstance(number, int):
        raise Usage(f"{text}: invalid signal")
    return int(number)


def parse(argv: list[str]) -> tuple[float, float | None, int, list[str]]:
    """-> (duration, kill-after or None, signal, command)."""
    kill_after: float | None = None
    sig = int(signal.SIGTERM)
    args = list(argv)
    while args and args[0].startswith("-") and args[0] != "-":
        opt = args.pop(0)
        if opt == "--":
            break
        if opt in ("-k", "--kill-after"):
            if not args:
                raise Usage(f"option requires an argument -- '{opt}'")
            kill_after = duration(args.pop(0))
        elif opt.startswith("--kill-after="):
            kill_after = duration(opt.split("=", 1)[1])
        elif opt.startswith("-k") and len(opt) > 2:
            kill_after = duration(opt[2:])
        elif opt in ("-s", "--signal"):
            if not args:
                raise Usage(f"option requires an argument -- '{opt}'")
            sig = signal_number(args.pop(0))
        elif opt.startswith("--signal="):
            sig = signal_number(opt.split("=", 1)[1])
        else:
            raise Usage(f"unsupported option '{opt}'")
    if len(args) < 2:
        raise Usage("missing operand")
    return duration(args[0]), kill_after, sig, args[1:]


class Runner:
    """The timing logic. ``killpg``/``clock``/``sleep``/``parent`` are replaceable for tests."""

    def __init__(self, killpg=None, clock=time.monotonic, sleep=time.sleep, parent=os.getppid) -> None:
        self.killpg = killpg or getattr(os, "killpg", None)
        self.clock, self.sleep, self.parent = clock, sleep, parent
        self.pending: int | None = None          # a signal this process received

    def signal_group(self, pgid: int, sig: int) -> None:
        try:
            self.killpg(pgid, sig)
        except (ProcessLookupError, PermissionError):
            pass

    def wait(self, proc, timeout_s: float, kill_after: float | None, sig: int) -> int:
        start_parent = self.parent()
        deadline = self.clock() + timeout_s if timeout_s > 0 else None
        timed_out = False
        kill_at: float | None = None
        killed = False
        while True:
            code = proc.poll()
            if code is not None:
                break
            now = self.clock()
            if self.pending is not None:                       # passed on, as GNU timeout does
                self.signal_group(proc.pid, self.pending)
                self.pending = None
            elif self.parent() != start_parent:                 # the worker went away
                self.signal_group(proc.pid, int(signal.SIGTERM))
                start_parent = self.parent()
                if kill_at is None:
                    kill_at = now + (kill_after if kill_after is not None else 30.0)
            if deadline is not None and not timed_out and now >= deadline:
                timed_out = True
                self.signal_group(proc.pid, sig)
                if kill_after is not None:
                    kill_at = now + kill_after
            if kill_at is not None and not killed and now >= kill_at:
                killed = True
                self.signal_group(proc.pid, int(getattr(signal, "SIGKILL", 9)))
            self.sleep(POLL_S)
        if killed:
            return 128 + 9
        if timed_out:
            return EXIT_TIMEDOUT
        return code if code >= 0 else 128 - code


def main(argv: list[str] | None = None, runner: Runner | None = None, popen=subprocess.Popen) -> int:
    try:
        timeout_s, kill_after, sig, command = parse(sys.argv[1:] if argv is None else argv)
    except Usage as exc:
        print(f"timeout: {exc}", file=sys.stderr)
        return EXIT_CANCELED
    runner = runner or Runner()
    if runner.killpg is None:
        print("timeout: needs a POSIX system", file=sys.stderr)
        return EXIT_CANCELED

    def remember(signum, _frame) -> None:
        runner.pending = signum

    previous = {}
    for name in ("SIGHUP", "SIGINT", "SIGTERM"):
        if hasattr(signal, name):
            number = getattr(signal, name)
            previous[number] = signal.signal(number, remember)
    try:
        try:
            if _has_process_group(popen):
                proc = popen(command, process_group=0)
            else:
                proc = popen(command, preexec_fn=getattr(os, "setpgrp", None))
        except FileNotFoundError:
            print(f"timeout: failed to run command '{command[0]}': No such file or directory", file=sys.stderr)
            return EXIT_ENOENT
        except OSError as exc:
            print(f"timeout: failed to run command '{command[0]}': {exc.strerror}", file=sys.stderr)
            return EXIT_CANNOT_INVOKE
        return runner.wait(proc, timeout_s, kill_after, sig)
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)


def _has_process_group(popen) -> bool:
    return popen is subprocess.Popen and sys.version_info >= (3, 11)


if __name__ == "__main__":
    sys.exit(main())
