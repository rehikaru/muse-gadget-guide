"""Fixes from the 2026-11-28 review. Each test failed on the code before its fix."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import ssl
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from conftest import BASH, ROOT
from gadget import commands, win_tls
from gadget.commands import Commands
from gadget.settings import Settings

FRONT_SH = ROOT / "frontdesk" / "front.sh"


def _front_function(name: str) -> str:
    """One shell function from the real front.sh (LF), to call it on its own."""
    text = FRONT_SH.read_bytes().decode("utf-8").replace("\r\n", "\n")
    m = (re.search(rf"^{name}\(\) \{{[^\n]*\}}[^\n]*$", text, re.M)
         or re.search(rf"^{name}\(\) \{{.*?^\}}", text, re.M | re.S))
    assert m, f"{name} not found in front.sh"
    return m.group(0)


def _bash(script: str, *args: str, timeout: float = 60) -> subprocess.CompletedProcess:
    return subprocess.run([str(BASH), "-c", script, "_", *args], capture_output=True, timeout=timeout,
                          env=dict(os.environ, LC_ALL="C.UTF-8"))


# -- 1-1 TLS: only the ROOT store is a trust anchor, no partial chains -----------------

@pytest.fixture
def fresh_tls():
    win_tls.reset_for_tests()
    yield
    win_tls.reset_for_tests()


def test_only_the_root_store_is_trusted(fresh_tls, monkeypatch):
    real = ssl.enum_certificates
    asked = []

    def enum(store):
        asked.append(store)
        return real(store)

    monkeypatch.setattr(ssl, "enum_certificates", enum)
    assert win_tls._store_certificates()
    assert asked == ["ROOT"]


def test_an_intermediate_is_never_a_trust_anchor(fresh_tls):
    from musegadget import tls

    context = tls.client_context()
    assert not context.verify_flags & ssl.VERIFY_X509_PARTIAL_CHAIN


# -- 1-2 queue cap ----------------------------------------------------------------------

def test_pc_ask_refuses_when_too_many_jobs_wait(env, monkeypatch):
    monkeypatch.setenv("FRONT_MAX_QUEUED", "20")
    for i in range(20):
        env.job("main", f"q{i}", "queued" if i % 2 else "running")
    env.job("main", "old", "done")
    result = Commands().run("pc.ask", {"message": "one more", "id": "new-1"})
    assert result["ok"] is False and "順番待ち" in result["error"] and "20" in result["error"]
    assert env.calls() == []


def test_without_the_env_limit_front_sh_decides(env, monkeypatch):
    # The owner may raise MAX_QUEUED inside front.sh; then Python must not refuse at 20 on its own.
    monkeypatch.delenv("FRONT_MAX_QUEUED", raising=False)
    for i in range(20):
        env.job("main", f"q{i}", "queued")
    Commands().run("pc.ask", {"message": "one more", "id": "new-2"})
    assert len(env.calls()) == 1


def test_the_queue_cap_follows_front_max_queued_and_lets_a_resend_through(env, monkeypatch):
    monkeypatch.setenv("FRONT_MAX_QUEUED", "3")
    env.job("main", "a", "queued")
    env.job("main", "b", "running")
    assert Commands().run("pc.ask", {"message": "fits", "id": "c"})["ok"] is True
    env.job("main", "c", "queued")
    assert Commands().run("pc.ask", {"message": "over", "id": "d"})["ok"] is False
    assert Commands().run("pc.ask", {"message": "fits", "id": "c"})["ok"] is True   # same id: a resend


# -- 1-5 no user paths or PC name unless the owner opts in -------------------------------

def test_errors_do_not_show_the_user_folder(env, monkeypatch):
    monkeypatch.setenv("MUSEGADGET_FRONT_SH", str(Path.home() / "nowhere-xyz" / "front.sh"))
    text = Commands().run("pc.ask", {"message": "hi"})["payload"]["text"]
    assert "~\\nowhere-xyz\\front.sh" in text and str(Path.home()) not in text
    monkeypatch.setenv("MUSEGADGET_FRONT_SH", str(env.front))
    monkeypatch.setenv("MUSEGADGET_BASH", str(Path.home() / "no-git" / "bash.exe"))
    text = Commands().run("pc.result", {"job": "x1"})["payload"]["text"]
    assert "~\\no-git\\bash.exe" in text and str(Path.home()) not in text


def test_the_pc_name_is_sent_only_when_the_owner_says_so(env):
    import socket

    from musegadget import config

    from gadget import win_service

    assert "hostname" not in Commands().run("device.health", {})["payload"]
    assert win_service.display_name() == "Windows PC"
    config.save_json("config.json", {"show_pc_name": True})
    assert Commands().run("device.health", {})["payload"]["hostname"] == socket.gethostname()
    assert win_service.display_name() == socket.gethostname()


# -- 2-1 reading a state file never blocks front.sh's mv ---------------------------------

def test_reading_state_files_never_makes_mv_fail(env):
    d = env.job("main", "busy", "queued")
    stop = threading.Event()
    reads = [0]

    def reader():
        while not stop.is_set():
            commands._read_small(d / "state")
            reads[0] += 1

    t = threading.Thread(target=reader)
    t.start()
    try:
        proc = _bash('fail=0; for i in $(seq 1 400); do printf "queued\\n" > "$1/state.tmp"; '
                     'mv -f "$1/state.tmp" "$1/state" 2>/dev/null || fail=$((fail+1)); done; echo "$fail"',
                     d.as_posix(), timeout=300)
    finally:
        stop.set()
        t.join()
    assert reads[0] > 100
    assert proc.stdout.decode().strip() == "0"


def test_set_state_waits_out_a_short_lock(tmp_path):
    d = tmp_path / "job"
    d.mkdir()
    (d / "state").write_text("queued\n", encoding="utf-8", newline="\n")
    holder = open(d / "state", "rb")      # a plain open: no FILE_SHARE_DELETE, as other programs do
    threading.Timer(0.5, holder.close).start()
    proc = _bash(_front_function("set_state") + '\nset_state "$1" running && echo switched', d.as_posix())
    assert proc.stdout.decode().strip() == "switched", proc.stderr.decode(errors="replace")
    assert (d / "state").read_text(encoding="utf-8") == "running\n"


def test_the_worker_starts_a_job_only_after_it_is_marked_running(tmp_path):
    home = tmp_path / "home"
    desk, work, stub = home / "frontdesk", home / "work", home / "stubbin"
    for d in (desk, work, stub):
        d.mkdir(parents=True)
    for src, dst in ((FRONT_SH, desk / "front.sh"), (ROOT / "tests" / "stub" / "claude", stub / "claude")):
        dst.write_bytes(src.read_bytes().replace(b"\r\n", b"\n"))
    log = home / "stub.log"
    log.write_text("", encoding="utf-8")
    worker = subprocess.Popen([str(BASH), (desk / "front.sh").as_posix(), "--serve"],
                              env=dict(os.environ, FRONT_CLAUDE=(stub / "claude").as_posix(),
                                       STUB_LOG=log.as_posix(), FRONT_STARTUP_DIR=home.as_posix()),
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              creationflags=0x00000200 | 0x08000000)
    state = None
    try:
        for _ in range(100):                 # the job comes after the worker's start-up clean-up
            if (desk / "serve.alive").exists():
                break
            time.sleep(0.2)
        time.sleep(1)
        job = desk / "jobs" / "main" / "locked"
        job.mkdir(parents=True)
        (job / "req").write_text("locked job", encoding="utf-8")
        state = open(job / "state", "w", encoding="utf-8", newline="\n")   # held open: front.sh's mv fails
        state.write("queued\n")
        state.flush()
        time.sleep(4)
        state.close()
        for _ in range(60):
            if (job / "state").read_text(encoding="utf-8").strip() == "done":
                break
            time.sleep(0.5)
        assert (job / "state").read_text(encoding="utf-8").strip() == "done"
        time.sleep(2)
        starts = [line for line in log.read_text(encoding="utf-8").splitlines() if line.startswith("start")]
        assert len(starts) == 1
    finally:
        if state is not None and not state.closed:
            state.close()
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(worker.pid)], capture_output=True)
        worker.wait(10)


# -- 2-2 info/doctor check that the service's pid really runs ----------------------------

def test_info_and_doctor_see_a_dead_service(env, capsys):
    from musegadget import config

    from gadget import cli

    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    config.save_json("local.json", {"port": 1, "token": "x" * 64, "pid": dead.pid})
    cli.main(["info"])
    assert re.search(r"常駐:\s+動いていない", capsys.readouterr().out)
    cli.main(["doctor"])
    assert "常駐（run）: 動いていない" in capsys.readouterr().out
    config.save_json("local.json", {"port": 1, "token": "x" * 64, "pid": os.getpid()})
    cli.main(["info"])
    assert re.search(r"常駐:\s+動いている", capsys.readouterr().out)


# -- 2-3 at most 2 waiting pc.result calls; the wait fits timeout_ms -----------------------

def test_only_two_pc_result_calls_wait_at_once(env):
    env.job("main", "w1", "running")
    env.alive()
    results: list[tuple[float, dict]] = []

    def call():
        started = time.monotonic()
        r = Commands().run("pc.result", {"job": "w1", "wait_s": 6})
        results.append((time.monotonic() - started, r))

    threads = [threading.Thread(target=call) for _ in range(3)]
    for t in threads:
        t.start()
        time.sleep(0.2)
    for t in threads:
        t.join(60)
    times = sorted(s for s, _ in results)
    assert len(times) == 3 and times[0] < 4 and times[2] >= 5
    for _, r in results:
        assert r["payload"]["done"] is False and "same job" in r["payload"]["next"]


def test_the_pc_result_wait_fits_inside_timeout_ms(env):
    env.job("main", "w2", "running")
    env.alive()
    box: list[dict] = []
    t = threading.Thread(target=lambda: box.append(Commands().run("pc.result", {"job": "w2"}, 40000)),
                         daemon=True)
    started = time.monotonic()
    t.start()
    t.join(30)
    assert box, "pc.result waited longer than its timeout_ms"
    assert time.monotonic() - started < 15 and box[0]["payload"]["done"] is False


# -- 2-4 names: lowercase only, no Windows device names; Python and bash agree -----------

@pytest.mark.parametrize("name", ["Main", "MAIN", "NUL", "nul", "con", "prn", "aux", "com0", "com9",
                                  "lpt1", "lpt9", "X1"])
def test_names_windows_cannot_store_are_refused(env, name):
    assert Commands().run("pc.ask", {"message": "hi", "thread": name})["ok"] is False
    assert Commands().run("pc.ask", {"message": "hi", "id": name})["ok"] is False
    assert Commands().run("pc.result", {"job": name})["ok"] is False
    assert env.calls() == []


def test_python_and_front_sh_accept_the_same_names():
    names = ["main", "a", "0", "side-1", "x_y", "console", "com10", "nul-1", "lpt", "auxx", "conn", "x" * 64,
             "Main", "NUL", "con", "com1", "lpt9", "-x", "_x", "a b", "a/b", "a.b", "é", "x" * 65]
    script = _front_function("valid_name") + '\nfor n in "$@"; do valid_name "$n" && echo 1 || echo 0; done'
    proc = _bash(script, *names)
    shell = [line == "1" for line in proc.stdout.decode().split()]
    python = [bool(commands.NAME_RE.fullmatch(n)) for n in names]
    assert shell == python
    assert python[:12] == [True] * 12 and not any(python[12:])


# -- 2-5 text that is not valid Unicode ------------------------------------------------------

def test_a_lone_surrogate_is_refused_without_a_traceback(env, caplog):
    caplog.set_level(logging.INFO)
    result = Commands().run("pc.ask", {"message": "a\ud800b"})
    assert result == {"ok": False, "error": "message is not valid text"}
    assert not any(r.exc_info for r in caplog.records)
    assert env.calls() == []


# -- 2-6 a pc.ask timeout names the job to fetch ---------------------------------------------

def test_a_pc_ask_timeout_says_which_job_to_fetch(env, monkeypatch):
    monkeypatch.setattr(commands, "ASK_TIMEOUT_S", 2)
    message = "SLOW please"
    job = "h" + hashlib.sha256(message.encode()).hexdigest()[:24]   # front.sh's id for a message
    result = Commands().run("pc.ask", {"message": message})
    assert result["ok"] is False and job in result["error"] and "pc.result" in result["error"]
    assert "same" in result["error"]
    result = Commands().run("pc.ask", {"message": message, "id": "slow-1", "thread": "side"})
    assert "slow-1" in result["error"] and "side" in result["error"]


def test_the_guide_says_to_fetch_after_a_timeout():
    guide = (ROOT / "gadget" / "guide.md").read_text(encoding="utf-8")
    assert "did not answer" in guide and "same job" in guide


# -- 2-8 register-task.ps1 passes the state folder --------------------------------------------

def test_register_task_passes_the_state_folder():
    text = (ROOT / "deploy" / "windows" / "register-task.ps1").read_text(encoding="utf-8-sig")
    assert re.search(r"param\(.*\[string\]\$StateDir", text, re.S)
    assert "MUSEGADGET_STATE_DIR" in text and "--state-dir" in text


def test_run_takes_the_state_folder(env, monkeypatch, tmp_path):
    from musegadget import config

    from gadget import cli, win_service

    seen = []
    monkeypatch.setattr(win_service, "run_service", lambda ident, token: seen.append(str(config.state_dir())))
    target = tmp_path / "other state"
    assert cli.main(["run", "--state-dir", str(target)]) == 0
    assert seen == [str(target)]


# -- 2-9 firmware from a fixed linux-firmware commit -------------------------------------------

def test_firmware_comes_from_a_fixed_commit():
    text = (ROOT / "deploy" / "windows" / "get-firmware.ps1").read_text(encoding="utf-8-sig")
    assert re.search(r"\?id=' \+ \$commit|\?id=\$commit|\?id=1de22a39246513ce431de0971a6376093a94c5c1", text)
    assert "1de22a39246513ce431de0971a6376093a94c5c1" in text
    assert "7 章" in text


# -- 3 config.json with a BOM, or broken ------------------------------------------------------

def test_config_json_with_a_bom_is_read(env, monkeypatch):
    from musegadget import config

    monkeypatch.delenv("MUSEGADGET_FRONT_SH")
    (config.state_dir() / "config.json").write_bytes(
        b"\xef\xbb\xbf" + json.dumps({"front_sh": r"D:\desk\front.sh"}).encode())
    assert str(Settings().front) == r"D:\desk\front.sh"


def test_a_broken_config_json_is_reported(env, monkeypatch, caplog):
    from musegadget import config

    monkeypatch.delenv("MUSEGADGET_FRONT_SH")
    (config.state_dir() / "config.json").write_text('{"front_sh": "D:\\desk"', encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        s = Settings()
    assert s.front_from == "default"
    assert "config.json" in caplog.text


# -- 2-7 an old same-text job is moved aside before it is removed -------------------------------

def test_a_fresh_job_is_never_removed_as_old(tmp_path):
    jobs = tmp_path / "jobs" / "main"
    fresh, old = jobs / "hfresh", jobs / "hold"
    for d, state in ((fresh, "queued"), (old, "done")):
        d.mkdir(parents=True)
        (d / "state").write_text(state + "\n", encoding="utf-8", newline="\n")
    past = time.time() - 20 * 60
    os.utime(old / "state", (past, past))
    funcs = "\n".join(_front_function(n) for n in ("get_state", "old_done", "drop_old_job"))
    proc = _bash(funcs + '\ndrop_old_job "$1"; drop_old_job "$2"', fresh.as_posix(), old.as_posix())
    assert fresh.is_dir() and (fresh / "state").read_text(encoding="utf-8") == "queued\n", proc.stderr
    assert not old.exists()
    assert sorted(p.name for p in jobs.iterdir()) == ["hfresh"]
