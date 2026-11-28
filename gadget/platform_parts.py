"""The OS-specific parts the shared code needs, chosen once by OS.

Each OS module provides:
  run_fixed(argv, stdin, timeout_s, env, max_out) -> (stdout, stderr, exit code, timed out)
      run a fixed program without a shell; a timeout ends everything it started
  device_health() -> dict
  is_running(pid) -> bool          (read-only)

Windows: win_proc.py. macOS: mac_proc.py.
"""

from __future__ import annotations

import sys

if sys.platform == "win32":
    from gadget.win_proc import device_health, is_running, run_fixed  # noqa: F401
elif sys.platform == "darwin":
    from gadget.mac_proc import device_health, is_running, run_fixed  # noqa: F401
else:  # pragma: no cover - not built yet
    def _missing(*_a, **_k):
        raise NotImplementedError(f"this gadget has no {sys.platform} module yet (see gadget/platform_parts.py)")

    run_fixed = device_health = is_running = _missing
