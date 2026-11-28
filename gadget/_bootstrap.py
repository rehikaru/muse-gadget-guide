"""Load the unmodified upstream musegadget package (vendor/musegadget) on this OS.

The upstream files under ../vendor/musegadget are not edited. The few places
that cannot run on Windows are replaced here, before anything else uses them:

* ``pwd``: upstream executor.py imports it at module level. This gadget never
  uses the upstream Executor (see commands.py), so an empty stand-in is enough.
* ``tls.check_trust_store`` / ``tls.client_context``: upstream reads OpenSSL's
  CA file/directory, which Windows Python doesn't have, and would refuse to
  connect. The replacement reads the Windows certificate stores, looks for the
  same distrusted roots with upstream's own list, and never trusts them, so
  the safety check stays in force (win_tls.py).
* ``error_report._boot_id`` / ``_is_running``: upstream reads /proc and calls
  ``os.kill(pid, 0)``, which on Windows *terminates* the process. Replaced with
  read-only Windows equivalents (win_proc.py).

The state folder defaults to ``%USERPROFILE%\\.musegadget`` (MUSEGADGET_STATE_DIR
overrides it). A macOS port adds its own branch in ``_patch_for_platform``.
"""

from __future__ import annotations

import os
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VENDOR = ROOT / "vendor"
DEFAULT_STATE_DIR = Path.home() / ".musegadget"

_done = False


def setup() -> None:
    global _done
    if _done:
        return
    _done = True
    if str(VENDOR) not in sys.path:
        sys.path.insert(0, str(VENDOR))
    os.environ.setdefault("MUSEGADGET_STATE_DIR", str(DEFAULT_STATE_DIR))
    _patch_for_platform()


def _patch_for_platform() -> None:
    if sys.platform != "win32":
        # The upstream Linux SDK runs as is on Linux; a macOS port goes here.
        return
    if "pwd" not in sys.modules:
        stub = types.ModuleType("pwd")
        stub.__doc__ = "Windows stand-in: upstream executor.py imports pwd; it is never called here."
        sys.modules["pwd"] = stub

    from musegadget import error_report, tls

    from . import win_proc, win_tls

    tls.check_trust_store = win_tls.check_trust_store
    tls.client_context = win_tls.client_context
    error_report._boot_id = win_proc.boot_id
    error_report._is_running = win_proc.is_running
