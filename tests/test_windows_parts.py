"""The Windows stand-ins: trust store check, boot id / process check."""

from __future__ import annotations

import base64
import os
import re
import ssl
import subprocess
import sys
import time
from pathlib import Path

import pytest

from musegadget import error_report, tls

from gadget import win_proc, win_tls

# A copy of upstream/sdk/linux/tests/vectors/distrusted_roots.pem (public certificates, see its header).
UPSTREAM_PEM = Path(__file__).resolve().parent / "vectors" / "distrusted_roots.pem"


def pem_ders(path: Path) -> list[bytes]:
    blocks = re.findall(r"-----BEGIN CERTIFICATE-----(.*?)-----END CERTIFICATE-----", path.read_text(), re.S)
    return [base64.b64decode("".join(b.split())) for b in blocks]


@pytest.fixture(autouse=True)
def fresh_context():
    win_tls.reset_for_tests()
    yield
    win_tls.reset_for_tests()


def test_upstream_check_is_replaced_and_this_pc_passes():
    assert tls.check_trust_store is win_tls.check_trust_store
    assert tls.client_context is win_tls.client_context
    assert tls.trust_store_problem() is None
    context = tls.client_context()
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
    assert len(context.get_ca_certs()) > 10


def _named(ders, wanted):
    return [d for d in ders if tls.distrusted_name(d) in wanted]


@pytest.mark.skipif(not UPSTREAM_PEM.exists(), reason="upstream test vectors not present")
def test_a_trusted_compromised_root_refuses_to_connect_as_upstream(monkeypatch):
    bad = _named(pem_ders(UPSTREAM_PEM), {"Comodo AAA Services root"})
    assert bad
    real = win_tls._store_certificates()
    monkeypatch.setattr(win_tls, "_store_certificates", lambda: real + bad)
    assert tls.trust_store_problem() == "the system trust store still trusts Comodo AAA Services root"
    with pytest.raises(tls.TrustStoreError):
        tls.client_context()


@pytest.mark.skipif(not UPSTREAM_PEM.exists(), reason="upstream test vectors not present")
def test_a_retired_root_warns_and_is_left_out(monkeypatch, caplog):
    retired = _named(pem_ders(UPSTREAM_PEM), {"emSign Root CA - C1", "emSign ECC Root CA - C3"})
    assert retired
    real = win_tls._store_certificates()
    monkeypatch.setattr(win_tls, "_store_certificates", lambda: real + retired)
    assert tls.trust_store_problem() is None
    context = tls.client_context()
    assert not any(tls.distrusted_name(d) for d in context.get_ca_certs(binary_form=True))
    assert "which Mozilla has retired" in caplog.text


def test_only_certificates_trusted_for_tls_servers_count(monkeypatch):
    der = win_tls._store_certificates()[0]
    code_signing_only = {"1.3.6.1.5.5.7.3.3"}
    monkeypatch.setattr(ssl, "enum_certificates", lambda store: [(der, "x509_asn", code_signing_only)])
    assert win_tls._store_certificates() is None
    monkeypatch.setattr(ssl, "enum_certificates", lambda store: [(der, "x509_asn", {ssl.Purpose.SERVER_AUTH.oid})])
    assert win_tls._store_certificates() == [der]        # the ROOT store only


def test_context_keeps_pythons_defaults():
    context = tls.client_context()
    default = ssl.create_default_context()
    assert context.options == default.options
    assert context.verify_flags == default.verify_flags & ~ssl.VERIFY_X509_PARTIAL_CHAIN
    assert context.minimum_version == default.minimum_version


def test_unreadable_store_refuses_to_connect(monkeypatch):
    monkeypatch.setattr(win_tls, "_store_certificates", lambda: None)
    assert tls.trust_store_problem() == "can't read the system trust store"
    with pytest.raises(tls.TrustStoreError):
        tls.client_context()


def test_is_running_never_ends_the_process():
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"])
    try:
        assert error_report._is_running is win_proc.is_running
        assert win_proc.is_running(child.pid) is True
        time.sleep(0.5)
        assert child.poll() is None           # upstream's os.kill(pid, 0) would have ended it
    finally:
        child.kill()
        child.wait()
    assert win_proc.is_running(child.pid) is False
    assert win_proc.is_running(os.getpid()) is True


def test_boot_id_is_stable():
    first = win_proc.boot_id()
    assert first.startswith("win-") and win_proc.boot_id() == first
    assert error_report._boot_id is win_proc.boot_id


def test_a_killed_run_is_reported_once_on_windows(env):
    from musegadget import config

    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    config.save_json(error_report.RECORD_FILE, {"run": {
        "boot_id": win_proc.boot_id(), "pid": dead.pid, "version": "0.1.0", "count": 0}})
    with error_report.watch_run("0.1.0"):
        report = error_report.pending_message()
    assert report["report"]["reason"] == "unclean_exit"
    alive = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"])
    try:
        config.save_json(error_report.RECORD_FILE, {"run": {
            "boot_id": win_proc.boot_id(), "pid": alive.pid, "version": "0.1.0", "count": 0}})
        with error_report.watch_run("0.1.0"):
            assert error_report.pending_message() is None     # another run still holds this state
        assert alive.poll() is None                            # and it was not ended by the check
    finally:
        alive.kill()
        alive.wait()
