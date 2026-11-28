"""The macOS service, command line and Bluetooth checks, on any OS (no Mac, no Muse, no adapter)."""

from __future__ import annotations

import os
import stat
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from musegadget import config, identity, tls

from gadget import mac_ble, mac_cli, mac_service, mac_tls, win_ble
from gadget.commands import SPECS

POSIX = hasattr(os, "getuid")


def _service():
    return mac_service.MacService(identity=identity.load_or_create(), executor=mac_service.MacCommands(),
                                  sdk_token=None, display_name="mac-test")


def test_mac_service_registers_only_the_decided_commands(env):
    device = _service().describe()
    assert set(device.commands) == set(SPECS) == {"pc.ask", "pc.result", "pc.jobs", "device.health"}
    assert device.model_id == "home-pc-gadget" and device.model_name == "Mac gadget"
    assert device.guide and "pc.ask" in device.guide


def test_mac_service_refuses_upstream_commands(env):
    service = _service()
    assert service.run_command("system.run", {"argv": ["id"]}) == {"ok": False, "error": "unsupported command: system.run"}
    assert service.run_command("file.read", {"path": "/etc/passwd"})["ok"] is False


def test_mac_commands_point_at_the_mac_guide(env, tmp_path, monkeypatch):
    monkeypatch.setenv("MUSEGADGET_FRONT_SH", str(tmp_path / "nowhere" / "front.sh"))
    text = mac_service.MacCommands().run("pc.ask", {"message": "hi"})["payload"]["text"]
    assert "docs/macos.md" in text and "Windows" not in text
    monkeypatch.setenv("MUSEGADGET_FRONT_SH", str(env.front))
    monkeypatch.setenv("MUSEGADGET_BASH", str(tmp_path / "no-bash"))
    text = mac_service.MacCommands().run("pc.ask", {"message": "hi"})["payload"]["text"]
    assert "bash" in text and "Git for Windows" not in text


def test_texts_for_muse_hide_the_account_folder(env, monkeypatch):
    monkeypatch.setenv("MUSEGADGET_FRONT_SH", str(Path.home() / "nowhere-xyz" / "front.sh"))
    text = mac_service.MacCommands().run("pc.ask", {"message": "hi"})["payload"]["text"]
    assert "~/nowhere-xyz/front.sh" in text and str(Path.home()) not in text


def test_the_mac_name_is_sent_only_when_the_owner_says_so(env):
    import socket

    assert mac_service.display_name() == "Mac"
    config.save_json("config.json", {"show_pc_name": True})
    assert mac_service.display_name() == socket.gethostname()
    config.save_json("config.json", {"show_pc_name": "yes"})
    assert mac_service.display_name() == "Mac"


def test_mac_commands_run_front_sh_like_the_shared_ones(env):
    result = mac_service.MacCommands().run("pc.ask", {"message": 'a "b" $HOME `c`'})
    assert result["payload"] == {"status": "done", "text": 'ANSWER: a "b" $HOME `c`'}


def test_socket_lives_in_the_state_folder(env, monkeypatch):
    monkeypatch.delenv(config.SOCKET_ENV, raising=False)
    assert mac_service.socket_path() == env.state / "musegadget.sock"
    monkeypatch.setenv(config.SOCKET_ENV, "/tmp/other.sock")
    assert mac_service.socket_path() == Path("/tmp/other.sock")


class FakePath:
    def __init__(self, mode: int, uid: int | None = None) -> None:
        self.mode, self.uid = mode, uid

    def stat(self):
        uid = self.uid if self.uid is not None else (os.getuid() if POSIX else 0)
        return SimpleNamespace(st_mode=self.mode, st_uid=uid)

    lstat = stat

    def __str__(self) -> str:
        return "/Users/taro/.musegadget"


def test_state_folder_must_be_owner_only():
    assert mac_service.state_dir_problem(FakePath(stat.S_IFDIR | 0o700)) is None
    assert "700" in mac_service.state_dir_problem(FakePath(stat.S_IFDIR | 0o755))
    assert "not a folder" in mac_service.state_dir_problem(FakePath(stat.S_IFREG | 0o600))
    assert mac_cli.mode_problem(FakePath(stat.S_IFREG | 0o600), 0o600) is None
    assert "600" in mac_cli.mode_problem(FakePath(stat.S_IFREG | 0o644), 0o600)
    assert "リンク" in mac_cli.mode_problem(FakePath(stat.S_IFLNK | 0o777), 0o600)
    if POSIX:
        assert "another account" in mac_service.state_dir_problem(FakePath(stat.S_IFDIR | 0o700, uid=os.getuid() + 1))


@pytest.mark.skipif(not POSIX, reason="needs fcntl")
def test_a_second_run_exits(env):                       # pragma: no cover - runs on macOS/Linux
    with mac_service.SingleInstance():
        with pytest.raises(SystemExit):
            with mac_service.SingleInstance():
                pass


def test_run_service_refuses_a_too_long_socket_path(env, monkeypatch):
    monkeypatch.setenv(config.SOCKET_ENV, "/x" * 60)
    monkeypatch.setattr(mac_service.mac_patch, "apply", lambda: None)
    monkeypatch.setattr(mac_service, "state_dir_problem", lambda path: None)
    with pytest.raises(SystemExit, match="長すぎます"):
        mac_service.run_service(identity.load_or_create(), None)


def test_send_without_a_running_service(env, capsys, monkeypatch):
    from gadget import cli

    monkeypatch.delenv(config.SOCKET_ENV, raising=False)
    monkeypatch.setattr(cli, "_local", cli._local)                   # restored after the test
    monkeypatch.setattr(cli, "send_request", cli.send_request)
    if hasattr(cli, "_service_running"):
        monkeypatch.setattr(cli, "_service_running", cli._service_running)
    assert mac_cli.local() is None
    mac_cli._use_socket()
    assert cli._local is mac_cli.local and cli.send_request is mac_cli.send_request
    assert cli.cmd_send(SimpleNamespace(message=["hi"], session_id=None, image=None, wait=None)) == 1
    assert "常駐につながりません" in capsys.readouterr().err
    assert cli.cmd_info(SimpleNamespace()) == 0
    assert "動いていない" in capsys.readouterr().out


def test_doctor_reads_and_reports(env, monkeypatch, tmp_path, capsys):
    from test_mac_parts import _ca_pem

    bundle = tmp_path / "cert.pem"
    bundle.write_bytes(_ca_pem("Doctor Root"))
    monkeypatch.setenv("SSL_CERT_FILE", str(bundle))
    monkeypatch.setattr(tls, "check_trust_store", mac_tls.check_trust_store)
    monkeypatch.setattr(tls, "client_context", mac_tls.client_context)
    mac_tls.reset_for_tests()
    before = sorted(p.name for p in env.state.iterdir())
    code = mac_cli.cmd_doctor(SimpleNamespace(net=False))
    out = capsys.readouterr().out
    mac_tls.reset_for_tests()
    assert "[OK] 証明書の束:" in out and "SSL_CERT_FILE" in out
    assert "[OK] front.sh:" in out and "常駐（run）: 動いていない" in out
    assert "front.sh が使う timeout" in out and "front.sh が使う sha256sum" in out
    assert code in (0, 1)
    assert sorted(p.name for p in env.state.iterdir()) == before          # read-only


# -- Bluetooth -----------------------------------------------------------------------

def test_the_gatt_server_is_shared_not_copied():
    assert mac_ble.BumbleBleServer is win_ble.BumbleBleServer
    assert mac_ble.DEFAULT_TRANSPORT == "usb:0"


def _nvram(stdout: str, code: int = 0):
    calls = []

    def run(argv, **kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, code, stdout=stdout, stderr="")

    return run, calls


def test_nvram_is_only_read():
    run, calls = _nvram("bluetoothHostControllerSwitchBehavior\tnever\n")
    assert mac_ble.switch_behavior(run) == "never"
    assert calls == [["/usr/sbin/nvram", "bluetoothHostControllerSwitchBehavior"]]     # no "=": never writes
    assert mac_ble.switch_behavior(_nvram("", code=1)[0]) is None       # not set
    assert mac_ble.switch_behavior(_nvram("bluetoothHostControllerSwitchBehavior\tdefault\n")[0]) == "default"


def test_pair_stops_before_bluetooth_until_nvram_says_never(env, monkeypatch, capsys):
    monkeypatch.setattr(mac_ble.mac_patch, "apply", lambda: None)
    monkeypatch.setattr(mac_ble, "switch_behavior", lambda: None)
    opened = []
    monkeypatch.setattr(mac_ble, "_install_as_upstream_ble_server", lambda *a: opened.append(a))
    assert mac_ble.cmd_pair() == 1
    assert opened == []
    assert "sudo nvram bluetoothHostControllerSwitchBehavior=never" in capsys.readouterr().err


def test_ble_check_reports_nvram_and_a_missing_adapter(monkeypatch, capsys):
    import bumble.transport

    async def no_adapter(name):                     # no USB device is enumerated or opened
        raise OSError("no such device (test)")

    monkeypatch.setattr(bumble.transport, "open_transport", no_adapter)
    monkeypatch.setattr(mac_ble.mac_patch, "apply", lambda: None)
    monkeypatch.setattr(mac_ble, "switch_behavior", lambda: "never")
    assert mac_ble.check("usb:ffff:fffe") == 1
    captured = capsys.readouterr()
    assert "bluetoothHostControllerSwitchBehavior: never" in captured.out
    assert "使えませんでした（usb:ffff:fffe）" in captured.err and "docs/macos.md" in captured.err
