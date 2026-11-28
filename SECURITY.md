# Security Policy

## Supported Versions

| Version | Supported |
| ------- | --------- |
| `0.1.x` | Yes       |

## Reporting a Vulnerability

If you discover a security issue in HelixSR-Decky (for example, archive extraction traversal, command injection in setup/bridge helpers, or unsafe privilege handling), please open a private security advisory on GitHub or contact the maintainers directly rather than posting exploit details in a public issue.

## Built-In Security & Integrity Controls

- **Verified TLS Only:** All GitHub release metadata and archive downloads use `ssl_utils.create_verified_ssl_context()` with explicit CA bundle discovery; `ssl.CERT_NONE` is never used.
- **Mandatory Checksum Verification:** Downloaded HelixSR release archives are verified against upstream `SHA256SUMS.txt` before extraction.
- **Zip-Slip Protection:** Archive extraction validates every member path against path traversal (`..` or absolute paths) before writing to disk.
- **PE & Callsite Verification:** `HelixSRDeckyBridge.asi` verifies `OptiScaler.dll` PE headers (`TimeDateStamp`, `SizeOfImage`) and the `RenderMenu` callsite bytes before installing its hook, falling back safely to INI-only mode on version mismatch.
- **Anti-Cheat Awareness:** Game inspection surfaces anti-cheat detections in the QAM UI to warn users before injecting DLLs into online multiplayer titles.
