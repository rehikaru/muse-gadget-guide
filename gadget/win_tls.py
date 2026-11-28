"""The upstream trust-store check, for the Windows certificate stores.

Upstream (vendor/musegadget/tls.py) refuses to connect while the system trust
store can't be read or still trusts a compromised root, and warns for retired
ones. This module re-implements that rule from upstream's tls.py for Windows
(upstream's own code reads OpenSSL's CA file and directory, which Windows
Python doesn't have); it calls upstream's ``tls.distrusted_name`` and its
lists unchanged.

Only the Windows ``ROOT`` store, certificates trusted for TLS server
authentication, becomes trust anchors. Python's own
``SSLContext.load_default_certs`` also loads the ``CA`` store (intermediate
certificates), and Python 3.13+ sets ``VERIFY_X509_PARTIAL_CHAIN``: together
they would let an intermediate act as a trust anchor, so a chain could end at
an intermediate issued by a distrusted root and upstream's exclusion would not
hold. So the ``CA`` store is not loaded and ``VERIFY_X509_PARTIAL_CHAIN`` is
cleared; every chain must end at a ``ROOT`` certificate. Upstream's rules,
applied to the ``ROOT`` store:

* the store can't be read          -> refuse to connect (as upstream)
* a compromised root is trusted    -> refuse to connect (as upstream); the owner
                                      removes it from Windows' trust, then restarts
* a retired root is trusted        -> warn (as upstream), and additionally leave
                                      it out of what the connections trust

The connections' context is ``ssl.create_default_context(cadata=...)``, so it
keeps Python's defaults (hostname check, CERT_REQUIRED, OP_NO_COMPRESSION,
VERIFY_X509_STRICT) as upstream's ``create_default_context()``, except that
``VERIFY_X509_PARTIAL_CHAIN`` is cleared (above).
"""

from __future__ import annotations

import logging
import ssl
import threading

log = logging.getLogger(__name__)

STORES = ("ROOT",)           # never "CA": intermediates must not be trust anchors
_lock = threading.Lock()
_context: ssl.SSLContext | None = None
_excluded: list[str] = []


def _trusted_for_tls(trust) -> bool:
    # The same rule as CPython's SSLContext._load_windows_store_certs.
    return trust is True or (isinstance(trust, (set, frozenset)) and ssl.Purpose.SERVER_AUTH.oid in trust)


def _store_certificates() -> list[bytes] | None:
    """DER certificates of the Windows stores Python trusts for TLS servers, or None if unreadable."""
    enum = getattr(ssl, "enum_certificates", None)
    if enum is None:
        return None
    found: list[bytes] = []
    try:
        for store in STORES:
            for der, encoding, trust in enum(store):
                if encoding == "x509_asn" and _trusted_for_tls(trust):
                    found.append(bytes(der))
    except OSError:
        return None
    return found or None


def check_trust_store() -> list[str] | None:
    """Replacement for ``tls.check_trust_store``: distrusted roots the Windows stores trust, or None."""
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
        usable = []
        for der in kept:
            probe = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            try:
                probe.load_verify_locations(cadata=der)
                usable.append(der)
            except (ssl.SSLError, ValueError):
                continue     # a certificate OpenSSL can't load can't be trusted by it either
        if not usable:
            return None
        context = ssl.create_default_context(cadata=b"".join(usable))
        context.verify_flags &= ~getattr(ssl, "VERIFY_X509_PARTIAL_CHAIN", 0)
        _excluded = sorted(excluded)
        _context = context
        return context


def client_context() -> ssl.SSLContext:
    """Replacement for ``tls.client_context``: upstream's refusal rules, then the filtered stores."""
    from musegadget import tls

    problem = tls.trust_store_problem()          # upstream's own rule, on the Windows stores
    if problem is not None:
        raise tls.TrustStoreError(f"musegadget won't connect: {problem}; remove it from Windows' "
                                  "trusted roots (certmgr.msc), then restart the service.")
    warning = tls.trust_store_warning()
    if warning is not None:
        log.warning("%s; it is left out of what this service trusts.", warning)
    context = _build()
    if context is None:
        raise tls.TrustStoreError("musegadget won't connect: can't read the Windows certificate store.")
    return context


def excluded_roots() -> list[str]:
    _build()
    return list(_excluded)


def reset_for_tests() -> None:
    global _context, _excluded
    with _lock:
        _context, _excluded = None, []
