"""The fixed command table, against a fake front.sh: only the decided commands,
checked parameters, the message on stdin only, front.sh's signals understood."""

from __future__ import annotations

import json
import os
import sys
import time

import pytest

from gadget import commands, platform_parts
from gadget.commands import SPECS, Commands, parse_front
from gadget.settings import Settings


def test_only_the_decided_commands_are_registered(env):
    specs = Commands().specs(node_id="homelink-abcdef", display_name="pc", model_id="home-pc-gadget",
                             model_name="Windows PC gadget", guide="# g")
    assert set(specs) == {"pc.ask", "pc.result", "pc.jobs", "device.health"}
    for forbidden in ("system.run", "file.read", "file.write"):
        assert forbidden not in specs
        assert Commands().run(forbidden, {"command": "whoami"}) == {
            "ok": False, "error": f"unsupported command: {forbidden}"}
    assert env.calls() == []


def test_pc_ask_passes_the_message_on_stdin_unchanged(env):
    message = 'これは "引用" と $HOME と `whoami` と ; rm -rf / と\n-n で始まる行\n改行'
    result = Commands().run("pc.ask", {"message": message, "thread": "side-chat"})
    assert result == {"ok": True, "payload": {"status": "done", "text": f"ANSWER: {message}"}}
    assert env.body() == message
    assert env.calls() == ["side-chat --quick"]


def test_pc_ask_passes_the_id(env):
    result = Commands().run("pc.ask", {"message": "LONG work", "id": "20261128-1530-01"})
    assert result == {"ok": True, "payload": {
        "status": "running", "text": "調べています。少し待ってください。", "job": "20261128-1530-01",
        "thread": "main", "next": "Send 'text' to the owner now (if any), then call pc.result with this job."}}
    assert env.calls() == ["main --quick --id 20261128-1530-01"]


@pytest.mark.parametrize("params, problem", [
    ({}, "message is required"),
    ({"message": "   "}, "message is required"),
    ({"message": 5}, "message is required"),
    ({"message": "x" * 8001}, "message is over 8000 characters"),
    ({"message": "hi", "thread": "a b"}, "thread must be"),
    ({"message": "hi", "thread": "x; whoami"}, "thread must be"),
    ({"message": "hi", "thread": "--result"}, "thread must be"),     # front.sh's rule: no leading -
    ({"message": "hi", "thread": "x" * 65}, "thread must be"),
    ({"message": "hi", "id": "../x"}, "id must be"),
    ({"message": "hi", "id": "-n"}, "id must be"),
    ({"message": "hi", "id": 5}, "id must be"),
    ({"message": "hi", "command": "whoami"}, "unknown parameter: command"),
    ({"message": "hi", "note": "x"}, "unknown parameter: note"),
])
def test_pc_ask_checks_its_parameters(env, params, problem):
    result = Commands().run("pc.ask", params)
    assert result["ok"] is False and result["error"].startswith(problem)
    assert env.calls() == []


def test_pc_ask_reports_front_desk_errors_as_text(env):
    result = Commands().run("pc.ask", {"message": "WRONG"})
    assert result == {"ok": True, "payload": {"status": "error", "text": "うまく受け付けられませんでした。理由"}}


def test_pc_ask_reports_a_crashing_front_desk(env):
    result = Commands().run("pc.ask", {"message": "CRASH now"})
    assert result == {"ok": False, "error": "the front desk exited with 7: boom on purpose"}


def test_pc_ask_timeout_ends_the_whole_process_tree(env, monkeypatch):
    monkeypatch.setattr(commands, "ASK_TIMEOUT_S", 2)
    started = time.monotonic()
    result = Commands().run("pc.ask", {"message": "SLOW please"})
    assert result["ok"] is False and result["error"].startswith("the front desk did not answer within 2 s (pc.ask)")
    assert time.monotonic() - started < 25


def test_missing_front_sh_is_explained(env, monkeypatch):
    monkeypatch.setenv("MUSEGADGET_FRONT_SH", str(env.tmp / "nowhere" / "front.sh"))
    result = Commands().run("pc.ask", {"message": "hi"})
    assert result["ok"] is True and result["payload"]["status"] == "error"
    assert "front.sh が見つかりません" in result["payload"]["text"] and "3-4" in result["payload"]["text"]
    monkeypatch.setenv("MUSEGADGET_FRONT_SH", str(env.front))
    monkeypatch.setenv("MUSEGADGET_BASH", str(env.tmp / "no-bash.exe"))
    result = Commands().run("pc.result", {"job": "x1"})
    assert result["payload"]["status"] == "error" and "bash が見つかりません" in result["payload"]["text"]


@pytest.mark.parametrize("raw, expected", [
    (b"hello\nworld\n", ("done", None, "hello\nworld", False)),
    (b"@@JOB: t-1\n\xe8\xaa\xbf\xe3\x81\xb9\xe3\x81\xa6\n", ("running", "t-1", "調べて", False)),
    (b"@@JOB: t-1\n", ("running", "t-1", "", False)),
    (b"@@FAILED: t-1\nreason\n", ("failed", "t-1", "reason", False)),
    (b"@@NOJOB: zz\nnot found\n", ("nojob", "zz", "not found", False)),
    (b"@@ERROR\nwhy\n", ("error", None, "why", False)),
    (b"line1\n @@JOB: fake\n @@FAILED: x\n", ("done", None, "line1\n @@JOB: fake\n @@FAILED: x", False)),
    (b"a\r\nb\r\n", ("done", None, "a\nb", False)),
])
def test_parse_front(raw, expected):
    assert parse_front(raw) == expected


def test_parse_front_cuts_long_answers():
    status, job, text, cut = parse_front("長".encode() * 60000)
    assert (status, cut) == ("done", True) and len(json.dumps(text)) - 2 <= commands.MAX_OUTPUT_BYTES


@pytest.mark.parametrize("params, problem", [
    ({}, "job must be"),
    ({"job": "../../x"}, "job must be"),
    ({"job": "123 & whoami"}, "job must be"),
    ({"job": "-x"}, "job must be"),
    ({"job": "j1", "wait_s": 0}, "wait_s must be"),
    ({"job": "j1", "wait_s": 541}, "wait_s must be"),
    ({"job": "j1", "wait_s": True}, "wait_s must be"),
    ({"job": "j1", "wait_s": "5"}, "wait_s must be"),
    ({"job": "j1", "thread": "a/b"}, "thread must be"),
    ({"job": "j1", "extra": 1}, "unknown parameter: extra"),
])
def test_pc_result_checks_its_parameters(env, params, problem):
    result = Commands().run("pc.result", params)
    assert result["ok"] is False and result["error"].startswith(problem)
    assert env.calls() == []


def test_pc_result_finds_the_thread_and_waits_for_the_state(env):
    d = env.job("side-1", "j1", "running")
    env.alive()
    started = time.monotonic()
    first = Commands().run("pc.result", {"job": "j1", "wait_s": 1})
    assert time.monotonic() - started < 15
    assert first["ok"] is True
    p = first["payload"]
    assert (p["done"], p["status"], p["job"], p["state"]) == (False, "running", "j1", "running")
    assert env.calls() == ["side-1 --result j1"]
    (d / "state").write_text("done\n", encoding="utf-8")
    second = Commands().run("pc.result", {"job": "j1", "wait_s": 30})
    assert second == {"ok": True, "payload": {"status": "done", "text": "答え: j1", "job": "j1", "done": True}}


def test_pc_result_returns_as_soon_as_the_job_finishes(env):
    import threading

    d = env.job("main", "j2", "running")
    env.alive()

    def finish():
        time.sleep(2)
        env.alive()
        (d / "state").write_text("failed:時間切れ（600 秒）\n", encoding="utf-8")

    threading.Thread(target=finish).start()
    started = time.monotonic()
    result = Commands().run("pc.result", {"job": "j2", "wait_s": 60})
    assert time.monotonic() - started < 20
    assert result["payload"]["status"] == "failed" and result["payload"]["done"] is True
    assert "時間切れ" in result["payload"]["text"]


def test_pc_result_does_not_wait_when_the_worker_stopped(env):
    env.job("main", "j3", "queued")
    env.alive(False)
    started = time.monotonic()
    result = Commands().run("pc.result", {"job": "j3", "wait_s": 60})
    assert time.monotonic() - started < 15
    assert result["ok"] is True        # front.sh itself decides what to tell the owner


def test_pc_result_unknown_job(env):
    result = Commands().run("pc.result", {"job": "nosuch", "wait_s": 5})
    assert result["payload"]["status"] == "nojob" and result["payload"]["done"] is True
    assert env.calls() == ["main --result nosuch"]


def test_pc_jobs_lists_front_sh_jobs_read_only(env):
    now = time.time()
    env.job("main", "a1", "running")
    env.job("main", "a2", "queued")
    env.job("side", "b1", "done")
    env.job("side", "b2", "failed:Claude Code がエラーで終わった（終了コード 3）")
    old = env.job("side", "b3", "done")
    os.utime(old / "state", (now - 2 * 86400, now - 2 * 86400))
    (env.jobs / "main" / ".req.abc123").write_text("temp", encoding="utf-8")
    (env.jobs / "-bad").mkdir()
    (env.jobs / "main" / "a1" / "req").touch()
    os.utime(env.jobs / "main" / "a1" / "req", (now - 600, now - 600))
    env.alive()
    before = {p: p.stat().st_mtime for p in env.tmp.rglob("*")}
    result = Commands().run("pc.jobs", {})
    assert result["ok"] is True
    out = result["payload"]
    assert out["worker"] == "running"
    active = {j["job"]: j for j in out["jobs"]}
    assert set(active) == {"a1", "a2"}
    assert active["a1"]["state"] == "running" and active["a1"]["minutes"] == 10
    assert active["a2"]["state"] == "queued" and active["a2"]["thread"] == "main"
    finished = {j["job"]: j for j in out["finished"]}
    assert set(finished) == {"b1", "b2"}
    assert finished["b2"]["state"] == "failed" and "終了コード 3" in finished["b2"]["reason"]
    text = json.dumps(result, ensure_ascii=False)
    assert "secret" not in text
    assert {p: p.stat().st_mtime for p in env.tmp.rglob("*")} == before
    assert Commands().run("pc.jobs", {"x": 1})["ok"] is False
    env.alive(False)
    assert Commands().run("pc.jobs", {})["payload"]["worker"] == "stopped"


def test_pc_jobs_without_a_jobs_folder(env):
    assert Commands().run("pc.jobs", {}) == {"ok": True, "payload": {"worker": "stopped", "jobs": [], "finished": []}}


def test_device_health_reads_windows_status(env):
    result = Commands().run("device.health", {})
    payload = result["payload"]
    assert payload["platform"] == "windows"
    assert payload["uptime_s"] > 0 and payload["memory_mb"]["total"] > 0 and payload["disk_gb"]["total"] > 0
    assert Commands().run("device.health", {"x": 1})["ok"] is False


def test_specs_fit_upstream_rules():
    from musegadget.link_client import DeviceDescription
    from gadget.win_service import MODEL_ID, MODEL_NAME, default_guide

    device = DeviceDescription("homelink-abcdef", "pc", "0.1.0", dict(SPECS), MODEL_ID, MODEL_NAME, default_guide())
    params = device.register_params()
    assert params["device_family"] == "gadget" and params["model_id"] == "home-pc-gadget"
    assert set(params["commands_v2"]) == {"pc.ask", "pc.result", "pc.jobs", "device.health", "device.guide"}


def test_settings_env_then_config_then_default(env, monkeypatch):
    from musegadget import config

    s = Settings()
    assert (s.front, s.front_from) == (env.front, "environment MUSEGADGET_FRONT_SH")
    assert s.jobs == env.frontdesk / "jobs" and s.alive == env.frontdesk / "serve.alive"
    monkeypatch.delenv("MUSEGADGET_FRONT_SH")
    monkeypatch.delenv("MUSEGADGET_BASH")
    config.save_json("config.json", {"front_sh": r"D:\desk\front.sh"})
    s = Settings()
    assert str(s.front) == r"D:\desk\front.sh" and s.front_from == "config.json front_sh"
    assert s.bash.name == "bash.exe" and s.bash.parent.name == "bin" and s.bash_from == "default"
    config.delete_json("config.json")
    s = Settings()
    assert s.front == __import__("pathlib").Path.home() / "frontdesk" / "front.sh"


def test_front_sh_does_not_get_the_tokens(env, monkeypatch):
    monkeypatch.setenv("MUSEGADGET_SDK_TOKEN", "mgst_" + "A" * 43)
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "x")
    env_out = commands.child_env()
    assert not any(k.upper().startswith("MUSEGADGET_") for k in env_out)
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in env_out


def test_a_program_that_detaches_on_purpose_survives_the_call(env):
    marker = env.tmp / "worker-done.txt"
    child = f"import time; time.sleep(3); open(r'{marker}', 'w').write('ok')"
    parent = ("import subprocess, sys; "
              f"subprocess.Popen([sys.executable, '-c', {child!r}], creationflags=0x8 | 0x200 | 0x01000000, "
              "stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)")
    out, err, code, timed_out = platform_parts.run_fixed([sys.executable, "-c", parent], b"", 30,
                                                         dict(os.environ), 1024)
    assert (code, timed_out) == (0, False), err
    time.sleep(6)
    assert marker.read_text() == "ok"
