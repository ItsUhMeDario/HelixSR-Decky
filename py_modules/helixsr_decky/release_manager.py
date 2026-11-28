"""GitHub release discovery, verification, and extraction for HelixSR."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Callable

from .constants import GITHUB_RELEASES_LATEST_URL
from .ssl_utils import create_verified_ssl_context

USER_AGENT = "HelixSR-Decky/0.1"
CACHE_TTL_SECONDS = 15 * 60
CHUNK_SIZE = 64 * 1024
DEFAULT_BUILD_OPTIONS: dict[str, bool] = {
    "build_preset_k": False,
    "no_fg": False,
    "vulkan": False,
    "rebuild": False,
}

ProgressCallback = Callable[[str, int, str], Any]


class ReleaseCancelledError(RuntimeError):
    """Raised when a release download or extraction is cancelled."""


def _is_cancelled(cancel_event: Any) -> bool:
    return cancel_event is not None and bool(cancel_event.is_set())


def _emit_progress(
    progress_cb: ProgressCallback | None,
    stage: str,
    percent: int,
    message: str,
) -> None:
    if progress_cb is not None:
        progress_cb(stage, max(0, min(100, int(percent))), message)


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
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


def _read_json_dict(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _sanitize_tag(tag: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", tag.strip())
    cleaned = cleaned.strip(".")
    if not cleaned:
        raise ValueError(f"Invalid release tag: {tag!r}")
    return cleaned


def _http_get_bytes(url: str, timeout: int = 20) -> bytes:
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
        return resp.read()


def _select_stable_release(payload: Any) -> dict[str, Any]:
    if isinstance(payload, list):
        for entry in payload:
            if (
                isinstance(entry, dict)
                and not entry.get("draft")
                and not entry.get("prerelease")
            ):
                return entry
        raise RuntimeError("No stable HelixSR release found in release list")

    if isinstance(payload, dict):
        if payload.get("draft") or payload.get("prerelease"):
            raise RuntimeError("Latest release entry is a draft or prerelease")
        return payload

    raise RuntimeError("Unexpected GitHub releases API response format")


def _is_helixsr_zip_asset(name: str) -> bool:
    low = name.lower()
    if not low.endswith(".zip"):
        return False
    if any(bad in low for bad in (".appimage", ".deb", ".exe", "desktop", "source")):
        return False
    return low.startswith("helixsr-")


def _find_release_assets(
    assets: list[dict[str, Any]],
) -> tuple[dict[str, Any], dict[str, Any]]:
    zip_asset: dict[str, Any] | None = None
    sha_asset: dict[str, Any] | None = None

    for asset in assets:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name") or "")
        low = name.lower()
        if low == "sha256sums.txt":
            sha_asset = asset
        elif zip_asset is None and _is_helixsr_zip_asset(name):
            zip_asset = asset

    if zip_asset is None:
        # Fallback: any non-desktop .zip asset if naming differs slightly
        for asset in assets:
            if not isinstance(asset, dict):
                continue
            name = str(asset.get("name") or "")
            low = name.lower()
            if low.endswith(".zip") and not any(
                bad in low for bad in ("desktop", ".appimage", ".deb", ".exe")
            ):
                zip_asset = asset
                break

    if zip_asset is None or not zip_asset.get("browser_download_url"):
        raise RuntimeError("No HelixSR-<ver>.zip asset found in stable release")

    if sha_asset is None or not sha_asset.get("browser_download_url"):
        raise RuntimeError("No SHA256SUMS.txt asset found in stable release")

    return zip_asset, sha_asset


def _parse_sha256sums(text: str, target_filename: str) -> str:
    target_base = Path(target_filename).name
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        match = re.match(r"^([0-9a-fA-F]{64})\s+[* ]?(.+)$", line)
        if not match:
            continue
        digest, fname = match.group(1).lower(), match.group(2).strip()
        if fname == target_filename or Path(fname).name == target_base:
            return digest
    raise RuntimeError(f"Checksum for {target_filename} not found in SHA256SUMS.txt")


def _safe_extract_zip(zip_path: Path, dest_dir: Path, cancel_event: Any = None) -> None:
    dest_resolved = dest_dir.resolve()
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            if _is_cancelled(cancel_event):
                raise ReleaseCancelledError("Release extraction cancelled")

            member_path = Path(info.filename)
            if member_path.is_absolute() or ".." in member_path.parts:
                raise RuntimeError(f"Unsafe zip member path: {info.filename!r}")

            target_path = (dest_dir / member_path).resolve()
            try:
                target_path.relative_to(dest_resolved)
            except ValueError as exc:
                raise RuntimeError(
                    f"Zip member escapes extraction directory: {info.filename!r}"
                ) from exc

            if info.is_dir():
                target_path.mkdir(parents=True, exist_ok=True)
                continue

            target_path.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, open(target_path, "wb") as dst:
                shutil.copyfileobj(src, dst, length=CHUNK_SIZE)


def _locate_release_root(extracted_dir: Path) -> Path:
    if (extracted_dir / "helixsr-setup.sh").is_file():
        return extracted_dir

    top_entries = [p for p in extracted_dir.iterdir() if p.name != "__MACOSX"]
    if len(top_entries) == 1 and top_entries[0].is_dir():
        candidate = top_entries[0]
        if (candidate / "helixsr-setup.sh").is_file():
            return candidate

    matches = sorted(
        extracted_dir.rglob("helixsr-setup.sh"),
        key=lambda p: len(p.parts),
    )
    if matches:
        return matches[0].parent

    raise RuntimeError("Extracted HelixSR archive does not contain helixsr-setup.sh")


def _make_executable(path: Path) -> None:
    try:
        mode = path.stat().st_mode
        path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    except OSError:
        pass


def _apply_release_permissions(release_dir: Path) -> None:
    for script in release_dir.rglob("*.sh"):
        if script.is_file():
            _make_executable(script)

    launch_synth = release_dir / "setup" / "lib" / "model" / "launch_synth"
    if launch_synth.is_file():
        _make_executable(launch_synth)


class ReleaseManager:
    """Manages cached metadata, download, SHA256 verification, and active HelixSR release."""

    def __init__(
        self,
        runtime_dir: Path | str,
        settings_dir: Path | str | None = None,
    ) -> None:
        self.runtime_dir = Path(runtime_dir)
        self.settings_dir = (
            Path(settings_dir) if settings_dir is not None else self.runtime_dir
        )
        self.releases_dir = self.runtime_dir / "releases"
        self.cache_file = self.runtime_dir / "cache" / "latest_release.json"
        self.settings_file = self.settings_dir / "settings.json"

    def get_cached_latest_release(self) -> dict[str, Any] | None:
        """Return cached release info regardless of age, or None if unavailable."""
        cached = _read_json_dict(self.cache_file)
        if cached and cached.get("tag_name") and cached.get("zip_url"):
            return cached
        return None

    def check_latest_release(self, force: bool = False) -> dict[str, Any]:
        """Fetch and cache the latest stable lonewolf0622/HelixSR release metadata."""
        if not force:
            cached = self.get_cached_latest_release()
            if cached is not None:
                checked_at = float(cached.get("checked_at") or 0.0)
                if (time.time() - checked_at) < CACHE_TTL_SECONDS:
                    result = dict(cached)
                    result["from_cache"] = True
                    return result

        raw_bytes = _http_get_bytes(GITHUB_RELEASES_LATEST_URL)
        payload = json.loads(raw_bytes.decode("utf-8"))
        release = _select_stable_release(payload)

        tag_name = str(release.get("tag_name") or "").strip()
        if not tag_name:
            raise RuntimeError("GitHub release metadata is missing tag_name")

        assets = release.get("assets") or []
        if not isinstance(assets, list):
            raise RuntimeError("GitHub release metadata has invalid assets list")

        zip_asset, sha_asset = _find_release_assets(assets)

        info: dict[str, Any] = {
            "tag_name": tag_name,
            "version": tag_name.lstrip("v"),
            "name": str(release.get("name") or tag_name),
            "published_at": str(release.get("published_at") or ""),
            "html_url": str(release.get("html_url") or ""),
            "zip_name": str(zip_asset["name"]),
            "zip_url": str(zip_asset["browser_download_url"]),
            "zip_size": int(zip_asset.get("size") or 0),
            "sha256sums_url": str(sha_asset["browser_download_url"]),
            "checked_at": time.time(),
            "from_cache": False,
        }
        _atomic_write_json(self.cache_file, info)
        return info

    def download_and_extract_release(
        self,
        release_info: dict[str, Any],
        progress_cb: ProgressCallback | None = None,
        cancel_event: Any = None,
    ) -> Path:
        """Download, SHA256-verify, extract, and activate a HelixSR release."""
        if _is_cancelled(cancel_event):
            raise ReleaseCancelledError("Release download cancelled")

        raw_tag = str(
            release_info.get("tag_name") or release_info.get("version") or ""
        ).strip()
        if not raw_tag:
            raise ValueError("release_info is missing tag_name")

        tag = _sanitize_tag(raw_tag)
        zip_url = str(release_info.get("zip_url") or "").strip()
        zip_name = str(release_info.get("zip_name") or f"HelixSR-{tag}.zip").strip()
        sha_url = str(release_info.get("sha256sums_url") or "").strip()

        if not zip_url:
            raise ValueError("release_info is missing zip_url")
        if not sha_url:
            raise ValueError("release_info is missing sha256sums_url")

        self.releases_dir.mkdir(parents=True, exist_ok=True)
        target_dir = self.releases_dir / tag
        tmp_work_dir = Path(
            tempfile.mkdtemp(prefix=f".tmp-{tag}-", dir=str(self.releases_dir))
        )
        zip_path = tmp_work_dir / Path(zip_name).name
        extract_dir = tmp_work_dir / "extracted"

        try:
            _emit_progress(progress_cb, "downloading", 0, f"Downloading {zip_name}...")
            req = urllib.request.Request(
                zip_url, headers={"User-Agent": USER_AGENT}
            )
            hasher = hashlib.sha256()
            downloaded = 0
            last_reported_pct = -1

            with urllib.request.urlopen(
                req, timeout=60, context=create_verified_ssl_context()
            ) as resp, open(
                zip_path, "wb"
            ) as out_fh:
                total_header = resp.headers.get("Content-Length")
                total_bytes = int(total_header) if total_header else int(
                    release_info.get("zip_size") or 0
                )
                while True:
                    if _is_cancelled(cancel_event):
                        raise ReleaseCancelledError("Release download cancelled")
                    chunk = resp.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    out_fh.write(chunk)
                    hasher.update(chunk)
                    downloaded += len(chunk)

                    if total_bytes > 0:
                        pct = min(99, int((downloaded * 100) / total_bytes))
                        if pct != last_reported_pct:
                            last_reported_pct = pct
                            dl_mb = downloaded / (1024 * 1024)
                            tot_mb = total_bytes / (1024 * 1024)
                            _emit_progress(
                                progress_cb,
                                "downloading",
                                pct,
                                f"Downloading {zip_name} ({dl_mb:.1f}/{tot_mb:.1f} MB)",
                            )
                    elif downloaded == len(chunk) or downloaded % (CHUNK_SIZE * 16) == 0:
                        dl_mb = downloaded / (1024 * 1024)
                        _emit_progress(
                            progress_cb,
                            "downloading",
                            0,
                            f"Downloading {zip_name} ({dl_mb:.1f} MB)",
                        )

            _emit_progress(progress_cb, "downloading", 100, f"Downloaded {zip_name}")

            if _is_cancelled(cancel_event):
                raise ReleaseCancelledError("Release download cancelled")

            _emit_progress(
                progress_cb, "verifying", 95, "Verifying SHA256SUMS.txt checksum..."
            )
            sha_text = _http_get_bytes(sha_url, timeout=30).decode(
                "utf-8", errors="replace"
            )
            expected_sha = _parse_sha256sums(sha_text, zip_name)
            actual_sha = hasher.hexdigest().lower()
            if actual_sha != expected_sha:
                raise RuntimeError(
                    f"SHA256 mismatch for {zip_name}: expected {expected_sha}, got {actual_sha}"
                )

            _emit_progress(progress_cb, "extracting", 97, f"Extracting {zip_name}...")
            extract_dir.mkdir(parents=True, exist_ok=True)
            _safe_extract_zip(zip_path, extract_dir, cancel_event=cancel_event)

            release_root = _locate_release_root(extract_dir)
            _apply_release_permissions(release_root)

            staged_target = tmp_work_dir / "ready"
            shutil.move(str(release_root), str(staged_target))

            if target_dir.exists():
                shutil.rmtree(target_dir)
            shutil.move(str(staged_target), str(target_dir))

            _apply_release_permissions(target_dir)
            self.set_active_release_dir(target_dir, tag=tag)
            _emit_progress(progress_cb, "extracting", 100, f"Extracted HelixSR {tag}")
            return target_dir
        finally:
            shutil.rmtree(tmp_work_dir, ignore_errors=True)

    def set_active_release_dir(self, release_dir: Path, tag: str | None = None) -> None:
        """Persist active release directory and tag into plugin settings.json."""
        settings = _read_json_dict(self.settings_file)
        settings["active_release_dir"] = str(release_dir)
        settings["active_release_tag"] = tag or release_dir.name
        _atomic_write_json(self.settings_file, settings)

    def get_active_release_dir(self) -> Path | None:
        """Return the active HelixSR release directory if installed and valid."""
        settings = _read_json_dict(self.settings_file)
        raw_path = settings.get("active_release_dir")
        if isinstance(raw_path, str) and raw_path.strip():
            candidate = Path(raw_path)
            if (candidate / "helixsr-setup.sh").is_file():
                return candidate
        return None

    def get_build_options(self) -> dict[str, bool]:
        """Return persisted HelixSR Core build options with defaults."""
        settings = _read_json_dict(self.settings_file)
        raw = settings.get("build_options")
        options = dict(DEFAULT_BUILD_OPTIONS)
        if isinstance(raw, dict):
            for key in DEFAULT_BUILD_OPTIONS:
                if key in raw:
                    options[key] = bool(raw[key])
        return options

    def set_build_options(self, options: dict[str, Any]) -> dict[str, bool]:
        """Persist HelixSR Core build options into plugin settings.json."""
        settings = _read_json_dict(self.settings_file)
        merged = self.get_build_options()
        if isinstance(options, dict):
            for key in DEFAULT_BUILD_OPTIONS:
                if key in options:
                    merged[key] = bool(options[key])
        settings["build_options"] = merged
        _atomic_write_json(self.settings_file, settings)
        return merged

    def get_selected_app_id(self) -> int | None:
        """Return the last selected Steam app ID from plugin settings.json."""
        settings = _read_json_dict(self.settings_file)
        raw = settings.get("selected_app_id")
        if raw is None or isinstance(raw, bool):
            return None
        try:
            app_id = int(raw) & 0xFFFFFFFF
        except (TypeError, ValueError):
            return None
        return app_id if app_id > 0 else None

    def set_selected_app_id(self, app_id: int | None) -> int | None:
        """Persist the selected Steam app ID into plugin settings.json."""
        settings = _read_json_dict(self.settings_file)
        normalized: int | None = None
        if app_id is not None and not isinstance(app_id, bool):
            try:
                candidate = int(app_id) & 0xFFFFFFFF
                if candidate > 0:
                    normalized = candidate
            except (TypeError, ValueError):
                normalized = None
        settings["selected_app_id"] = normalized
        _atomic_write_json(self.settings_file, settings)
        return normalized


def _default_manager(
    runtime_dir: Path | str | None = None,
    settings_dir: Path | str | None = None,
) -> ReleaseManager:
    if runtime_dir is None or settings_dir is None:
        try:
            import decky  # type: ignore

            runtime_dir = runtime_dir or decky.DECKY_PLUGIN_RUNTIME_DIR
            settings_dir = settings_dir or decky.DECKY_PLUGIN_SETTINGS_DIR
        except ImportError as exc:
            raise ValueError(
                "runtime_dir and settings_dir are required outside Decky runtime"
            ) from exc
    return ReleaseManager(runtime_dir=runtime_dir, settings_dir=settings_dir)


def check_latest_release(
    force: bool = False,
    runtime_dir: Path | str | None = None,
    settings_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Convenience wrapper around ReleaseManager.check_latest_release."""
    return _default_manager(runtime_dir, settings_dir).check_latest_release(
        force=force
    )


def download_and_extract_release(
    release_info: dict[str, Any],
    progress_cb: ProgressCallback | None = None,
    cancel_event: Any = None,
    runtime_dir: Path | str | None = None,
    settings_dir: Path | str | None = None,
) -> Path:
    """Convenience wrapper around ReleaseManager.download_and_extract_release."""
    return _default_manager(runtime_dir, settings_dir).download_and_extract_release(
        release_info=release_info,
        progress_cb=progress_cb,
        cancel_event=cancel_event,
    )


def get_active_release_dir(
    runtime_dir: Path | str | None = None,
    settings_dir: Path | str | None = None,
) -> Path | None:
    """Convenience wrapper around ReleaseManager.get_active_release_dir."""
    return _default_manager(runtime_dir, settings_dir).get_active_release_dir()
