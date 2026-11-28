"""The upstream trust-store check, for macOS.

Upstream (vendor/musegadget/tls.py) refuses to connect while the system trust
store can't be read or still trusts a compromised root, and warns for retired
ones. It reads OpenSSL's default CA file and directory. On macOS that is not a
dependable "system trust store":

* the python.org installer's Python has its own OpenSSL and no certificates
  until "Install Certificates.command" is run (python.org's macOS ReadMe);
* the Python uv installs (python-build-standalone) has its own OpenSSL too,
  and what its default paths hold on a Mac is not documented;
* macOS's own trust (Keychain Access) is not read by OpenSSL at all.

So this picks ONE PEM file, checks exactly the certificates in it with
upstream's own rules, and makes the connections trust exactly those:

  1. SSL_CERT_FILE, if the owner set it (as OpenSSL itself would honour it)
  2. OpenSSL's default CA file for this Python, if it exists
  3. /etc/ssl/cert.pem, the PEM bundle that ships with macOS

* no readable file / no usable certificate -> refuse to connect (as upstream)
* a compromised root is in it               -> refuse to connect (as upstream)
* a retired root is in it                   -> warn (as upstream), and also
                                               leave it out of what is trusted

The context is ``ssl.create_default_context(cadata=...)``: Python's defaults
(hostname check, CERT_REQUIRED, ...) exactly as upstream's
``create_default_context()``, but no default paths are loaded, so nothing
unchecked is trusted.
"""

from __future__ import annotations

import logging
import os
import ssl
import threading
from pathlib import Path

log = logging.getLogger(__name__)

MACOS_BUNDLE = Path("/etc/ssl/cert.pem")
_lock = threading.Lock()
_context: ssl.SSLContext | None = None
_excluded: list[str] = []
_source: Path | None = None


def candidates() -> list[tuple[Path, str]]:
    """Where the CA file may be, in order, with where each came from."""
    found: list[tuple[Path, str]] = []
    if os.environ.get("SSL_CERT_FILE"):
        found.append((Path(os.environ["SSL_CERT_FILE"]), "SSL_CERT_FILE"))
        return found                       # the owner's choice: nothing else is tried
    default = ssl.get_default_verify_paths()
    for path in (default.cafile, default.openssl_cafile):
        if path:
            found.append((Path(path), "Python's OpenSSL default"))
    found.append((MACOS_BUNDLE, "macOS /etc/ssl/cert.pem"))
    return found


def ca_file() -> tuple[Path, str] | None:
    """The CA file that will be used, or None if there is none."""
    for path, origin in candidates():
        if path.is_file():
            return path, origin
    return None


def _store_certificates() -> list[bytes] | None:
    """DER certificates of the chosen CA file, or None if it can't be read."""
    global _source
    chosen = ca_file()
    if chosen is None:
        return None
    path, _origin = chosen
    store = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    try:
        store.load_verify_locations(cafile=str(path))
    except (OSError, ssl.SSLError):
        return None
    certs = store.get_ca_certs(binary_form=True)
    _source = path
    return list(certs) or None


def check_trust_store() -> list[str] | None:
    """Replacement for ``tls.check_trust_store``: distrusted roots in the CA file, or None."""
    from musegadget import tls

    certs = _store_certificates()
    if certs is None:
        return None
    return sorted({name for der in certs if (name := tls.distrusted_name(der))})


def _build() -> ssl.SSLContext | None:
    global _context, _excluded
    from musegadget import tls

    with _lock:
        if _context is not None:
            return _context
        certs = _store_certificates()
        if certs is None:
            return None
        kept, excluded = [], set()
        for der in certs:
            name = tls.distrusted_name(der)
            if name:
                excluded.add(name)
            else:
                kept.append(der)
        if not kept:
            return None
        context = ssl.create_default_context(cadata=b"".join(kept))
        # as win_tls: an intermediate in the bundle must never act as a trust anchor
        context.verify_flags &= ~getattr(ssl, "VERIFY_X509_PARTIAL_CHAIN", 0)
        _excluded = sorted(excluded)
        _context = context
        return context


def client_context() -> ssl.SSLContext:
    """Replacement for ``tls.client_context``: upstream's refusal rules, then the filtered file."""
    from musegadget import tls

    problem = tls.trust_store_problem()          # upstream's own rule, on the chosen file
    if problem is not None:
        where = f" ({_source})" if _source else ""
        raise tls.TrustStoreError(f"musegadget won't connect: {problem}{where}; update macOS, or point "
                                  "SSL_CERT_FILE at a CA bundle without it, then restart the service.")
    warning = tls.trust_store_warning()
    if warning is not None:
        log.warning("%s; it is left out of what this service trusts.", warning)
    context = _build()
    if context is None:
        raise tls.TrustStoreError("musegadget won't connect: no readable CA file "
                                  "(SSL_CERT_FILE, Python's default, /etc/ssl/cert.pem).")
    return context


def excluded_roots() -> list[str]:
    _build()
    return list(_excluded)


def reset_for_tests() -> None:
    global _context, _excluded, _source
    with _lock:
        _context, _excluded, _source = None, [], None
