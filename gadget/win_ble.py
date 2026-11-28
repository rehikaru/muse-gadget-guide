# Portions adapted from vendor/musegadget/ble_server.py (Copyright (c) Meta
# Platforms, Inc. and affiliates. Apache License 2.0). MODIFIED by the
# muse-gadget-guide contributors: the same GATT service, characteristics,
# advertisement and Transport interface, driven by Google's Bumble (PyPI
# "bumble", Apache 2.0) over a USB Bluetooth adapter instead of BlueZ over
# D-Bus. Not made or endorsed by Meta.
"""Bluetooth LE pairing on Windows, through a USB adapter that Bumble drives directly.

Windows' own GATT server (GattServiceProvider) advertises the PC's name and
does not let a program set the advertised name or flags, and the Muse app
looks for ``MuseGadgetXXXXXX``. Bumble talks HCI to the adapter itself, so the
advertisement matches the Linux client byte for byte. The adapter needs the
WinUSB driver for that (Zadig), so Windows doesn't use it meanwhile.

The pairing protocol itself is upstream's, unchanged: ``musegadget.pair.pair``
runs with this BleServer in place of the BlueZ one.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
import threading
import time
import types
from pathlib import Path
from typing import Callable

from gadget import _bootstrap

_bootstrap.setup()

from musegadget.ble_framing import CHUNK_STAGGER_S, MAX_PACKET_BYTES  # noqa: E402

log = logging.getLogger(__name__)

SERVICE_UUID = "7fdd3d1c-38ea-46cf-8b46-314ecf5f240c"
RX_UUID = "4d593029-28a2-4a6e-a1f0-3c2d5e8f9b01"
TX_UUID = "d75dc4ca-7b2b-4e9c-8f0a-1d2e3f4a5b6c"
PAIRED_FLAG_COMPANY_ID = 0xFFFF
_ASSUMED_MTU = MAX_PACKET_BYTES + 3
DEFAULT_TRANSPORT = "usb:0"
FIRMWARE_DIR = Path(__file__).resolve().parent.parent / "ble-firmware"
NO_BUMBLE = "Bumble が入っていません。先に deploy\\windows\\setup.ps1 -Ble を動かします（docs/windows.md 3-5）。"


def _ad(kind: int, data: bytes) -> bytes:
    if len(data) > 29:
        raise ValueError("advertising field too long")
    return bytes([len(data) + 1, kind]) + data


def advertising_data(paired_flag: int = 0) -> bytes:
    """Flags, the setup service UUID and manufacturer data FF FF <flag> (as BlueZ builds it)."""
    import uuid

    data = (_ad(0x01, bytes([0x06]))                                   # LE General Discoverable, no BR/EDR
            + _ad(0x07, uuid.UUID(SERVICE_UUID).bytes[::-1])           # complete list of 128-bit UUIDs
            + _ad(0xFF, PAIRED_FLAG_COMPANY_ID.to_bytes(2, "little") + bytes([paired_flag])))
    if len(data) > 31:
        raise ValueError("advertisement over 31 bytes")
    return data


def scan_response_data(name: str) -> bytes:
    return _ad(0x09, name.encode("ascii"))


def static_random_address(mac: str) -> str:
    """A stable random static address from the identity's MAC (two top bits set)."""
    octets = bytearray(int(x, 16) for x in mac.split(":"))
    octets[0] |= 0xC0
    return ":".join(f"{b:02X}" for b in octets)


class BumbleBleServer:
    """Upstream BleServer's interface (Transport + run/stop), on Bumble."""

    transport_name = DEFAULT_TRANSPORT
    address_mac: str | None = None
    # Tests put an in-process Bumble controller here: an async callable
    # returning an async context manager with .source and .sink.
    open_hci = None

    def __init__(self, local_name: str, on_write: Callable[[bytes], None],
                 on_disconnect: Callable[[], None]) -> None:
        self._local_name = local_name
        self._on_write = on_write
        self._on_disconnect = on_disconnect
        self._lock = threading.Lock()
        self._mtu = _ASSUMED_MTU
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stopping: asyncio.Event | None = None
        self._stop_requested = threading.Event()
        self._device = None
        self._tx = None
        self._connection = None

    # -- Transport (called from the setup worker thread) -------------------------

    def mtu(self) -> int:
        with self._lock:
            return self._mtu

    def send_packets(self, packets: list[bytes]) -> None:
        loop = self._loop
        if loop is None:
            return
        for i, packet in enumerate(packets):
            if i:
                time.sleep(CHUNK_STAGGER_S)
            future = asyncio.run_coroutine_threadsafe(self._notify(packet), loop)
            try:
                future.result(timeout=5)
            except Exception as exc:
                log.warning("notify failed: %s", type(exc).__name__)
                return

    def disconnect(self, delay: float) -> None:
        loop = self._loop
        if loop is not None:
            loop.call_soon_threadsafe(lambda: loop.call_later(
                delay, lambda: asyncio.ensure_future(self._disconnect_now())))

    # -- Lifecycle ----------------------------------------------------------------

    def run(self) -> None:
        """Advertise and serve until stop(). Blocks."""
        asyncio.run(self._main())

    def stop(self) -> None:
        self._stop_requested.set()
        loop, stopping = self._loop, self._stopping
        if loop is not None and stopping is not None:
            loop.call_soon_threadsafe(stopping.set)

    # -- Bumble (event loop thread) ---------------------------------------------------

    async def _notify(self, packet: bytes) -> None:
        connection = self._connection
        if connection is not None and self._device is not None:
            await self._device.notify_subscriber(connection, self._tx, packet)

    async def _disconnect_now(self) -> None:
        connection = self._connection
        if connection is not None:
            try:
                await connection.disconnect()
            except Exception as exc:
                log.warning("disconnect failed: %s", type(exc).__name__)

    def _written(self, connection, value) -> None:
        with self._lock:
            mtu = getattr(connection, "att_mtu", None)
            if isinstance(mtu, int) and mtu != self._mtu:
                self._mtu = mtu
                log.info("ATT MTU %d", mtu)
        self._on_write(bytes(value))

    def _connected(self, connection) -> None:
        log.info("BLE client connected")
        with self._lock:
            self._connection = connection

        def gone(*_args) -> None:
            log.info("BLE client disconnected")
            with self._lock:
                ours = self._connection is connection
                if ours:
                    self._connection = None
                    self._mtu = _ASSUMED_MTU
            if ours:
                self._on_disconnect()

        connection.on("disconnection", gone)

    async def _main(self) -> None:
        from bumble import hci
        from bumble.device import Device
        from bumble.gatt import Characteristic, CharacteristicValue, Service
        from bumble.transport import open_transport

        os.environ.setdefault("BUMBLE_RTK_FIRMWARE_DIR", str(FIRMWARE_DIR))
        self._loop = asyncio.get_running_loop()
        self._stopping = asyncio.Event()
        if self._stop_requested.is_set():
            return
        mac = self.address_mac or "02:00:00:00:00:00"
        opener = self.open_hci or (lambda: open_transport(self.transport_name))
        async with await opener() as transport:
            device = Device.with_hci(self._local_name, hci.Address(static_random_address(mac)),
                                     transport.source, transport.sink)
            rx = Characteristic(
                RX_UUID,
                Characteristic.Properties.WRITE | Characteristic.Properties.WRITE_WITHOUT_RESPONSE,
                Characteristic.WRITEABLE,
                CharacteristicValue(write=self._written),
            )
            self._tx = Characteristic(TX_UUID, Characteristic.Properties.READ | Characteristic.Properties.NOTIFY,
                                      Characteristic.READABLE, b"")
            device.add_service(Service(SERVICE_UUID, [rx, self._tx]))
            device.on("connection", self._connected)
            self._device = device
            await device.power_on()
            await device.start_advertising(
                auto_restart=True,
                advertising_data=advertising_data(0),
                scan_response_data=scan_response_data(self._local_name),
            )
            log.info("advertising as %s", self._local_name)
            try:
                await self._stopping.wait()
            finally:
                try:
                    await device.stop_advertising()
                except Exception:
                    pass
                await self._disconnect_now()
                self._device = None


def _install_as_upstream_ble_server(transport: str, mac: str) -> None:
    """Make upstream pair() use BumbleBleServer (it imports musegadget.ble_server.BleServer)."""
    BumbleBleServer.transport_name = transport
    BumbleBleServer.address_mac = mac
    module = types.ModuleType("musegadget.ble_server")
    module.BleServer = BumbleBleServer
    sys.modules["musegadget.ble_server"] = module


def cmd_pair(force: bool = False, transport: str = DEFAULT_TRANSPORT) -> int:
    from musegadget import identity, tls
    from musegadget.pair import PairOutcome, pair
    from musegadget.cli import _setup_open

    try:
        import bumble  # noqa: F401
    except ImportError:
        print(NO_BUMBLE, file=sys.stderr)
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
    print("組み合わせが終わりました。次は deploy\\windows\\register-task.ps1 です（docs/windows.md 3-8）。")
    return 0


def check(transport: str = DEFAULT_TRANSPORT) -> int:
    """Open the adapter with Bumble, power it on and report what it is. Changes nothing."""
    try:
        from bumble import hci
        from bumble.device import Device
        from bumble.transport import open_transport
    except ImportError:
        print(NO_BUMBLE, file=sys.stderr)
        return 1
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
            return 0

    try:
        return asyncio.run(main())
    except Exception as exc:
        print(f"USB の Bluetooth を使えませんでした（{transport}）: {type(exc).__name__}: {exc}", file=sys.stderr)
        print("確かめる所: Zadig で WinUSB に替えたか、Realtek なら ble-firmware\\ にファームウェアがあるか"
              "（docs/windows.md 3-6）。", file=sys.stderr)
        return 1
