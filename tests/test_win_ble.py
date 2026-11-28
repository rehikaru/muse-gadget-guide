"""Bluetooth pairing transport on Bumble, with Bumble's in-process virtual controllers.

No adapter and no phone: a virtual "phone" (central) on the same virtual link
scans, connects, subscribes to TX and asks for device_info, which upstream's
SetupController answers through BumbleBleServer.
"""

from __future__ import annotations

import asyncio
import json
import uuid

import pytest

bumble = pytest.importorskip("bumble")

from bumble import hci  # noqa: E402
from bumble.controller import Controller  # noqa: E402
from bumble.core import UUID  # noqa: E402
from bumble.device import Device, Peer  # noqa: E402
from bumble.host import Host  # noqa: E402
from bumble.link import LocalLink  # noqa: E402
from bumble.transport.common import AsyncPipeSink  # noqa: E402

from musegadget import __version__, identity  # noqa: E402
from musegadget.ble_framing import ChunkAssembler  # noqa: E402
from musegadget.ble_setup import SetupController  # noqa: E402
from musegadget.pairing import PairingSession  # noqa: E402

from gadget import win_ble  # noqa: E402


class _Hci:
    def __init__(self, controller) -> None:
        self.source = controller
        self.sink = AsyncPipeSink(controller)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class OfflineNetwork:
    @staticmethod
    def is_online() -> bool:
        return False

    @staticmethod
    def current_connection_entry() -> dict:
        return {"ssid": "Use current connection", "rssi": -40, "secure": False}


def test_advertisement_matches_the_linux_client():
    data = win_ble.advertising_data(0)
    assert data[:3] == bytes([2, 0x01, 0x06])
    assert data[3:5] == bytes([17, 0x07]) and data[5:21] == uuid.UUID(win_ble.SERVICE_UUID).bytes[::-1]
    assert data[21:] == bytes([4, 0xFF, 0xFF, 0xFF, 0x00])
    assert win_ble.scan_response_data("MuseGadgetABCDEF") == bytes([17, 0x09]) + b"MuseGadgetABCDEF"
    assert win_ble.static_random_address("02:11:22:33:44:55") == "C2:11:22:33:44:55"


def test_phone_finds_the_pc_and_reads_device_info(env):
    async def scenario():
        link = LocalLink()
        ident = identity.load_or_create()
        pairing = PairingSession(node_id=ident.setup_node_id, device_id=ident.device_id, mac=ident.mac,
                                 firmware_version=__version__, sdk_token=None)
        controller_box = {}
        server = win_ble.BumbleBleServer(
            ident.ble_name,
            on_write=lambda packet: controller_box["c"].on_write(packet),
            on_disconnect=lambda: controller_box["c"].on_disconnect(),
        )
        server.address_mac = ident.mac

        async def open_peripheral():
            return _Hci(Controller("pc", link=link))

        server.open_hci = open_peripheral
        setup = SetupController(pairing=pairing, identity=ident, version=__version__, transport=server,
                                network=OfflineNetwork(), provision=lambda *a: None)
        controller_box["c"] = setup
        setup.start()
        serving = asyncio.ensure_future(server._main())

        phone_ctrl = Controller("phone", link=link)
        phone = Device(name="phone", address=hci.Address("C3:00:00:00:00:99"),
                       host=Host(phone_ctrl, AsyncPipeSink(phone_ctrl)))
        await phone.power_on()
        seen = asyncio.get_running_loop().create_future()

        def on_advertisement(adv):
            if not seen.done():
                seen.set_result(adv)

        phone.on("advertisement", on_advertisement)
        await phone.start_scanning()
        adv = await asyncio.wait_for(seen, 10)
        await phone.stop_scanning()
        address = adv.address
        assert str(address).startswith(win_ble.static_random_address(ident.mac)[:17])

        connection = await phone.connect(address)
        peer = Peer(connection)
        await peer.request_mtu(185)     # the Muse app negotiates a large MTU (upstream ble_server.py)
        await peer.discover_services()
        await peer.discover_characteristics()
        tx = peer.get_characteristics_by_uuid(UUID(win_ble.TX_UUID))[0]
        rx = peer.get_characteristics_by_uuid(UUID(win_ble.RX_UUID))[0]
        assembler = ChunkAssembler()
        got = asyncio.get_running_loop().create_future()

        def on_notify(value):
            message = assembler.feed(bytes(value))
            if message is not None and not got.done():
                got.set_result(json.loads(message))

        await peer.subscribe(tx, on_notify)
        await peer.write_value(rx, b'{"action":"get_device_info"}', with_response=True)
        info = await asyncio.wait_for(got, 10)

        # A sensitive command in plaintext is refused, as upstream does.
        got2 = asyncio.get_running_loop().create_future()
        assembler2 = ChunkAssembler()
        await peer.unsubscribe(tx)
        await peer.subscribe(tx, lambda v: (m := assembler2.feed(bytes(v))) is not None
                             and not got2.done() and got2.set_result(m))
        await peer.write_value(rx, b'{"action":"provision_v2"}', with_response=True)
        refused = await asyncio.wait_for(got2, 10)

        await connection.disconnect()
        server.stop()
        await asyncio.wait_for(serving, 10)
        setup.stop()
        return adv, info, refused

    adv, info, refused = asyncio.run(asyncio.wait_for(scenario(), 60))
    assert info["type"] == "device_info"
    assert info["node_id"] == identity.load_or_create().setup_node_id
    assert info["network_ready"] is False
    assert refused == b"error_encryption_required"
