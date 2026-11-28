"""SSL/TLS CA bundle discovery for SteamOS and embedded Decky Python runtimes."""

from __future__ import annotations

import os
import ssl
from pathlib import Path

SYSTEM_CA_BUNDLES = (
    "/etc/ssl/certs/ca-certificates.crt",
    "/etc/ca-certificates/extracted/tls-ca-bundle.pem",
    "/etc/pki/tls/certs/ca-bundle.crt",
    "/etc/ssl/ca-bundle.pem",
    "/etc/ssl/cert.pem",
)


def find_ca_bundle() -> str | None:
    """Return the first valid CA bundle file path, or None if none is found."""
    env_bundle = os.environ.get("SSL_CERT_FILE", "").strip()
    if env_bundle and Path(env_bundle).is_file():
        return env_bundle

    try:
        import certifi  # type: ignore

        certifi_bundle = certifi.where()
        if certifi_bundle and Path(certifi_bundle).is_file():
            return str(certifi_bundle)
    except Exception:
        pass

    for candidate in SYSTEM_CA_BUNDLES:
        if Path(candidate).is_file():
            return candidate

    return None


def create_verified_ssl_context() -> ssl.SSLContext:
    """Create a verified SSLContext using an explicit CA bundle when available."""
    bundle = find_ca_bundle()
    if bundle is not None:
        return ssl.create_default_context(cafile=bundle)
    return ssl.create_default_context()
