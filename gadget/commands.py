"""The only commands Muse can invoke on this PC (shared by every OS).

This replaces upstream's Executor (system.run, file.read, file.write and
drop-ins). Nothing here builds a command line from Muse's parameters: the
programs are fixed (bash running front.sh), parameters are checked for type
and length, and the owner's message goes on stdin, never on a command line
(front.sh's own rule).

  pc.ask         bash front.sh <thread> --quick [--id <id>]      (message on stdin)
  pc.result      waits on front.sh's job state, then bash front.sh <thread> --result <id>
  pc.jobs        read-only list of front.sh's jobs (state and age only, never the text)
  device.health  read-only PC status

The upstream LinkSession answers device.guide itself (guide.md).

front.sh's answer lines: a line starting with "@@" is a signal (front.sh puts a
space before any "@@" line inside Claude Code's answer):
  @@JOB: <id>     still running: get it later with --result
  @@FAILED: <id>  failed; the reason for the owner follows
  @@NOJOB: <id>   no job with this id
  @@ERROR         wrong use or environment; the reason follows
Everything else is text for the owner, unchanged.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import socket
import sys
import threading
import time
from pathlib import Path

from musegadget import __version__
from musegadget.link_client import (
    MAX_CONTROL_MESSAGE_BYTES, REGISTER_ID_BYTES, DeviceDescription, encode_message,
)

from gadget import platform_parts
from gadget.settings import Settings

log = logging.getLogger(__name__)

MAX_MESSAGE_CHARS = 8000
MAX_OUTPUT_BYTES = 96 * 1024
ASK_TIMEOUT_S = 90          # front.sh --quick waits up to FRONT_WAIT_SECS (20 s by default)
RESULT_CALL_TIMEOUT_S = 30  # front.sh --result only reads files
RESULT_WAIT_MAX_S = 540     # one Muse command may take at most 600 s
ALIVE_MAX_AGE_S = 60        # front.sh: the worker touches serve.alive every second
POLL_S = 1.0
RECENT_S = 24 * 3600
RESULT_WAITERS = 2          # pc.result calls that may wait at once; the others answer at once
RESULT_MARGIN_S = 5         # kept free inside a pc.result's timeout_ms besides front.sh's own call
MAX_QUEUED_DEFAULT = 20     # front.sh's FRONT_MAX_QUEUED default: queued + running jobs
DEFAULT_THREAD = "main"
# The same rule as front.sh's valid_name: lowercase letters, digits, - and _; no leading "-" or "_"
# (a name can't turn into an option); no Windows device name (con, nul, com1...), which can't be a
# folder; no capitals, since Windows folders ignore case and "Main" would be "main".
NAME_RE = re.compile(r"(?!(?:con|prn|aux|nul|com[0-9]|lpt[0-9])$)[a-z0-9][a-z0-9_-]{0,63}")
NAME_RULE = ("1 to 64 lowercase letters, digits, - or _ (not starting with - or _; "
             "not con, prn, aux, nul, com0-9 or lpt0-9)")
_SIGNAL = re.compile(r"^@@(JOB|FAILED|NOJOB):\s*(\S+)\s*$|^@@(ERROR)\s*$")

DOC = "docs/windows.md"

SPECS = {
    "pc.ask": {
        "description": (
            "Hand the owner's request, verbatim, to the PC's front desk (front.sh), which runs Claude "
            "Code. Returns status and 'text' for the owner. status 'running' comes with a 'job' id: "
            "call pc.result with it. Up to 8000 characters."
        ),
        "required": {
            "message": {"type": "string", "description": "The owner's request, verbatim."},
        },
        "optional": {
            "id": {"type": "string", "description": "A new id for each request (lowercase letters, digits, - "
                                                    "and _; e.g. 20261128-1530-01). Reuse it only to resend the "
                                                    "same request."},
            "thread": {"type": "string", "description": "Thread name: lowercase letters, digits, - and _ "
                                                        "(default main)."},
        },
        "timeout_ms": (ASK_TIMEOUT_S + 10) * 1000,
    },
    "pc.result": {
        "description": (
            "Get the answer for a job id from pc.ask. Waits up to wait_s seconds (default and max 540). "
            "done=true: send 'text' to the owner. done=false: still running; call pc.result again "
            "with the same job (the job runs only once)."
        ),
        "required": {
            "job": {"type": "string", "description": "The job id pc.ask returned."},
        },
        "optional": {
            "wait_s": {"type": "integer", "description": "Seconds to wait, 1 to 540. Default 540."},
            "thread": {"type": "string", "description": "Same thread as pc.ask (default: found from the job)."},
        },
        "timeout_ms": (RESULT_WAIT_MAX_S + RESULT_CALL_TIMEOUT_S + 20) * 1000,
    },
    "pc.jobs": {
        "description": "Read-only: whether the PC's front desk worker runs, and its jobs "
                       "(id, thread, state, minutes; never the requests' or answers' text).",
        "required": {},
        "optional": {},
        "timeout_ms": 10000,
    },
    "device.health": {
        "description": "PC status (read-only): uptime, memory, free disk space, software version.",
        "required": {},
        "optional": {},
        "timeout_ms": 10000,
    },
}


def ok(payload: dict) -> dict:
    return {"ok": True, "payload": payload}


def error(message: str) -> dict:
    return {"ok": False, "error": message}


def child_env() -> dict:
    """front.sh's environment: this process's, without the gadget's own settings and token."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("MUSEGADGET_")}
    env.pop("CLAUDE_CODE_OAUTH_TOKEN", None)   # the worker reads frontdesk/claude-token itself
    return env


def parse_front(data: bytes) -> tuple[str, str | None, str, bool]:
    """front.sh's output -> (status, job, text for the owner, truncated)."""
    cut = len(data) > MAX_OUTPUT_BYTES
    text = data[:MAX_OUTPUT_BYTES].decode("utf-8", errors="replace").replace("\r\n", "\n")
    while len(json.dumps(text)) - 2 > MAX_OUTPUT_BYTES:   # JSON escaping can grow non-ASCII text
        text = text[: len(text) * 3 // 4]
        cut = True
    status, job, kept = "done", None, []
    for line in text.split("\n"):
        if line.startswith("@@"):
            m = _SIGNAL.match(line)
            if m and status == "done":
                if m.group(3):
                    status = "error"
                else:
                    status = {"JOB": "running", "FAILED": "failed", "NOJOB": "nojob"}[m.group(1)]
                    job = m.group(2)
            continue                      # every "@@" line is a signal, never text for the owner
        kept.append(line)
    return status, job, "\n".join(kept).strip("\n"), cut


def _last_line(data: bytes) -> str:
    lines = data.decode("utf-8", errors="replace").strip().splitlines()
    return re.sub(r"[\x00-\x1f]", " ", lines[-1])[:300] if lines else ""


def _name(params: dict, key: str, default: str | None) -> str | None:
    value = params.get(key, default)
    if value is None:
        value = default
    return value if isinstance(value, str) and NAME_RE.fullmatch(value) else None


def _check_unknown(params: dict, allowed: set[str]) -> str | None:
    extra = sorted(set(params) - allowed)
    return f"unknown parameter: {extra[0]}" if extra else None


if sys.platform == "win32":
    import ctypes
    import msvcrt
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                 wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    _k32.CreateFileW.restype = wintypes.HANDLE
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _GENERIC_READ = 0x80000000
    _SHARE_ALL = 0x1 | 0x2 | 0x4          # FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE
    _OPEN_EXISTING = 3
    _INVALID_HANDLE = wintypes.HANDLE(-1).value

    def _open_shared(path: Path):
        """Open for reading so that front.sh's ``mv -f`` can still replace or delete the file.

        Python's open() leaves out FILE_SHARE_DELETE, and while it holds a state file
        Windows refuses front.sh's rename onto it ("Device or resource busy")."""
        handle = _k32.CreateFileW(str(path), _GENERIC_READ, _SHARE_ALL, None, _OPEN_EXISTING, 0, None)
        if handle in (None, _INVALID_HANDLE):
            raise OSError(ctypes.get_last_error(), "CreateFileW failed", str(path))
        try:
            fd = msvcrt.open_osfhandle(handle, os.O_RDONLY)
        except OSError:
            _k32.CloseHandle(handle)
            raise
        return open(fd, "rb")
else:
    def _open_shared(path: Path):
        return open(path, "rb")


def _read_small(path: Path, limit: int = 4096) -> str | None:
    try:
        with _open_shared(path) as f:
            return f.read(limit).decode("utf-8", errors="replace").strip()
    except OSError:
        return None


def _shown(path: Path) -> str:
    """A path for a message to Muse, without the user's own folder name."""
    try:
        return "~\\" + str(path.relative_to(Path.home()))
    except ValueError:
        return f"…\\{path.parent.name}\\{path.name}" if path.parent.name else path.name


def _max_queued() -> int:
    value = os.environ.get("FRONT_MAX_QUEUED", "")
    return int(value) if value.isdigit() else MAX_QUEUED_DEFAULT


def show_pc_name() -> bool:
    """The owner's choice (config.json "show_pc_name": true) to show Muse this PC's name."""
    from gadget.settings import config_data

    return config_data().get("show_pc_name") is True


def _age_min(path: Path, now: float) -> int | None:
    try:
        return max(0, int((now - path.stat().st_mtime) // 60))
    except OSError:
        return None


class Commands:
    """Stands in for upstream's Executor: specs() and run() only."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings
        self.drop_ins: dict = {}

    _waiters = threading.BoundedSemaphore(RESULT_WAITERS)    # shared by every instance

    @property
    def settings(self) -> Settings:
        return self._settings or Settings()    # read each time: config.json may change

    def specs(self, *, node_id: str = "", display_name: str = "", version: str = __version__,
              model_id: str = "", model_name: str = "", guide: str | None = None) -> dict:
        specs = dict(SPECS)
        kwargs = {"model_id": model_id, "model_name": model_name} if model_id else {}
        device = DeviceDescription(node_id, display_name, version, specs, guide=guide, **kwargs)
        if len(encode_message(device.register_message("0" * REGISTER_ID_BYTES))) > MAX_CONTROL_MESSAGE_BYTES:
            raise ValueError("device metadata and commands exceed the registration budget")
        return specs

    def run(self, command: str, params: dict, timeout_ms: int | None = None) -> dict:
        started = time.monotonic()
        try:
            if not isinstance(params, dict):
                result = error("params must be an object")
            elif command == "pc.ask":
                result = self.ask(params)
            elif command == "pc.result":
                result = self.result(params, timeout_ms)
            elif command == "pc.jobs":
                result = self.jobs(params)
            elif command == "device.health":
                result = ok({"version": __version__, **self.health()}) if not params \
                    else error("device.health takes no parameters")
            else:
                result = error(f"unsupported command: {command}")
        except Exception as exc:     # never the exception text: it can hold parameters
            log.exception("%s failed", command)
            result = error(f"{command} failed ({type(exc).__name__})")
        log.info("command %s ok=%s status=%s in %d ms", command, result.get("ok"),
                 (result.get("payload") or {}).get("status", "-"), (time.monotonic() - started) * 1000)
        return result

    # -- front.sh -------------------------------------------------------------

    @staticmethod
    def health() -> dict:
        health = dict(platform_parts.device_health())
        health.pop("hostname", None)            # the PC's name only when the owner opted in
        if show_pc_name():
            health["hostname"] = socket.gethostname()
        return health

    def _missing(self, s: Settings) -> str | None:
        if not s.front.is_file():
            return f"PC に front.sh が見つかりません（{_shown(s.front)}）。手順書 {DOC} の 3-4 で置きます"
        if not s.bash.is_file():
            return f"PC に bash が見つかりません（{_shown(s.bash)}）。Git for Windows を入れます（{DOC} の 3-2）"
        return None

    def _waiting(self, s: Settings) -> int:
        """front.sh's queued and running jobs (as front.sh --quick counts them)."""
        count = 0
        try:
            threads = [d for d in s.jobs.iterdir() if d.is_dir()]
        except OSError:
            return 0
        for tdir in threads:
            try:
                jobs = [d for d in tdir.iterdir() if d.is_dir()]
            except OSError:
                continue
            count += sum(1 for d in jobs if _read_small(d / "state", 64) in ("queued", "running"))
        return count

    def _front(self, s: Settings, args: list[str], stdin: bytes, timeout_s: float):
        argv = [str(s.bash), s.front.as_posix(), *args]
        return platform_parts.run_fixed(argv, stdin, timeout_s, child_env(), MAX_OUTPUT_BYTES)

    def _payload(self, out: bytes, err: bytes, code: int, timed_out: bool, what: str, timeout_s: int):
        if timed_out:
            return None, error(f"the front desk did not answer within {timeout_s} s ({what})")
        status, job, text, cut = parse_front(out)
        # front.sh exits 2 with @@ERROR for a wrong use; anything else non-zero is unexpected.
        if code != 0 and not (code == 2 and status == "error"):
            reason = _last_line(err)
            return None, error(f"the front desk exited with {code}" + (f": {reason}" if reason else ""))
        payload: dict = {"status": status, "text": text}
        if job:
            payload["job"] = job
        if cut:
            payload["truncated"] = True
        return payload, None

    # -- pc.ask ---------------------------------------------------------------

    def ask(self, params: dict) -> dict:
        if (problem := _check_unknown(params, {"message", "thread", "id"})):
            return error(problem)
        message = params.get("message")
        if not isinstance(message, str) or not message.strip():
            return error("message is required")
        if len(message) > MAX_MESSAGE_CHARS:
            return error(f"message is over {MAX_MESSAGE_CHARS} characters")
        try:
            body = message.encode("utf-8")
        except UnicodeEncodeError:        # e.g. a lone surrogate
            return error("message is not valid text")
        thread = _name(params, "thread", DEFAULT_THREAD)
        if thread is None:
            return error(f"thread must be {NAME_RULE}")
        job_id = None
        if "id" in params and params["id"] is not None:
            job_id = _name(params, "id", None)
            if job_id is None:
                return error(f"id must be {NAME_RULE}")
        s = self.settings
        if (missing := self._missing(s)):
            return ok({"status": "error", "text": missing})
        # front.sh's own id for a request without one: its text's fingerprint
        job = job_id or "h" + hashlib.sha256(body).hexdigest()[:24]
        # Early check only when the limit is set in this process's environment; otherwise front.sh's own
        # limit (FRONT_MAX_QUEUED inside front.sh, which the owner may raise) decides.
        if os.environ.get("FRONT_MAX_QUEUED", "").isdigit() and not (s.jobs / thread / job).is_dir():
            waiting, cap = self._waiting(s), _max_queued()
            if waiting >= cap:
                return error(f"the front desk has {waiting} jobs queued or running (limit {cap}); "
                             f"順番待ちが多すぎます（動いている頼みと順番待ちが合わせて {waiting} 件。"
                             f"上限 {cap} 件）。いまの頼みが終わってから、もう一度頼んでください")
        args = [thread, "--quick"] + (["--id", job_id] if job_id else [])
        out, err, code, timed_out = self._front(s, args, body, ASK_TIMEOUT_S)
        if timed_out:
            return error(f"the front desk did not answer within {ASK_TIMEOUT_S} s (pc.ask). The request may "
                         f"still run: call pc.result with job {job} and thread {thread} (the same job; "
                         f"do not send pc.ask again with a new id)")
        payload, failure = self._payload(out, err, code, timed_out, "pc.ask", ASK_TIMEOUT_S)
        if failure:
            return failure
        if payload["status"] == "running":
            payload["thread"] = thread
            payload["next"] = "Send 'text' to the owner now (if any), then call pc.result with this job."
        return ok(payload)

    # -- pc.result ------------------------------------------------------------

    def _find_thread(self, s: Settings, job: str) -> str:
        try:
            found = [d.name for d in s.jobs.iterdir()
                     if NAME_RE.fullmatch(d.name) and (d / job).is_dir()]
        except OSError:
            found = []
        return found[0] if len(found) == 1 else DEFAULT_THREAD

    def _alive(self, s: Settings) -> bool:
        try:
            return time.time() - s.alive.stat().st_mtime < ALIVE_MAX_AGE_S
        except OSError:
            return False

    def result(self, params: dict, timeout_ms: int | None = None) -> dict:
        if (problem := _check_unknown(params, {"job", "wait_s", "thread"})):
            return error(problem)
        job = params.get("job")
        if not isinstance(job, str) or not NAME_RE.fullmatch(job):
            return error(f"job must be the id pc.ask returned ({NAME_RULE})")
        wait_s = params.get("wait_s", RESULT_WAIT_MAX_S)
        if isinstance(wait_s, bool) or not isinstance(wait_s, int) or not 1 <= wait_s <= RESULT_WAIT_MAX_S:
            return error(f"wait_s must be an integer from 1 to {RESULT_WAIT_MAX_S}")
        if isinstance(timeout_ms, int) and not isinstance(timeout_ms, bool) and timeout_ms > 0:
            # Answer before Muse gives up on this call: front.sh's own call and a margin come after the wait.
            wait_s = max(0, min(wait_s, timeout_ms // 1000 - RESULT_CALL_TIMEOUT_S - RESULT_MARGIN_S))
        s = self.settings
        if "thread" in params and params["thread"] is not None:
            thread = _name(params, "thread", None)
            if thread is None:
                return error(f"thread must be {NAME_RULE}")
        else:
            thread = self._find_thread(s, job)
        if (missing := self._missing(s)):
            return ok({"done": True, "status": "error", "text": missing})
        state_file = s.jobs / thread / job / "state"
        # At most RESULT_WAITERS calls wait at once; the others only ask front.sh once.
        waiting = self._waiters.acquire(blocking=False)
        try:
            deadline = time.monotonic() + (wait_s if waiting else 0)
            # Wait on the state file front.sh's worker writes; ask front.sh itself once it changes
            # (or at the deadline), so the answer and every failure text are front.sh's own.
            while time.monotonic() < deadline:
                state = _read_small(state_file)
                if state is None and not state_file.parent.is_dir():
                    break                         # no such job: front.sh says so
                if state not in (None, "", "queued", "running") or not self._alive(s):
                    break                         # finished, failed, or the worker stopped
                time.sleep(POLL_S)
        finally:
            if waiting:
                self._waiters.release()
        out, err, code, timed_out = self._front(s, [thread, "--result", job], b"", RESULT_CALL_TIMEOUT_S)
        payload, failure = self._payload(out, err, code, timed_out, "pc.result", RESULT_CALL_TIMEOUT_S)
        if failure:
            return failure
        payload.setdefault("job", job)
        if payload["status"] == "running":
            payload["done"] = False
            state = _read_small(state_file) or "queued"
            payload["state"] = state if state in ("queued", "running") else "queued"
            minutes = _age_min(state_file.parent / "req", time.time())
            if minutes is not None:
                payload["minutes"] = minutes
            payload["next"] = "Still running. Call pc.result again with the same job."
        else:
            payload["done"] = True
        return ok(payload)

    # -- pc.jobs --------------------------------------------------------------

    def jobs(self, params: dict) -> dict:
        if params:
            return error("pc.jobs takes no parameters")
        s = self.settings
        now = time.time()
        active, finished = [], []
        threads = []
        try:
            threads = sorted(d for d in s.jobs.iterdir() if d.is_dir() and NAME_RE.fullmatch(d.name))
        except OSError:
            pass
        for tdir in threads:
            try:
                ids = [d for d in tdir.iterdir() if d.is_dir() and NAME_RE.fullmatch(d.name)]
            except OSError:
                continue
            for jdir in ids:
                state_file = jdir / "state"
                state = _read_small(state_file, 512)
                if state is None:
                    continue
                item: dict = {"job": jdir.name, "thread": tdir.name,
                              "state": state.split(":", 1)[0][:16] or "queued"}
                since_request = _age_min(jdir / "req", now)
                if since_request is not None:
                    item["minutes"] = since_request
                if item["state"] in ("queued", "running"):
                    in_state = _age_min(state_file, now)
                    if in_state is not None:
                        item["minutes_in_state"] = in_state
                    active.append(item)
                    continue
                try:
                    if now - state_file.stat().st_mtime > RECENT_S:
                        continue
                except OSError:
                    continue
                if item["state"] == "failed":
                    item["reason"] = state.split(":", 1)[1][:200] if ":" in state else ""
                item["minutes_ago"] = _age_min(state_file, now)
                finished.append(item)
        active.sort(key=lambda j: j.get("minutes", 0))
        finished.sort(key=lambda j: j.get("minutes_ago") or 0)
        return ok({"worker": "running" if self._alive(s) else "stopped",
                   "jobs": active[:20], "finished": finished[:10]})
