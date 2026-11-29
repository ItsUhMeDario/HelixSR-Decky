#!/usr/bin/env python3
"""Verify that a packaged HelixSR-Decky release zip matches Decky Loader requirements."""

from __future__ import annotations

import json
import struct
import sys
import zipfile
from pathlib import Path

REQUIRED_FILES = (
    "plugin.json",
    "package.json",
    "main.py",
    "LICENSE",
    "README.md",
    "dist/index.js",
    "bin/HelixSRDeckyBridge.asi",
    "py_modules/helixsr_decky/__init__.py",
    "py_modules/helixsr_decky/constants.py",
    "py_modules/helixsr_decky/ssl_utils.py",
    "py_modules/helixsr_decky/release_manager.py",
    "py_modules/helixsr_decky/setup_runner.py",
    "py_modules/helixsr_decky/steam_apps.py",
    "py_modules/helixsr_decky/ini_manager.py",
    "py_modules/helixsr_decky/live_bridge.py",
    "py_modules/helixsr_decky/reframework.py",
)

FORBIDDEN_SUBSTRINGS = (
    "__pycache__/",
    ".pyc",
    "node_modules/",
    ".git/",
    ".agents/",
    ".cursor/",
    ".github/",
)

FORBIDDEN_ROOT_PREFIXES = (
    "tests/",
    "src/",
    "releases/",
)

MIN_LICENSE_BYTES = 30_000


def _verify_pe32_plus_x64(data: bytes) -> None:
    if len(data) < 0x100 or data[:2] != b"MZ":
        raise ValueError("HelixSRDeckyBridge.asi is missing MZ DOS header")
    (e_lfanew,) = struct.unpack_from("<I", data, 0x3C)
    if e_lfanew + 0x18 + 2 > len(data):
        raise ValueError("HelixSRDeckyBridge.asi has invalid e_lfanew offset")
    if data[e_lfanew : e_lfanew + 4] != b"PE\x00\x00":
        raise ValueError("HelixSRDeckyBridge.asi is missing PE signature")
    (machine,) = struct.unpack_from("<H", data, e_lfanew + 4)
    if machine != 0x8664:
        raise ValueError(f"HelixSRDeckyBridge.asi expected x86_64 machine 0x8664, got 0x{machine:04x}")
    (opt_magic,) = struct.unpack_from("<H", data, e_lfanew + 24)
    if opt_magic != 0x020B:
        raise ValueError(f"HelixSRDeckyBridge.asi expected PE32+ magic 0x020B, got 0x{opt_magic:04x}")


def verify_plugin_zip(zip_path: Path, plugin_json_path: Path | None = None) -> list[str]:
    """Validate structure, metadata, PE32+ binary, and forbidden entries in zip_path."""
    if not zip_path.is_file():
        raise FileNotFoundError(f"Zip archive not found: {zip_path}")

    root_dir = Path(__file__).resolve().parent.parent
    pjson = plugin_json_path or (root_dir / "plugin.json")
    plugin_meta = json.loads(pjson.read_text(encoding="utf-8"))
    plugin_name = str(plugin_meta.get("name") or "").strip()
    if not plugin_name:
        raise ValueError("Root plugin.json is missing 'name'")

    prefix = f"{plugin_name}/"

    with zipfile.ZipFile(zip_path, "r") as zf:
        names = zf.namelist()
        if not names:
            raise ValueError("Zip archive is empty")

        for name in names:
            parts = Path(name).parts
            if name.startswith("/") or ".." in parts:
                raise ValueError(f"Unsafe zip member path: {name!r}")
            if not name.startswith(prefix):
                raise ValueError(f"Zip member {name!r} does not start with {prefix!r}")
            rel = name[len(prefix) :]
            for bad in FORBIDDEN_SUBSTRINGS:
                if bad in rel:
                    raise ValueError(f"Forbidden path segment {bad!r} found in {name!r}")
            for bad_prefix in FORBIDDEN_ROOT_PREFIXES:
                if rel.startswith(bad_prefix):
                    raise ValueError(f"Forbidden directory {bad_prefix!r} found in {name!r}")

        name_set = set(names)
        for req in REQUIRED_FILES:
            full = f"{prefix}{req}"
            if full not in name_set:
                raise ValueError(f"Missing required file in zip: {full}")
            info = zf.getinfo(full)
            if info.file_size <= 0:
                raise ValueError(f"Required file is empty in zip: {full}")

        license_bytes = zf.read(f"{prefix}LICENSE")
        if len(license_bytes) < MIN_LICENSE_BYTES:
            raise ValueError(
                f"LICENSE in zip is too short ({len(license_bytes)} bytes; expected full GPL-3.0 >= {MIN_LICENSE_BYTES})"
            )

        for json_rel in ("plugin.json", "package.json"):
            json.loads(zf.read(f"{prefix}{json_rel}").decode("utf-8"))

        asi_bytes = zf.read(f"{prefix}bin/HelixSRDeckyBridge.asi")
        _verify_pe32_plus_x64(asi_bytes)

        return names


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    target = Path(args[0]) if args else Path("HelixSR-Decky.zip")
    try:
        entries = verify_plugin_zip(target)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(f"Verified {target} ({len(entries)} zip entries, valid Decky plugin layout & PE32+ ASI)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
