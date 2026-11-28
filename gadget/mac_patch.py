"""Load the unmodified upstream package on macOS, with the macOS stand-ins.

``gadget._bootstrap.setup()`` puts vendor/ on the path and sets the state
folder (~/.musegadget); its own replacements are for Windows only. On macOS
upstream runs as is (pwd, signals, os.kill(pid, 0) and UNIX sockets all
work), except:

* ``tls.check_trust_store`` / ``tls.client_context`` -> mac_tls.py
  (one checked CA file; see there why OpenSSL's defaults aren't enough)
* ``error_report._boot_id`` -> mac_proc.boot_id (upstream reads /proc)

Every macOS entry point calls ``apply()`` (mac_cli.main, mac_service.run_service,
mac_ble.cmd_pair and check), not an import: importing a mac_* module changes nothing.
"""

from __future__ import annotations

from gadget import _bootstrap

_done = False


def apply() -> None:
    global _done
    _bootstrap.setup()
    if _done:
        return
    _done = True
    from musegadget import error_report, tls

    from gadget import mac_proc, mac_tls

    tls.check_trust_store = mac_tls.check_trust_store
    tls.client_context = mac_tls.client_context
    error_report._boot_id = mac_proc.boot_id
