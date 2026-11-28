"""Unit tests for scripts/verify_zip.py."""

from __future__ import annotations

import json
import struct
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT_DIR / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from verify_zip import REQUIRED_FILES, verify_plugin_zip  # noqa: E402


def _make_minimal_pe32_plus() -> bytes:
    buf = bytearray(0x180)
    buf[0:2] = b"MZ"
    struct.pack_into("<I", buf, 0x3C, 0x80)
    buf[0x80:0x84] = b"PE\x00\x00"
    struct.pack_into("<H", buf, 0x84, 0x8664)  # x86_64
    struct.pack_into("<H", buf, 0x98, 0x020B)  # PE32+
    return bytes(buf)


def _write_test_zip(
    zip_path: Path,
    *,
    skip_files: set[str] | None = None,
    extra_entries: dict[str, bytes] | None = None,
    license_bytes: bytes | None = None,
    asi_bytes: bytes | None = None,
) -> None:
    skip = skip_files or set()
    with zipfile.ZipFile(zip_path, "w") as zf:
        for rel in REQUIRED_FILES:
            if rel in skip:
                continue
            if rel == "plugin.json":
                payload = json.dumps({"name": "HelixSR"}).encode("utf-8")
            elif rel == "package.json":
                payload = json.dumps({"name": "helixsr-decky", "version": "0.1.0"}).encode("utf-8")
            elif rel == "LICENSE":
                payload = license_bytes if license_bytes is not None else (b"GPL3\n" * 7000)
            elif rel == "bin/HelixSRDeckyBridge.asi":
                payload = asi_bytes if asi_bytes is not None else _make_minimal_pe32_plus()
            else:
                payload = b"# placeholder\n"
            zf.writestr(f"HelixSR/{rel}", payload)
        for rel, payload in (extra_entries or {}).items():
            zf.writestr(rel, payload)


class TestVerifyZip(unittest.TestCase):
    """Validate Decky release zip checks."""

    def test_valid_zip_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            zip_path = Path(tmp) / "valid.zip"
            _write_test_zip(zip_path)
            entries = verify_plugin_zip(zip_path, ROOT_DIR / "plugin.json")
            self.assertEqual(len(entries), len(REQUIRED_FILES))

    def test_rejects_pycache_and_missing_dist_and_bad_license_and_bad_pe(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)

            bad_cache = tmp_dir / "pycache.zip"
            _write_test_zip(bad_cache, extra_entries={"HelixSR/py_modules/__pycache__/x.pyc": b"0"})
            with self.assertRaises(ValueError):
                verify_plugin_zip(bad_cache, ROOT_DIR / "plugin.json")

            missing_dist = tmp_dir / "missing_dist.zip"
            _write_test_zip(missing_dist, skip_files={"dist/index.js"})
            with self.assertRaises(ValueError):
                verify_plugin_zip(missing_dist, ROOT_DIR / "plugin.json")

            short_license = tmp_dir / "short_license.zip"
            _write_test_zip(short_license, license_bytes=b"short license")
            with self.assertRaises(ValueError):
                verify_plugin_zip(short_license, ROOT_DIR / "plugin.json")

            bad_pe = tmp_dir / "bad_pe.zip"
            _write_test_zip(bad_pe, asi_bytes=b"NOT_A_PE_FILE" * 30)
            with self.assertRaises(ValueError):
                verify_plugin_zip(bad_pe, ROOT_DIR / "plugin.json")


if __name__ == "__main__":
    unittest.main()
