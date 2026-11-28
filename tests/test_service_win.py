# Pipe and FakeVm are copied from the upstream tests
# (linux/tests/test_link_client.py, Copyright (c) Meta Platforms, Inc. and
# affiliates, Apache License 2.0). MODIFIED by the muse-gadget-guide
# contributors: used against this repository's Windows service.
"""The Windows service against a fake Muse VM: no network, no Muse.

Covers: link.register carries only the decided commands; invokes run them
and system.run is refused; the local 127.0.0.1 port needs the token and
forwards to /chat/stream; --wait gets Muse's answer.
"""

from __future__ import annotations

import asyncio
import functools
import json
import threading
import time

import pytest

from musegadget import config, identity, muse_api
from musegadget import service as service_module
from musegadget.link_client import LinkSession, MessageDecoder, encode_message
from musegadget.noise import (
    ApplicationResponse, BodyChunk, NoiseFrameDecoder, NoiseXXResponder, ServiceFrame, encode_noise_frames,
)
from musegadget.noise.envelope import decode_service_frame, decode_service_request
from musegadget.noise.transport import encode_response_envelope

from gadget import cli
from gadget.commands import Commands
from gadget.win_service import WinService


class Pipe:
    def __init__(self, inbox: asyncio.Queue, outbox: asyncio.Queue) -> None:
        self._inbox, self._outbox = inbox, outbox

    async def send(self, data) -> None:
        await self._outbox.put(data)

    async def recv(self):
        data = await self._inbox.get()
        if data is None:
            raise ConnectionError("closed")
        return data

    async def close(self) -> None:
        await self._outbox.put(None)


class FakeVm:
    def __init__(self, ws: Pipe) -> None:
        self.ws = ws
        self.decoder = NoiseFrameDecoder()
        self.messages = MessageDecoder()
        self.stream_id = 0

    async def handshake(self) -> None:
        responder = NoiseXXResponder()
        responder.initialize()
        await self.ws.send(responder.read_message1_and_write_message2(await self.ws.recv()))
        responder.read_message3(await self.ws.recv())
        self.send_cipher, self.recv_cipher = responder.split()

    async def next_frame(self) -> ServiceFrame:
        while True:
            plain = self.recv_cipher.decrypt_with_ad(b"", await self.ws.recv())
            assembled = self.decoder.decode(plain)
            if assembled is None:
                continue
            frame = decode_service_frame(decode_service_request(assembled).payload)
            if frame.kind == "request" and frame.value.path == "/api/gadget/me":
                body = json.dumps({"ok": True, "result": {"api_version": 1, "muse_name": "Muse"}}).encode()
                await self.send_frame(ServiceFrame.response(
                    frame.stream_id, ApplicationResponse(status=200, body=body, end_body=True)))
                continue
            return frame

    async def next_message(self) -> dict:
        while True:
            frame = await self.next_frame()
            assert frame.kind == "body_chunk", frame
            messages = self.messages.feed(frame.value.data)
            if messages:
                return messages[0]

    async def send_frame(self, frame: ServiceFrame) -> None:
        for chunk in encode_noise_frames(encode_response_envelope(frame)):
            await self.ws.send(self.send_cipher.encrypt_with_ad(b"", chunk))

    async def accept_control_stream(self) -> None:
        request = await self.next_frame()
        assert (request.value.verb, request.value.path) == ("POST", "/api/gadget/control")
        self.stream_id = request.stream_id
        await self.send_frame(ServiceFrame.response(self.stream_id, ApplicationResponse(status=200, end_body=False)))

    async def send_message(self, message: dict) -> None:
        await self.send_frame(ServiceFrame.body_chunk(self.stream_id, BodyChunk(data=encode_message(message))))

    async def answer(self, request: ServiceFrame, body: dict) -> None:
        await self.send_frame(ServiceFrame.response(request.stream_id, ApplicationResponse(
            status=200, body=json.dumps(body).encode(), end_body=True)))


PAIRING = {"access_token": "test-access", "refresh_token": "test-refresh", "token_type": "device",
           "username": "", "api_url": "", "api_url_v2": "", "noise_host": "",
           "access_token_saved_at": int(time.time()), "node_id": "homelink-abcdef"}


@pytest.fixture
def connected(env, monkeypatch):
    """A WinService connected to a FakeVm; yields (service, vm, connects)."""
    config.save_json(config.PAIRING_FILE, PAIRING)
    connects = []
    to_device, to_vm = asyncio.Queue(), asyncio.Queue()
    device_ws, vm_ws = Pipe(to_device, to_vm), Pipe(to_vm, to_device)

    async def connect(url, headers):
        connects.append((url, headers))
        return device_ws

    monkeypatch.setattr(service_module, "LinkSession", functools.partial(LinkSession, connect=connect))
    vms = [{"vm_url": "wss://x", "vm_auth_token": "test-vm", "vm_name": "vm", "vm_id": "vm-1", "is_default": True}]
    monkeypatch.setattr(muse_api, "fetch_vms_with_status", lambda token, root: (vms, 200))
    monkeypatch.setattr(muse_api, "refresh_device_token", lambda *a: pytest.fail("no refresh expected"))
    return env, FakeVm(vm_ws), connects


def run_bounded(coro, seconds=60):
    async def bounded():
        return await asyncio.wait_for(coro, seconds)
    return asyncio.run(bounded())


async def start(env):
    service = WinService(identity=identity.load_or_create(), executor=Commands(), display_name="testpc")
    server = await service.serve_local()
    task = asyncio.ensure_future(service.run())
    return service, server, task


async def stop(service, server, task):
    service.stop()
    await asyncio.wait_for(task, 10)
    server.close()


def local_send(request: dict, auth: str | None = "ok", timeout=30) -> dict:
    """What `musegadget-win send` does, with the token or a wrong one."""
    import socket

    local = config.load_json("local.json")
    body = dict(request)
    if auth == "ok":
        body["auth"] = local["token"]
    elif auth is not None:
        body["auth"] = auth
    with socket.create_connection(("127.0.0.1", local["port"]), timeout=timeout) as sock:
        sock.sendall(json.dumps(body).encode() + b"\n")
        return json.loads(sock.makefile("rb").readline())


async def in_thread(fn, *args, **kwargs):
    return await asyncio.get_running_loop().run_in_executor(None, functools.partial(fn, *args, **kwargs))


def test_register_and_invoke_only_the_decided_commands(connected):
    env, vm, connects = connected

    async def scenario():
        service, server, task = await start(env)
        await vm.handshake()
        await vm.accept_control_stream()
        register = await vm.next_message()
        params = register["params"]
        assert register["method"] == "link.register"
        assert set(params["commands_v2"]) == {"pc.ask", "pc.result", "pc.jobs", "device.health", "device.guide"}
        assert (params["model_id"], params["device_family"]) == ("home-pc-gadget", "gadget")
        assert params["node_id"] == "homelink-abcdef"
        await vm.send_message({"type": "res", "id": register["id"], "ok": True})

        await vm.send_message({"method": "link.invoke", "id": "i1", "command": "pc.ask",
                               "params": {"message": "LONG work", "thread": "gadget"}})
        result = await vm.next_message()
        assert result["id"] == "i1" and result["ok"] is True
        assert result["payload"]["job"] == "h0123" and result["payload"]["status"] == "running"

        await vm.send_message({"method": "link.invoke", "id": "i2", "command": "system.run",
                               "params": {"command": "whoami"}})
        assert await vm.next_message() == {"method": "link.result", "id": "i2", "ok": False,
                                           "error": "unsupported command: system.run"}

        await vm.send_message({"method": "link.invoke", "id": "i3", "command": "device.guide", "params": {}})
        guide = await vm.next_message()
        assert guide["payload"]["format"] == "markdown" and "pc.ask" in guide["payload"]["guide"]
        await stop(service, server, task)

    run_bounded(scenario())
    url, headers = connects[0]
    assert url == "wss://hatch.metaaivm.com/v1/noise?vm_id=vm-1"
    assert headers == {"Authorization": "Bearer test-vm"}
    assert env.calls() == ["gadget --quick"]


def test_local_port_needs_the_token_and_forwards_to_the_chat(connected):
    env, vm, _ = connected

    async def scenario():
        service, server, task = await start(env)
        await vm.handshake()
        await vm.accept_control_stream()
        register = await vm.next_message()
        await vm.send_message({"type": "res", "id": register["id"], "ok": True})
        while service._current is None or service._current.registered_at is None:
            await asyncio.sleep(0.05)

        assert await in_thread(local_send, {"message": "hi"}, auth=None) == {"ok": False, "error": "not allowed"}
        assert await in_thread(local_send, {"message": "hi"}, auth="0" * 64) == {"ok": False, "error": "not allowed"}

        reply = asyncio.ensure_future(in_thread(local_send, {"message": "ガレージが開いたまま", "session_id": "side-1"}))
        request = await vm.next_frame()
        assert (request.value.verb, request.value.path) == ("POST", "/chat/stream")
        assert json.loads(request.value.body) == {"message": "ガレージが開いたまま", "output_modality": "text",
                                                  "device_id": "homelink-abcdef", "session_id": "side-1"}
        await vm.answer(request, {"message_id": "u1", "session_id": "side-1"})
        assert (await reply)["ok"] is True
        await stop(service, server, task)

    run_bounded(scenario())


def test_send_with_wait_returns_muses_answer_through_the_port(env):
    from test_upstream_events import ANSWER_SIDE, ChatSession

    async def scenario():
        service = WinService(identity=identity.load_or_create(), executor=Commands())
        server = await service.serve_local()
        session = ChatSession(session="side-2")
        service._current = session
        session.answer(ANSWER_SIDE)
        reply = await in_thread(local_send, {"message": "2 + 2 は？", "session_id": "side-2", "wait": 5})
        server.close()
        return reply, session.log

    reply, log = run_bounded(scenario())
    assert reply["reply"] == "Four."
    assert log[0] == ("subscribe", "side-2") and log[1][:3] == ("send", "2 + 2 は？", "side-2")


def test_cli_send_exit_codes(env, monkeypatch, capsys):
    monkeypatch.setattr(cli, "send_request", lambda request, timeout: {"ok": True, "reply": None, "detail": "x"})
    assert cli.main(["send", "--wait", "5", "hello"]) == 3
    monkeypatch.setattr(cli, "send_request", lambda request, timeout: {"ok": True, "reply": "やあ"})
    assert cli.main(["send", "--wait", "5", "hello"]) == 0
    assert "やあ" in capsys.readouterr().out
    monkeypatch.setattr(cli, "send_request", lambda request, timeout: (_ for _ in ()).throw(OSError("down")))
    assert cli.main(["send", "hello"]) == 1
