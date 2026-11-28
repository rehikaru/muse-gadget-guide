"""Bluetooth LE pairing on macOS, through a USB adapter that Bumble drives directly.

macOS has no BlueZ, and its own Bluetooth (CoreBluetooth) does not let a
program set the advertised name the Muse app looks for (MuseGadgetXXXXXX).
Bumble talks HCI to a USB adapter itself over libusb, so the advertisement
matches the Linux client byte for byte. The GATT server and its use by
upstream pair() are win_ble.BumbleBleServer, unchanged (it has nothing
Windows-specific); only the checks and messages here are for macOS.

Bumble's macOS page says of its (experimental) USB support: "you need to tell
macOS not to use the USB Bluetooth controller with its internal Bluetooth
stack", with ``sudo nvram bluetoothHostControllerSwitchBehavior="never"``
(https://google.github.io/bumble/platforms/macos.html). This module only reads
that setting; it never writes it.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys

from gadget import _bootstrap, mac_patch

_bootstrap.setup()     # vendor/ on the path; the macOS stand-ins are applied by each entry point

from gadget.win_ble import (  # noqa: E402  (OS-neutral; see this module's docstring)
    DEFAULT_TRANSPORT, FIRMWARE_DIR, BumbleBleServer, _install_as_upstream_ble_server,
)

__all__ = ["BumbleBleServer", "DEFAULT_TRANSPORT", "check", "cmd_pair", "switch_behavior"]

NVRAM = "/usr/sbin/nvram"
NVRAM_KEY = "bluetoothHostControllerSwitchBehavior"
DOC = "docs/macos.md"
NO_BUMBLE = f"Bumble が入っていません。先に bash deploy/macos/setup.sh --ble を動かします（{DOC} の 3-5）。"
NVRAM_HINT = (f"macOS に USB の Bluetooth を使わせない設定がまだです。ターミナルで "
              f"sudo nvram {NVRAM_KEY}=never を打ち、USB の Bluetooth を差し直します（{DOC} の 3-7）。")


def switch_behavior(run=subprocess.run) -> str | None:
    """The value of the NVRAM variable Bumble's macOS page names, or None if unset/unreadable. Read-only."""
    try:
        out = run([NVRAM, NVRAM_KEY], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if out.returncode != 0:
        return None
    # "bluetoothHostControllerSwitchBehavior\tnever"
    parts = out.stdout.strip().split(None, 1)
    if len(parts) == 2 and parts[0] == NVRAM_KEY:
        return parts[1].strip().strip('"')
    return None


def _nvram_ok() -> bool:
    value = switch_behavior()
    print(f"{NVRAM_KEY}: {value or '（未設定）'}")
    if value != "never":
        print(NVRAM_HINT, file=sys.stderr)
        return False
    return True


def cmd_pair(force: bool = False, transport: str = DEFAULT_TRANSPORT) -> int:
    from musegadget import identity, tls
    from musegadget.cli import _setup_open
    from musegadget.pair import PairOutcome, pair

    mac_patch.apply()
    try:
        import bumble  # noqa: F401
    except ImportError:
        print(NO_BUMBLE, file=sys.stderr)
        return 1
    if not _nvram_ok():
        return 1
    _install_as_upstream_ble_server(transport, identity.load_or_create().mac)
    try:
        result = pair(on_open=_setup_open, force=force)
    except tls.TrustStoreError as exc:
        print(exc, file=sys.stderr)
        return 78
    if result.outcome is PairOutcome.ALREADY_PAIRED:
        print("もう組み合わせ済みです。やり直すときは pair --force を使います。")
        return 0
    if result.outcome is PairOutcome.INVALID_SDK_TOKEN:
        print(result.sdk_token_problem, file=sys.stderr)
        return 1
    if result.outcome is PairOutcome.WINDOW_CLOSED:
        print("組み合わせが終わらないまま、受付の時間（10 分）が過ぎました。もう一度 pair を動かします。", file=sys.stderr)
        return 1
    print(f"組み合わせが終わりました。次は bash deploy/macos/launch-agents.sh install gadget です（{DOC} の 3-9）。")
    return 0


def check(transport: str = DEFAULT_TRANSPORT) -> int:
    """Open the adapter with Bumble, power it on and report what it is. Changes nothing."""
    mac_patch.apply()
    try:
        from bumble import hci
        from bumble.device import Device
        from bumble.transport import open_transport
    except ImportError:
        print(NO_BUMBLE, file=sys.stderr)
        return 1
    nvram_ok = _nvram_ok()
    os.environ.setdefault("BUMBLE_RTK_FIRMWARE_DIR", str(FIRMWARE_DIR))

    async def main() -> int:
        async with await open_transport(transport) as t:
            device = Device.with_hci("MuseGadgetCheck", hci.Address("C0:00:00:00:00:01"), t.source, t.sink)
            await device.power_on()
            host = device.host
            version = getattr(host, "local_version", None)
            print(f"USB の Bluetooth を開けました（{transport}）")
            if version is not None:
                print(f"HCI version {getattr(version, 'hci_version', '?')}, "
                      f"manufacturer {getattr(version, 'company_identifier', '?')}")
            le = host.supports_command(hci.HCI_LE_SET_ADVERTISING_PARAMETERS_COMMAND) \
                if hasattr(host, "supports_command") else None
            print(f"BLE の広告の命令: {'使える' if le else '不明' if le is None else '使えない'}")
            return 0 if nvram_ok else 1

    try:
        return asyncio.run(main())
    except Exception as exc:
        print(f"USB の Bluetooth を使えませんでした（{transport}）: {type(exc).__name__}: {exc}", file=sys.stderr)
        print(f"確かめる所: nvram の設定のあとに差し直したか、--transport usb:<VID>:<PID> の番号が合っているか、"
              f"Realtek なら ble-firmware/ にファームウェアがあるか（{DOC} の 3-7）。", file=sys.stderr)
        return 1
