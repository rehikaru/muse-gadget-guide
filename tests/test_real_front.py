"""pc.ask / pc.result / pc.jobs against the REAL frontdesk/front.sh and its worker
(front.sh --serve), with tests/stub/claude in place of Claude Code. No Muse,
no Bluetooth, no network, no real Claude Code."""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from conftest import BASH, ROOT
from gadget.commands import Commands


def _lf_copy(src: Path, dst: Path) -> None:
    data = src.read_bytes().replace(b"\r\n", b"\n")
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    dst.write_bytes(data)


@pytest.fixture(scope="module")
def real_front(tmp_path_factory):
    home = tmp_path_factory.mktemp("home") / "home with space"
    desk, work, stub = home / "frontdesk", home / "work", home / "stubbin"
    for d in (desk, work, stub):
        d.mkdir(parents=True)
    _lf_copy(ROOT / "frontdesk" / "front.sh", desk / "front.sh")
    _lf_copy(ROOT / "tests" / "stub" / "claude", stub / "claude")
    log = home / "stub.log"
    log.write_text("", encoding="utf-8")
    worker_env = dict(os.environ, FRONT_CLAUDE=(stub / "claude").as_posix(), STUB_LOG=log.as_posix(),
                      FRONT_STARTUP_DIR=home.as_posix())
    worker = subprocess.Popen([str(BASH), (desk / "front.sh").as_posix(), "--serve"], env=worker_env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              creationflags=0x00000200 | 0x08000000)
    alive = desk / "serve.alive"
    for _ in range(100):
        if alive.exists():
            break
        time.sleep(0.2)
    assert alive.exists(), "front.sh --serve did not start"
    box = type("Front", (), {"home": home, "desk": desk, "log": log, "worker": worker})
    try:
        yield box
    finally:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(worker.pid)], capture_output=True)
        worker.wait(10)
        shutil.rmtree(home.parent, ignore_errors=True)


@pytest.fixture
def front(real_front, monkeypatch, tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    monkeypatch.setenv("MUSEGADGET_STATE_DIR", str(state))
    monkeypatch.setenv("MUSEGADGET_FRONT_SH", str(real_front.desk / "front.sh"))
    monkeypatch.setenv("MUSEGADGET_BASH", str(BASH))
    return real_front


def starts(front) -> int:
    return sum(1 for line in front.log.read_text(encoding="utf-8").splitlines() if line.startswith("start"))


def test_a_quick_answer_comes_back_in_pc_ask(front):
    result = Commands().run("pc.ask", {"message": "時刻を教えて", "id": "q1"})
    assert result == {"ok": True, "payload": {"status": "done", "text": "ANSWER: 時刻を教えて"}}
    again = Commands().run("pc.ask", {"message": "時刻を教えて", "id": "q1"})
    assert again == result                          # front.sh does not run it twice


def test_a_long_job_is_fetched_with_pc_result(front, monkeypatch):
    monkeypatch.setenv("FRONT_WAIT_SECS", "1")       # front.sh answers @@JOB after 1 s
    before = starts(front)
    ask = Commands().run("pc.ask", {"message": "slow work please", "id": "long-1", "thread": "side"})
    assert ask["ok"] is True
    p = ask["payload"]
    assert (p["status"], p["job"], p["thread"]) == ("running", "long-1", "side")
    assert p["text"] == "調べています。少し待ってください。"
    early = Commands().run("pc.result", {"job": "long-1", "wait_s": 1})
    assert early["payload"]["done"] is False and early["payload"]["state"] in ("queued", "running")
    listed = Commands().run("pc.jobs", {})["payload"]
    assert listed["worker"] == "running"
    assert [j["job"] for j in listed["jobs"]] == ["long-1"]
    assert "slow work" not in str(listed)
    done = Commands().run("pc.result", {"job": "long-1", "wait_s": 60})
    assert done == {"ok": True, "payload": {"status": "done", "text": "ANSWER: slow work please",
                                            "job": "long-1", "done": True}}
    assert starts(front) == before + 1
    finished = Commands().run("pc.jobs", {})["payload"]["finished"]
    assert {"job": "long-1", "thread": "side", "state": "done"}.items() <= next(
        j for j in finished if j["job"] == "long-1").items()


def test_a_failing_claude_is_reported_as_failed(front):
    result = Commands().run("pc.ask", {"message": "boom", "id": "f1"})
    p = result["payload"]
    assert (p["status"], p["job"]) == ("failed", "f1")
    assert "エラーで終わった" in p["text"] and "@@" not in p["text"]
    listed = Commands().run("pc.jobs", {})["payload"]["finished"]
    assert next(j for j in listed if j["job"] == "f1")["state"] == "failed"


def test_signal_lines_inside_an_answer_stay_text(front):
    result = Commands().run("pc.ask", {"message": "signal", "id": "s1"})
    p = result["payload"]
    assert p["status"] == "done" and "job" not in p
    assert " @@JOB: fake" in p["text"] and " @@FAILED: x" in p["text"]


def test_same_id_for_another_request_is_refused(front):
    Commands().run("pc.ask", {"message": "first", "id": "dup1"})
    result = Commands().run("pc.ask", {"message": "second", "id": "dup1"})
    assert result["payload"]["status"] == "error" and "別の頼みで使われている" in result["payload"]["text"]


def test_unknown_job(front):
    result = Commands().run("pc.result", {"job": "never-made", "wait_s": 3})
    assert result["payload"]["status"] == "nojob" and result["payload"]["done"] is True
    assert "見つかりません" in result["payload"]["text"]


def test_without_an_id_front_sh_makes_one(front):
    result = Commands().run("pc.ask", {"message": "no id here"})
    assert result["payload"] == {"status": "done", "text": "ANSWER: no id here"}
