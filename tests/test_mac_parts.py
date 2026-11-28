"""The macOS parts, tested on any OS: no Mac, no launchctl, no Bluetooth, no network.

Whatever only a Mac has (sysctl, vm_stat, killpg, launchctl, nvram) is replaced
by a fake. Tests that need a real POSIX system are skipped elsewhere.
"""

from __future__ import annotations

import datetime
import importlib
import os
import plistlib
import signal
import ssl
import struct
import subprocess
import sys
from pathlib import Path

import pytest

from musegadget import error_report, tls

from conftest import BASH, ROOT
from gadget import mac_launchd, mac_patch, mac_proc, mac_timeout, mac_tls

POSIX = hasattr(os, "killpg")
UPSTREAM_PEM = Path(__file__).resolve().parent / "vectors" / "distrusted_roots.pem"
SIGKILL = 9


@pytest.fixture(autouse=True)
def posix_signal_numbers(monkeypatch):
    """Windows' signal module has no SIGKILL; give it macOS's number so the fakes can tell it apart."""
    if not hasattr(signal, "SIGKILL"):
        monkeypatch.setattr(signal, "SIGKILL", SIGKILL, raising=False)


# -- platform_parts ----------------------------------------------------------------

def test_platform_parts_picks_mac_proc_on_darwin(monkeypatch):
    from gadget import platform_parts

    monkeypatch.setattr(sys, "platform", "darwin")
    try:
        importlib.reload(platform_parts)
        assert platform_parts.run_fixed is mac_proc.run_fixed
        assert platform_parts.device_health is mac_proc.device_health
        assert platform_parts.is_running is mac_proc.is_running
    finally:
        monkeypatch.undo()
        importlib.reload(platform_parts)


def test_mac_patch_replaces_only_tls_and_boot_id(monkeypatch):
    monkeypatch.setattr(tls, "check_trust_store", tls.check_trust_store)     # restored after the test
    monkeypatch.setattr(tls, "client_context", tls.client_context)
    monkeypatch.setattr(error_report, "_boot_id", error_report._boot_id)
    monkeypatch.setattr(error_report, "_is_running", error_report._is_running)
    monkeypatch.setattr(mac_patch, "_done", False)
    mac_patch.apply()
    assert tls.check_trust_store is mac_tls.check_trust_store
    assert tls.client_context is mac_tls.client_context
    assert error_report._boot_id is mac_proc.boot_id
    mac_patch.apply()                                                         # twice is fine


def test_importing_mac_modules_changes_nothing():
    before = (tls.check_trust_store, tls.client_context, error_report._boot_id)
    import gadget.mac_ble  # noqa: F401
    import gadget.mac_cli  # noqa: F401
    import gadget.mac_service  # noqa: F401
    assert (tls.check_trust_store, tls.client_context, error_report._boot_id) == before


# -- mac_proc ----------------------------------------------------------------------

def test_boot_id_from_sysctlbyname(monkeypatch):
    monkeypatch.setattr(mac_proc, "_sysctl_bytes", lambda name, size: struct.pack("<qi4x", 1764300000, 5))
    assert mac_proc.boot_id() == "mac-1764300000" == mac_proc.boot_id()


def test_boot_id_falls_back_to_sysctl_text(monkeypatch):
    monkeypatch.setattr(mac_proc, "_sysctl_bytes", lambda name, size: None)
    monkeypatch.setattr(mac_proc, "_sysctl_text",
                        lambda name: "{ sec = 1764300123, usec = 42 } Fri Nov 28 09:42:03 2026")
    assert mac_proc.boot_id() == "mac-1764300123"
    monkeypatch.setattr(mac_proc, "_sysctl_text", lambda name: None)
    assert mac_proc.boot_id() == ""          # upstream then never calls a run a crash


VM_STAT = """Mach Virtual Memory Statistics: (page size of 16384 bytes)
Pages free:                               10000.
Pages active:                            200000.
Pages inactive:                           30000.
Pages speculative:                         5000.
Pages wired down:                         90000.
"""


def test_vm_stat_available_memory():
    assert mac_proc.parse_vm_stat(VM_STAT) == (10000 + 30000 + 5000) * 16384
    assert mac_proc.parse_vm_stat("nothing") is None


def test_device_health_shape(monkeypatch):
    def fake_bytes(name, size):
        return {"kern.boottime": struct.pack("<qi4x", 1764300000, 0),
                "hw.memsize": struct.pack("<Q", 16 * 2**30)}[name]

    class Out:
        stdout = VM_STAT

    monkeypatch.setattr(mac_proc, "_sysctl_bytes", fake_bytes)
    monkeypatch.setattr(mac_proc.subprocess, "run", lambda *a, **k: Out())
    health = mac_proc.device_health()
    assert health["platform"] == "macos"
    assert health["memory_mb"]["total"] == 16384
    assert health["memory_mb"]["available"] == (45000 * 16384) // 2**20
    assert health["uptime_s"] >= 0 and health["disk_gb"]["drive"] == "/"


def test_is_running_only_asks_with_signal_zero(monkeypatch):
    sent = []

    def fake_kill(pid, sig):
        sent.append(sig)
        if pid == 2:
            raise ProcessLookupError
        if pid == 3:
            raise PermissionError

    monkeypatch.setattr(mac_proc.os, "kill", fake_kill)
    assert mac_proc.is_running(1) is True
    assert mac_proc.is_running(2) is False
    assert mac_proc.is_running(3) is True          # another account's process
    assert mac_proc.is_running(0) is False
    assert sent == [0, 0, 0]


class FakeProc:
    """Stands in for Popen: communicate() times out once while 'running'."""

    def __init__(self, argv, hang: bool, **kwargs) -> None:
        self.argv, self.kwargs, self.hang, self.pid = argv, kwargs, hang, 4242
        self.returncode = None
        self.killed = False

    def communicate(self, stdin=None, timeout=None):
        if self.hang:
            self.hang = False
            self.timed_out = True
            raise subprocess.TimeoutExpired(self.argv, timeout)
        self.returncode = -15 if getattr(self, "timed_out", False) else 0
        return b"out", b"err"

    def kill(self):
        self.killed = True


def _fake_popen(monkeypatch, hang: bool):
    made = []

    def popen(argv, **kwargs):
        made.append(FakeProc(argv, hang, **kwargs))
        return made[-1]

    monkeypatch.setattr(mac_proc.subprocess, "Popen", popen)
    return made


def test_run_fixed_starts_a_new_session_and_no_shell(monkeypatch):
    made = _fake_popen(monkeypatch, hang=False)
    signals = []
    monkeypatch.setattr(mac_proc, "_kill_group", lambda pgid, sig: signals.append((pgid, sig)) or True)
    out, err, code, timed_out = mac_proc.run_fixed(["/bin/bash", "front.sh", "main", "--quick"], b"x", 5, {}, 100)
    assert (out, code, timed_out) == (b"out", 0, False)
    assert made[0].kwargs["start_new_session"] is True and "shell" not in made[0].kwargs
    assert signals == []                         # nothing is signalled after a normal exit


def test_run_fixed_timeout_ends_the_whole_group(monkeypatch):
    _fake_popen(monkeypatch, hang=True)
    signals = []
    alive = {"n": 3}                             # the group answers signal 0 a few times, then is gone

    def fake_group(pgid, sig):
        signals.append((pgid, sig))
        if sig == 0:
            alive["n"] -= 1
            return alive["n"] > 0
        return True

    monkeypatch.setattr(mac_proc, "_kill_group", fake_group)
    out, err, code, timed_out = mac_proc.run_fixed(["/bin/bash", "front.sh"], b"", 1, {}, 100)
    assert timed_out is True and code == -1
    assert signals[0] == (4242, signal.SIGTERM)          # the group (pgid = the child's pid), not one pid
    assert all(pgid == 4242 for pgid, _ in signals)
    assert (4242, SIGKILL) not in signals                # it ended within the grace time


def test_run_fixed_timeout_kills_what_ignores_term(monkeypatch):
    _fake_popen(monkeypatch, hang=True)
    signals = []
    monkeypatch.setattr(mac_proc, "_kill_group", lambda pgid, sig: signals.append(sig) or True)
    monkeypatch.setattr(mac_proc, "TERM_GRACE_S", 0.2)
    mac_proc.run_fixed(["/bin/bash", "front.sh"], b"", 1, {}, 100)
    assert signals[0] == signal.SIGTERM and signals[-1] == SIGKILL


@pytest.mark.skipif(not POSIX, reason="needs a POSIX system (process groups)")
def test_run_fixed_really_ends_grandchildren(tmp_path):     # pragma: no cover - runs on macOS/Linux
    marker = tmp_path / "pid"
    script = f'sleep 60 & echo $! > "{marker}"; wait'
    out, err, code, timed_out = mac_proc.run_fixed(["/bin/bash", "-c", script], b"", 1, dict(os.environ), 100)
    assert timed_out
    pid = int(marker.read_text())
    import time
    time.sleep(0.5)
    assert not mac_proc.is_running(pid)


# -- mac_timeout (front.sh's timeout on macOS) ----------------------------------------

def test_timeout_parses_what_front_sh_passes():
    assert mac_timeout.parse(["-k", "30", "600", "claude", "-p"]) == (600.0, 30.0, int(signal.SIGTERM), ["claude", "-p"])
    assert mac_timeout.parse(["--kill-after=1m", "1.5h", "x"])[:2] == (5400.0, 60.0)
    assert mac_timeout.parse(["-k5s", "10", "x"])[1] == 5.0
    assert mac_timeout.parse(["--", "3", "-x"])[3] == ["-x"]
    for bad in (["600"], ["-k"], ["-z", "1", "x"], ["ten", "x"]):
        with pytest.raises(mac_timeout.Usage):
            mac_timeout.parse(bad)


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += s


class TimedProc:
    """Exits by itself at ``ends_at``, or ``after_term`` seconds after a TERM (None: ignores TERM)."""

    def __init__(self, clock: Clock, ends_at=None, after_term=None, code=0) -> None:
        self.clock, self.ends_at, self.after_term, self.code, self.pid = clock, ends_at, after_term, code, 77

    def signalled(self, sig) -> None:
        if sig == SIGKILL:
            self.ends_at, self.code = self.clock.t, -9
        elif self.after_term is not None and self.ends_at is None:
            self.ends_at, self.code = self.clock.t + self.after_term, -15

    def poll(self):
        return self.code if self.ends_at is not None and self.clock.t >= self.ends_at else None


def _runner(clock, proc, parent=lambda: 1):
    sent = []

    def killpg(pgid, sig):
        sent.append((pgid, sig))
        proc.signalled(sig)

    return mac_timeout.Runner(killpg=killpg, clock=clock, sleep=clock.sleep, parent=parent), sent


def test_timeout_passes_the_exit_code_through():
    clock = Clock()
    proc = TimedProc(clock, ends_at=1.0, code=3)
    runner, sent = _runner(clock, proc)
    assert runner.wait(proc, 600, 30, int(signal.SIGTERM)) == 3 and sent == []


def test_timeout_terms_the_group_and_exits_124():
    clock = Clock()
    proc = TimedProc(clock, after_term=0.5)
    runner, sent = _runner(clock, proc)
    assert runner.wait(proc, 10, 30, int(signal.SIGTERM)) == mac_timeout.EXIT_TIMEDOUT
    assert sent == [(77, int(signal.SIGTERM))] and 10 <= clock.t < 12


def test_timeout_kills_after_k_and_exits_137():
    clock = Clock()
    proc = TimedProc(clock)                      # ignores TERM
    runner, sent = _runner(clock, proc)
    assert runner.wait(proc, 10, 30, int(signal.SIGTERM)) == 137      # front.sh: 124 or 137 = 時間切れ
    assert [s for _, s in sent] == [int(signal.SIGTERM), int(SIGKILL)] and 40 <= clock.t < 41


def test_timeout_ends_the_group_when_the_worker_goes_away():
    clock = Clock()
    proc = TimedProc(clock, after_term=0.1)
    parents = iter([100, 100, 100, 1, 1, 1, 1, 1, 1, 1])
    runner, sent = _runner(clock, proc, parent=lambda: next(parents, 1))
    runner.wait(proc, 600, 30, int(signal.SIGTERM))
    assert sent and sent[0] == (77, int(signal.SIGTERM)) and clock.t < 5


def test_timeout_passes_on_a_signal_it_gets():
    clock = Clock()
    proc = TimedProc(clock, after_term=0.1)
    runner, sent = _runner(clock, proc)
    runner.pending = int(signal.SIGTERM)
    assert runner.wait(proc, 600, 30, int(signal.SIGTERM)) == 128 + 15
    assert sent == [(77, int(signal.SIGTERM))]


def test_timeout_exit_codes_for_bad_use_and_missing_command(capsys):
    runner = mac_timeout.Runner(killpg=lambda *a: None)
    assert mac_timeout.main(["600"], runner=runner) == mac_timeout.EXIT_CANCELED

    def missing(*a, **k):
        raise FileNotFoundError

    assert mac_timeout.main(["5", "no-such-cmd"], runner=runner, popen=missing) == mac_timeout.EXIT_ENOENT
    assert "no-such-cmd" in capsys.readouterr().err


@pytest.mark.skipif(not POSIX, reason="needs a POSIX system")
def test_timeout_for_real():                    # pragma: no cover - runs on macOS/Linux
    script = str(ROOT / "gadget" / "mac_timeout.py")
    assert subprocess.run([sys.executable, "-I", script, "-k", "1", "0.5", "sleep", "30"]).returncode == 124
    assert subprocess.run([sys.executable, "-I", script, "5", "sh", "-c", "exit 4"]).returncode == 4


# -- mac_tls -----------------------------------------------------------------------

def _ca_pem(name: str) -> bytes:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=30))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))
    return cert.public_bytes(serialization.Encoding.PEM)


def _upstream_blocks(*names: str) -> bytes:
    import re

    text = UPSTREAM_PEM.read_text()
    blocks = re.findall(r"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----\n?", text, re.S)
    kept = [b for b in blocks if tls.distrusted_name(ssl.PEM_cert_to_DER_cert(b)) in names]
    assert kept, names
    return "".join(kept).encode()


@pytest.fixture
def mac_trust(monkeypatch, tmp_path):
    """Upstream's tls module using mac_tls, on a CA file of the test's own."""
    mac_tls.reset_for_tests()
    monkeypatch.setattr(tls, "check_trust_store", mac_tls.check_trust_store)
    monkeypatch.setattr(tls, "client_context", mac_tls.client_context)
    bundle = tmp_path / "cert.pem"
    bundle.write_bytes(_ca_pem("Test Root A") + _ca_pem("Test Root B"))
    monkeypatch.setenv("SSL_CERT_FILE", str(bundle))
    yield bundle
    mac_tls.reset_for_tests()


def test_mac_tls_trusts_exactly_the_checked_file(mac_trust):
    assert tls.trust_store_problem() is None
    context = tls.client_context()
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
    names = sorted(dict(x[0] for x in c["subject"])["commonName"] for c in context.get_ca_certs())
    assert names == ["Test Root A", "Test Root B"]        # nothing from the default paths
    default = ssl.create_default_context()
    partial = getattr(ssl, "VERIFY_X509_PARTIAL_CHAIN", 0)
    # Python's defaults, except that an intermediate may never be a trust anchor (as win_tls)
    assert context.options == default.options
    assert context.verify_flags == default.verify_flags & ~partial
    assert not (context.verify_flags & partial)
    assert mac_tls.ca_file() == (mac_trust, "SSL_CERT_FILE")


@pytest.mark.skipif(not UPSTREAM_PEM.exists(), reason="upstream test vectors not present")
def test_mac_tls_refuses_a_compromised_root_as_upstream(mac_trust):
    mac_trust.write_bytes(mac_trust.read_bytes() + _upstream_blocks("Comodo AAA Services root"))
    assert tls.trust_store_problem() == "the system trust store still trusts Comodo AAA Services root"
    with pytest.raises(tls.TrustStoreError, match="cert.pem"):
        tls.client_context()


@pytest.mark.skipif(not UPSTREAM_PEM.exists(), reason="upstream test vectors not present")
def test_mac_tls_warns_about_and_leaves_out_a_retired_root(mac_trust, caplog):
    mac_trust.write_bytes(mac_trust.read_bytes() + _upstream_blocks("emSign Root CA - C1"))
    assert tls.trust_store_problem() is None
    context = tls.client_context()
    assert not any(tls.distrusted_name(d) for d in context.get_ca_certs(binary_form=True))
    assert len(context.get_ca_certs()) == 2
    assert "which Mozilla has retired" in caplog.text
    assert mac_tls.excluded_roots() == ["emSign Root CA - C1"]


def test_mac_tls_refuses_without_a_readable_file(mac_trust, monkeypatch, tmp_path):
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "missing.pem"))
    assert mac_tls.ca_file() is None                       # the owner's choice: no fallback
    assert tls.trust_store_problem() == "can't read the system trust store"
    with pytest.raises(tls.TrustStoreError):
        tls.client_context()
    empty = tmp_path / "empty.pem"
    empty.write_text("no certificates here\n")
    monkeypatch.setenv("SSL_CERT_FILE", str(empty))
    mac_tls.reset_for_tests()
    assert tls.check_trust_store() is None


def test_mac_tls_order_without_ssl_cert_file(monkeypatch, tmp_path):
    monkeypatch.delenv("SSL_CERT_FILE", raising=False)
    fake = ssl.DefaultVerifyPaths(str(tmp_path / "none.pem"), None, "SSL_CERT_FILE", str(tmp_path / "none.pem"),
                                  "SSL_CERT_DIR", str(tmp_path))
    monkeypatch.setattr(ssl, "get_default_verify_paths", lambda: fake)
    macos = tmp_path / "etc-ssl-cert.pem"
    monkeypatch.setattr(mac_tls, "MACOS_BUNDLE", macos)
    assert [o for _, o in mac_tls.candidates()][-1] == "macOS /etc/ssl/cert.pem"
    assert mac_tls.ca_file() is None
    macos.write_bytes(_ca_pem("Mac Root"))
    assert mac_tls.ca_file() == (macos, "macOS /etc/ssl/cert.pem")
    python_default = tmp_path / "none.pem"
    python_default.write_bytes(_ca_pem("Python Root"))
    assert mac_tls.ca_file() == (python_default, "Python's OpenSSL default")


# -- mac_launchd -------------------------------------------------------------------

@pytest.fixture
def mac_home(monkeypatch):
    home = Path("/Users/taro")                     # never created: nothing here writes files
    monkeypatch.setenv("HOME", "/Users/taro")
    for key in ("MUSEGADGET_STATE_DIR", "MUSEGADGET_FRONT_SH", "MUSEGADGET_BASH"):
        monkeypatch.delenv(key, raising=False)
    return home


def test_gadget_agent(mac_home):
    root = Path("/Users/taro/muse-gadget")
    plist = plistlib.loads(mac_launchd.render("gadget", root))
    assert plist["Label"] == "local.musegadget.gadget"
    assert plist["ProgramArguments"] == ["/bin/bash", str(root / "musegadget-mac.sh"), "run"]
    assert plist["RunAtLoad"] is True and plist["KeepAlive"] == {"SuccessfulExit": False}
    assert plist["ThrottleInterval"] == 60
    assert Path(plist["StandardErrorPath"]).parent == mac_home / ".musegadget" / "logs"
    path = plist["EnvironmentVariables"]["PATH"].split(":")
    assert path[:4] == ["/usr/bin", "/bin", "/usr/sbin", "/sbin"]
    assert str(root / ".venv" / "shims") in path and str(mac_home / ".local" / "bin") in path
    assert "MUSEGADGET_STATE_DIR" not in plist["EnvironmentVariables"]
    assert mac_launchd.plist_path("gadget") == mac_home / "Library" / "LaunchAgents" / "local.musegadget.gadget.plist"


def test_frontdesk_agent_runs_the_worker(mac_home, monkeypatch):
    plist = plistlib.loads(mac_launchd.render("frontdesk", Path("/r")))
    front = mac_home / "frontdesk" / "front.sh"
    assert plist["ProgramArguments"] == ["/bin/bash", str(front), "--serve"]
    assert plist["WorkingDirectory"] == str(front.parent)
    assert plist["StandardOutPath"].endswith("frontdesk.log")
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in plist["EnvironmentVariables"]    # the worker reads claude-token itself
    monkeypatch.setenv("MUSEGADGET_STATE_DIR", "/elsewhere/state")
    assert plistlib.loads(mac_launchd.render("gadget", Path("/r")))["EnvironmentVariables"][
        "MUSEGADGET_STATE_DIR"] == "/elsewhere/state"
    with pytest.raises(SystemExit):
        mac_launchd.main(["plist", "everything"])


def _git_bash(script: Path, *args: str, env: dict, stdin: str = "") -> subprocess.CompletedProcess:
    return subprocess.run([str(BASH), script.as_posix(), *args], input=stdin.encode(), capture_output=True,
                          env=env, timeout=60)


needs_bash = pytest.mark.skipif(not BASH.is_file(), reason="bash not found")


@needs_bash
def test_launch_agents_dry_run_says_what_it_would_do(mac_home):
    env = dict(os.environ, HOME=str(mac_home), MUSEGADGET_PYTHON=Path(sys.executable).as_posix())
    script = ROOT / "deploy" / "macos" / "launch-agents.sh"
    done = _git_bash(script, "install", "all", "--dry-run", env=env)
    out = done.stdout.decode("utf-8", "replace")
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    assert "+ launchctl bootstrap gui/" in out and "local.musegadget.gadget.plist" in out
    assert out.index("local.musegadget.frontdesk") < out.index("local.musegadget.gadget")
    assert "<key>KeepAlive</key>" in out and "<string>--serve</string>" in out
    assert not (mac_home / "Library" / "LaunchAgents" / "local.musegadget.gadget.plist").exists()
    done = _git_bash(script, "uninstall", "gadget", "--dry-run", env=env)
    out = done.stdout.decode("utf-8", "replace")
    assert "+ launchctl bootout gui/" in out and "local.musegadget.gadget" in out and "frontdesk" not in out
    assert _git_bash(script, "remove", env=env).returncode == 2


@needs_bash
def test_set_token_keeps_only_a_valid_token(tmp_path):
    script = ROOT / "deploy" / "macos" / "set-token.sh"
    state = tmp_path / "state"
    state.mkdir()
    env = dict(os.environ, MUSEGADGET_STATE_DIR=state.as_posix())
    good = "mgst_" + "A" * 42 + "w"
    done = _git_bash(script, env=env, stdin=good + "\r\n")
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    assert (state / "sdk_token").read_text() == good
    assert good not in done.stdout.decode() + done.stderr.decode()          # never shown
    done = _git_bash(script, env=env, stdin="mgst_short\n")
    assert done.returncode == 1 and (state / "sdk_token").read_text() == good
    assert not [p for p in state.iterdir() if p.name != "sdk_token"]       # no temp file left


@needs_bash
def test_mac_shell_scripts_parse():
    for script in [ROOT / "musegadget-mac.sh", *sorted((ROOT / "deploy" / "macos").rglob("*.sh"))]:
        assert b"\r" not in script.read_bytes(), script
        assert subprocess.run([str(BASH), "-n", script.as_posix()]).returncode == 0, script
