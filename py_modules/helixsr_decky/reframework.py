"""Verified REFramework (dinput8.dll) installer and remover for RE Engine titles."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import struct
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

from .setup_runner import _chown_tree_if_root, _resolve_target_user
from .ssl_utils import create_verified_ssl_context
from .steam_apps import is_game_running_or_updating

REFRAMEWORK_LATEST_URL = (
    "https://api.github.com/repos/praydog/REFramework-nightly/releases/latest"
)
USER_AGENT = "HelixSR-Decky/1.0"
MAX_METADATA_BYTES = 1 << 20
MAX_ARCHIVE_BYTES = 64 << 20
MAX_DLL_BYTES = 96 << 20
MAX_ZIP_ENTRIES = 64

_DIGEST_RE = re.compile(r"^sha256:([0-9a-fA-F]{64})$")


def verify_pe_x64_dll(data: bytes) -> bool:
    """Return True if data has a valid PE32+ x86-64 DLL header."""
    if len(data) < 0x100 or data[:2] != b"MZ":
        return False
    (e_lfanew,) = struct.unpack_from("<I", data, 0x3C)
    if e_lfanew <= 0 or e_lfanew + 0x18 + 2 > len(data):
        return False
    if data[e_lfanew : e_lfanew + 4] != b"PE\x00\x00":
        return False
    (machine,) = struct.unpack_from("<H", data, e_lfanew + 4)
    (characteristics,) = struct.unpack_from("<H", data, e_lfanew + 22)
    (opt_magic,) = struct.unpack_from("<H", data, e_lfanew + 24)
    return machine == 0x8664 and opt_magic == 0x020B and bool(characteristics & 0x2000)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest().lower()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower()


def _manifests_path(settings_dir: Path) -> Path:
    return settings_dir / "reframework_manifests.json"


def _load_manifests(settings_dir: Path) -> dict[str, dict[str, Any]]:
    path = _manifests_path(settings_dir)
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return {str(k): v for k, v in raw.items() if isinstance(v, dict)}
    except (OSError, json.JSONDecodeError):
        pass
    return {}


def _save_manifests(settings_dir: Path, data: dict[str, dict[str, Any]]) -> None:
    path = _manifests_path(settings_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
            fh.write("\n")
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _manifest_key(exe_dir: Path) -> str:
    try:
        return str(exe_dir.resolve())
    except OSError:
        return str(exe_dir)


def _http_get_bytes(url: str, max_bytes: int, timeout: int = 30) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/vnd.github+json",
        },
    )
    with urllib.request.urlopen(
        req, timeout=timeout, context=create_verified_ssl_context()
    ) as resp:
        data = resp.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise RuntimeError(f"Download exceeded {max_bytes} byte safety limit")
    return data


def _extract_dinput8_from_zip(zip_bytes: bytes) -> tuple[bytes, str | None]:
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        infos = zf.infolist()
        if len(infos) > MAX_ZIP_ENTRIES:
            raise RuntimeError("REFramework archive contains unexpectedly many entries")

        dll_bytes: bytes | None = None
        revision: str | None = None

        for info in infos:
            if info.is_dir():
                continue
            member = Path(info.filename)
            if member.is_absolute() or ".." in member.parts:
                raise RuntimeError(f"Unsafe zip member path: {info.filename!r}")
            name_low = member.name.lower()
            if name_low == "dinput8.dll":
                if info.file_size <= 0 or info.file_size > MAX_DLL_BYTES:
                    raise RuntimeError("REFramework dinput8.dll size out of bounds")
                dll_bytes = zf.read(info)
            elif name_low == "reframework_revision.txt" and info.file_size <= 4096:
                revision = zf.read(info).decode("utf-8", errors="replace").strip()

        if dll_bytes is None:
            raise RuntimeError("dinput8.dll not found in REFramework.zip")
        if not verify_pe_x64_dll(dll_bytes):
            raise RuntimeError("REFramework dinput8.dll is not a valid PE32+ x86-64 DLL")
        return dll_bytes, revision


def get_reframework_status(
    exe_dir: Path | str | None,
    settings_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Inspect REFramework dinput8.dll presence and ownership in exe_dir."""
    if not exe_dir:
        return {
            "state": "absent",
            "present": False,
            "managed": False,
            "tag": None,
            "dll_path": None,
        }

    exe_path = Path(exe_dir)
    dll_path = exe_path / "dinput8.dll"
    manifests = _load_manifests(Path(settings_dir)) if settings_dir else {}
    rec = manifests.get(_manifest_key(exe_path))

    if not dll_path.exists():
        return {
            "state": "absent",
            "present": False,
            "managed": False,
            "tag": rec.get("tag") if rec else None,
            "dll_path": str(dll_path),
        }

    if rec and isinstance(rec.get("sha256"), str):
        try:
            current_sha = _sha256_file(dll_path)
        except OSError:
            current_sha = ""
        if current_sha and current_sha == rec["sha256"].lower():
            return {
                "state": "installed",
                "present": True,
                "managed": True,
                "tag": rec.get("tag"),
                "dll_path": str(dll_path),
            }
        return {
            "state": "modified",
            "present": True,
            "managed": False,
            "tag": rec.get("tag"),
            "dll_path": str(dll_path),
        }

    return {
        "state": "external",
        "present": True,
        "managed": False,
        "tag": None,
        "dll_path": str(dll_path),
    }


def install_reframework(
    exe_dir: Path | str,
    runtime_dir: Path | str,
    settings_dir: Path | str,
    app_id: int = 0,
) -> dict[str, Any]:
    """Download, verify, and install REFramework dinput8.dll into exe_dir."""
    exe_path = Path(exe_dir)
    runtime_path = Path(runtime_dir)
    settings_path = Path(settings_dir)

    busy, reason = is_game_running_or_updating(app_id, exe_path)
    if busy:
        raise RuntimeError(
            reason or "Game is currently running or updating. Close the game before modifying REFramework."
        )

    if not exe_path.is_dir() or exe_path.is_symlink():
        raise RuntimeError(f"Invalid game executable directory: {exe_path}")

    current = get_reframework_status(exe_path, settings_path)
    if current["state"] in ("external", "modified"):
        raise RuntimeError(
            "An existing unmanaged or user-modified dinput8.dll is already present; "
            "HelixSR-Decky will not overwrite it."
        )

    meta_raw = _http_get_bytes(REFRAMEWORK_LATEST_URL, MAX_METADATA_BYTES, timeout=20)
    release = json.loads(meta_raw.decode("utf-8"))
    if not isinstance(release, dict) or release.get("draft"):
        raise RuntimeError("Invalid REFramework release metadata")

    tag = str(release.get("tag_name") or "").strip()
    if not tag:
        raise RuntimeError("REFramework release is missing tag_name")

    assets = release.get("assets") or []
    zip_asset = next(
        (
            a
            for a in assets
            if isinstance(a, dict)
            and str(a.get("name") or "").lower() == "reframework.zip"
        ),
        None,
    )
    if zip_asset is None:
        raise RuntimeError("REFramework.zip asset not found in latest release")

    zip_url = str(zip_asset.get("browser_download_url") or "").strip()
    if not zip_url.startswith("https://"):
        raise RuntimeError("REFramework.zip download URL is invalid")

    asset_size = int(zip_asset.get("size") or 0)
    if asset_size > MAX_ARCHIVE_BYTES:
        raise RuntimeError("REFramework.zip exceeds 64 MiB limit")

    digest_match = _DIGEST_RE.match(str(zip_asset.get("digest") or "").strip())
    expected_zip_sha = digest_match.group(1).lower() if digest_match else None

    safe_tag = re.sub(r"[^A-Za-z0-9._-]+", "_", tag)
    cached_dll = runtime_path / "cache" / "reframework" / safe_tag / "dinput8.dll"

    if cached_dll.is_file():
        dll_bytes = cached_dll.read_bytes()
        if not verify_pe_x64_dll(dll_bytes):
            cached_dll.unlink(missing_ok=True)
            dll_bytes = b""
    else:
        dll_bytes = b""

    uid, gid, _, _ = _resolve_target_user()

    if not dll_bytes:
        zip_bytes = _http_get_bytes(zip_url, MAX_ARCHIVE_BYTES, timeout=60)
        if expected_zip_sha is not None and _sha256_bytes(zip_bytes) != expected_zip_sha:
            raise RuntimeError("REFramework.zip SHA-256 checksum mismatch")
        dll_bytes, _ = _extract_dinput8_from_zip(zip_bytes)
        cached_dll.parent.mkdir(parents=True, exist_ok=True)
        cached_dll.write_bytes(dll_bytes)
        _chown_tree_if_root(cached_dll.parent, uid, gid)

    dll_path = exe_path / "dinput8.dll"
    dll_sha = _sha256_bytes(dll_bytes)

    if current["state"] == "absent":
        fd = os.open(str(dll_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(dll_bytes)
        except Exception:
            dll_path.unlink(missing_ok=True)
            raise
    else:
        tmp_fd, tmp_name = tempfile.mkstemp(
            prefix=".dinput8.dll.", suffix=".tmp", dir=str(exe_path)
        )
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(tmp_fd, "wb") as fh:
                fh.write(dll_bytes)
            os.replace(tmp_path, dll_path)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise

    _chown_tree_if_root(dll_path, uid, gid)

    manifests = _load_manifests(settings_path)
    manifests[_manifest_key(exe_path)] = {
        "exe_dir": str(exe_path),
        "tag": tag,
        "sha256": dll_sha,
        "updated_at": time.time(),
    }
    _save_manifests(settings_path, manifests)

    return {
        "ok": True,
        "message": f"Installed REFramework ({tag}) dinput8.dll",
        "reframework": get_reframework_status(exe_path, settings_path),
    }


def remove_reframework(
    exe_dir: Path | str,
    settings_dir: Path | str,
    app_id: int = 0,
) -> dict[str, Any]:
    """Remove plugin-managed dinput8.dll if its SHA-256 still matches the manifest."""
    exe_path = Path(exe_dir)
    settings_path = Path(settings_dir)

    busy, reason = is_game_running_or_updating(app_id, exe_path)
    if busy:
        raise RuntimeError(
            reason or "Game is currently running or updating. Close the game before modifying REFramework."
        )

    status = get_reframework_status(exe_path, settings_path)
    dll_path = exe_path / "dinput8.dll"

    if status["state"] in ("external", "modified"):
        raise RuntimeError(
            "dinput8.dll was not installed by HelixSR-Decky or was modified externally; "
            "leaving it untouched."
        )

    if status["state"] == "installed" and dll_path.exists():
        dll_path.unlink()

    manifests = _load_manifests(settings_path)
    if manifests.pop(_manifest_key(exe_path), None) is not None:
        _save_manifests(settings_path, manifests)

    return {
        "ok": True,
        "message": "Removed REFramework dinput8.dll",
        "reframework": get_reframework_status(exe_path, settings_path),
    }
