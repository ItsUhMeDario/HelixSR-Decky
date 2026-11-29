"""Decky Loader plugin entrypoint for HelixSR-Decky."""

from __future__ import annotations

import asyncio
import json
import sys
import threading
from pathlib import Path
from typing import Any

import decky

_PY_MODULES_DIR = Path(__file__).resolve().parent / "py_modules"
if str(_PY_MODULES_DIR) not in sys.path:
    sys.path.insert(0, str(_PY_MODULES_DIR))

from helixsr_decky.constants import PRESETS  # noqa: E402
from helixsr_decky.ini_manager import (  # noqa: E402
    read_fsr_dropin_settings,
    read_scaler_settings,
    write_fsr_dropin_settings,
    write_scaler_settings,
)
from helixsr_decky.live_bridge import (  # noqa: E402
    read_live_state,
    send_live_update,
    send_toggle_overlay,
    wait_for_live_ack,
)
from helixsr_decky.reframework import (  # noqa: E402
    get_reframework_status,
    install_reframework,
    remove_reframework,
)
from helixsr_decky.release_manager import (  # noqa: E402
    ReleaseCancelledError,
    ReleaseManager,
)
from helixsr_decky.setup_runner import (  # noqa: E402
    apply_to_game,
    ensure_asi_bridge_deployed,
    find_proton_runtime,
    get_build_status,
    load_manifests,
    read_scaler_version,
    run_global_build,
    update_all_patched_games,
)
from helixsr_decky.steam_apps import (  # noqa: E402
    inspect_game_cached,
    list_steam_apps_fast,
)


def _normalize_ver(version: str | None) -> str:
    if not version:
        return ""
    return version.strip().lstrip("vV")


def _adapt_game_info(
    raw: dict[str, Any], manifests: dict[str, dict[str, Any]], settings_dir: Path | None = None
) -> dict[str, Any]:
    app_id = int(raw.get("app_id") or 0)
    exe_dir = str(raw.get("exe_dir") or "")
    manifest = manifests.get(str(app_id)) or (
        manifests.get(f"path:{exe_dir}") if exe_dir else None
    )

    native_upscalers = list(raw.get("native_upscalers") or [])
    native_set = set(native_upscalers)
    detected_upscalers = {
        "dlss": "DLSS" in native_set,
        "fsr31": "FSR3.1" in native_set,
        "xess": "XeSS" in native_set,
        "fsr2": "FSR2" in native_set,
    }

    anti_cheat = list(raw.get("anticheat") or [])
    anti_cheat_warning = (
        f"Anti-cheat detected ({', '.join(anti_cheat)}). Modifying game DLLs may trigger anti-cheat."
        if anti_cheat
        else None
    )

    raw_installed = raw.get("installed_way")
    installed_way: str | None = (
        raw_installed if raw_installed in ("scaler", "fsr") else None
    )
    proxy_dll = raw.get("proxy_dll") or (
        manifest.get("proxy_dll") if manifest and installed_way == "scaler" else None
    )
    fg_on = (
        bool(manifest.get("fg_on", False))
        if manifest and installed_way == "scaler"
        else None
    )

    reframework_status = get_reframework_status(exe_dir or None, settings_dir)

    return {
        "app_id": app_id,
        "name": str(raw.get("name") or ""),
        "install_dir": str(raw.get("install_dir") or ""),
        "exe_dir": exe_dir,
        "exe_candidates": list(raw.get("exe_candidates") or []),
        "is_shortcut": bool(raw.get("is_shortcut", False)),
        "is_non_steam": bool(raw.get("is_shortcut", False)),
        "launch_options": str(raw.get("launch_options") or ""),
        "native_upscalers": native_upscalers,
        "detected_upscalers": detected_upscalers,
        "fsr31_targets": list(raw.get("fsr31_targets") or []),
        "anticheat": anti_cheat,
        "anti_cheat": anti_cheat,
        "anti_cheat_warning": anti_cheat_warning,
        "recommended_way": raw.get("recommended_way", "s"),
        "installed_way": installed_way,
        "installed_version": raw.get("installed_version"),
        "proxy_dll": proxy_dll,
        "fg_on": fg_on,
        "is_re_engine": bool(raw.get("is_re_engine", False)),
        "reframework": reframework_status,
        "compat_note": raw.get("compat_note"),
        "preferred_proxy_dll": raw.get("preferred_proxy_dll"),
        "required_launch_env": list(raw.get("required_launch_env") or []),
        "dx11_scaler_bridge": bool(raw.get("dx11_scaler_bridge", False)),
        "unsupported_reason": raw.get("unsupported_reason"),
        "unmanaged_proxy_warning": raw.get("unmanaged_proxy_warning"),
        "fsr_install_upscaler": raw.get("fsr_install_upscaler"),
    }


def _enrich_live_state(state: dict[str, Any]) -> dict[str, Any]:
    enriched = dict(state)
    enriched.setdefault("backend", enriched.get("active_backend", ""))
    return enriched


class Plugin:
    """Decky Loader backend RPC controller for HelixSR."""

    plugin_dir: Path
    runtime_dir: Path
    settings_dir: Path
    release_manager: ReleaseManager
    _build_task: asyncio.Task[Any] | None = None
    _build_cancel_event: threading.Event | None = None

    def _ensure_initialized(self) -> None:
        if not hasattr(self, "plugin_dir"):
            self.plugin_dir = Path(decky.DECKY_PLUGIN_DIR)
        if not hasattr(self, "runtime_dir"):
            self.runtime_dir = Path(decky.DECKY_PLUGIN_RUNTIME_DIR)
        if not hasattr(self, "settings_dir"):
            self.settings_dir = Path(decky.DECKY_PLUGIN_SETTINGS_DIR)
        self.runtime_dir.mkdir(parents=True, exist_ok=True)
        self.settings_dir.mkdir(parents=True, exist_ok=True)
        if not hasattr(self, "release_manager"):
            self.release_manager = ReleaseManager(self.runtime_dir, self.settings_dir)

    async def _main(self) -> None:
        self._build_task = None
        self._build_cancel_event = None
        self._ensure_initialized()
        decky.logger.info(
            "HelixSR-Decky started (runtime=%s, settings=%s)",
            self.runtime_dir,
            self.settings_dir,
        )

    async def _cancel_active_build_task(self, timeout: float = 5.0) -> None:
        if self._build_cancel_event is not None:
            self._build_cancel_event.set()
        if self._build_task is not None and not self._build_task.done():
            try:
                await asyncio.wait_for(self._build_task, timeout=timeout)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                self._build_task.cancel()
            except Exception as exc:
                decky.logger.warning(
                    "Error waiting for active build task: %s", exc
                )

    async def _unload(self) -> None:
        await self._cancel_active_build_task()
        decky.logger.info("HelixSR-Decky unloaded")

    async def _uninstall(self) -> None:
        await self._cancel_active_build_task()
        decky.logger.info("HelixSR-Decky uninstalled")

    async def get_core_status(self) -> dict[str, Any]:
        """Return installed HelixSR/Scaler versions, build readiness flags, and patched count."""
        try:
            self._ensure_initialized()
            active_dir = self.release_manager.get_active_release_dir()
            try:
                proton_path = await asyncio.wait_for(
                    asyncio.to_thread(find_proton_runtime), timeout=5.0
                )
            except Exception:
                proton_path = None
            manifests = load_manifests(self.settings_dir)
            cached_latest = self.release_manager.get_cached_latest_release()

            build_status: dict[str, Any] | None = None
            if active_dir is not None:
                try:
                    build_status = await asyncio.wait_for(
                        asyncio.to_thread(get_build_status, active_dir, self.runtime_dir),
                        timeout=12.0,
                    )
                except Exception as exc:
                    decky.logger.warning("Failed to query HelixSR build status: %s", exc)

            raw_helix = (
                build_status.get("installed_version") if build_status else None
            ) or (active_dir.name if active_dir is not None else None)
            raw_scaler = (
                build_status.get("scaler_version") if build_status else None
            ) or (read_scaler_version(active_dir) if active_dir is not None else None)
            helixsr_version = (_normalize_ver(str(raw_helix)) or None) if raw_helix else None
            scaler_version = (_normalize_ver(str(raw_scaler)) or None) if raw_scaler else None

            latest_tag = (
                str(cached_latest.get("tag_name"))
                if cached_latest and cached_latest.get("tag_name")
                else None
            )
            latest_helixsr_version = (
                (_normalize_ver(latest_tag) or None) if latest_tag else None
            )
            current_tag = active_dir.name if active_dir is not None else helixsr_version
            update_available = bool(
                latest_tag
                and (
                    not current_tag
                    or _normalize_ver(current_tag) != _normalize_ver(latest_tag)
                )
            )

            building = bool(self._build_task is not None and not self._build_task.done())
            ready = {
                "hlx_dlss": bool((build_status or {}).get("network_ready", False)),
                "hlx_fsr4": bool((build_status or {}).get("hlx_ready", False)),
                "framegen": bool((build_status or {}).get("fg_ready", False)),
                "preset_k": bool((build_status or {}).get("k_ready", False)),
            }

            return {
                "ok": True,
                "helixsr_version": helixsr_version,
                "scaler_version": scaler_version,
                "latest_helixsr_version": latest_helixsr_version,
                "latest_scaler_version": scaler_version,
                "update_available": update_available,
                "ready": ready,
                "patched_count": len(manifests),
                "building": building,
                "install_dir": str(active_dir) if active_dir is not None else "",
                "active_release_dir": str(active_dir) if active_dir is not None else None,
                "proton_found": proton_path is not None,
                "proton_path": str(proton_path) if proton_path is not None else None,
                "build_status": build_status,
                "build_options": self.release_manager.get_build_options(),
            }
        except Exception as exc:
            decky.logger.exception("get_core_status failed")
            return {
                "ok": False,
                "helixsr_version": None,
                "scaler_version": None,
                "update_available": False,
                "ready": {
                    "hlx_dlss": False,
                    "hlx_fsr4": False,
                    "framegen": False,
                    "preset_k": False,
                },
                "patched_count": 0,
                "build_options": (
                    self.release_manager.get_build_options()
                    if hasattr(self, "release_manager")
                    else {
                        "build_preset_k": False,
                        "no_fg": True,
                        "vulkan": False,
                        "rebuild": False,
                    }
                ),
                "error": str(exc),
            }

    async def set_build_options(self, options: dict[str, Any]) -> dict[str, Any]:
        """Persist HelixSR Core build options in plugin settings.json."""
        try:
            self._ensure_initialized()
            saved = await asyncio.to_thread(
                self.release_manager.set_build_options, options
            )
            return {"ok": True, "build_options": saved}
        except Exception as exc:
            decky.logger.exception("set_build_options failed")
            return {"ok": False, "error": str(exc)}

    async def check_for_updates(self, force: bool = False) -> dict[str, Any]:
        """Check GitHub for the latest stable HelixSR release."""
        try:
            self._ensure_initialized()
            info = await asyncio.to_thread(
                self.release_manager.check_latest_release, bool(force)
            )
            active_dir = self.release_manager.get_active_release_dir()
            current_helix = active_dir.name if active_dir is not None else None
            latest_helix = str(info.get("tag_name") or "") or None
            current_scaler = (
                read_scaler_version(active_dir) if active_dir is not None else None
            )

            update_available = bool(
                latest_helix
                and (
                    current_helix is None
                    or _normalize_ver(current_helix) != _normalize_ver(latest_helix)
                )
            )
            return {
                "ok": True,
                "update_available": update_available,
                "helixsr_update": update_available,
                "scaler_update": False,
                "current_helixsr_version": current_helix,
                "latest_helixsr_version": latest_helix,
                "current_scaler_version": current_scaler,
                "latest_scaler_version": current_scaler,
                "release": info,
            }
        except Exception as exc:
            decky.logger.exception("check_for_updates failed")
            return {
                "ok": False,
                "update_available": False,
                "error": str(exc),
            }

    async def install_and_build_helixsr(
        self,
        build_preset_k: bool = False,
        no_fg: bool = True,
        vulkan: bool = False,
        rebuild: bool = False,
    ) -> dict[str, Any]:
        """Spawn a background task to download (if needed) and build HelixSR."""
        try:
            self._ensure_initialized()
            if self._build_task is not None and not self._build_task.done():
                return {"ok": False, "error": "A HelixSR build is already in progress"}

            await asyncio.to_thread(
                self.release_manager.set_build_options,
                {
                    "build_preset_k": bool(build_preset_k),
                    "no_fg": bool(no_fg),
                    "vulkan": bool(vulkan),
                    "rebuild": bool(rebuild),
                },
            )

            cancel_event = threading.Event()
            self._build_cancel_event = cancel_event
            loop = asyncio.get_running_loop()

            def _sync_download_cb(stage: str, percent: int, message: str) -> None:
                fut = asyncio.run_coroutine_threadsafe(
                    decky.emit(
                        "download_progress",
                        {
                            "stage": stage,
                            "percent": percent,
                            "message": message,
                        },
                    ),
                    loop,
                )
                try:
                    fut.result(timeout=2.0)
                except Exception:
                    pass

            async def _async_build_cb(stage: str, percent: int, message: str) -> None:
                if stage in ("done", "cancelled"):
                    return
                await decky.emit(
                    "build_progress",
                    {
                        "stage": stage,
                        "percent": percent,
                        "message": message,
                        "done": False,
                        "ok": True,
                    },
                )

            async def _pipeline() -> None:
                terminal_sent = False
                try:
                    active_dir = self.release_manager.get_active_release_dir()
                    release_dir: Path | None = None

                    try:
                        release_info = await asyncio.to_thread(
                            self.release_manager.check_latest_release, False
                        )
                        tag = str(release_info.get("tag_name") or "").strip()
                        candidate_dir = self.runtime_dir / "releases" / tag
                        if (candidate_dir / "helixsr-setup.sh").is_file():
                            self.release_manager.set_active_release_dir(
                                candidate_dir, tag=tag
                            )
                            release_dir = candidate_dir
                        else:
                            release_dir = await asyncio.to_thread(
                                self.release_manager.download_and_extract_release,
                                release_info,
                                _sync_download_cb,
                                cancel_event,
                            )
                    except ReleaseCancelledError:
                        await decky.emit(
                            "build_progress",
                            {
                                "stage": "cancelled",
                                "percent": 0,
                                "message": "HelixSR download cancelled",
                                "done": True,
                                "ok": False,
                            },
                        )
                        terminal_sent = True
                        return
                    except Exception as exc:
                        if rebuild and active_dir is not None:
                            decky.logger.warning(
                                "Release check/download failed (%s); rebuilding active release %s",
                                exc,
                                active_dir,
                            )
                            release_dir = active_dir
                        else:
                            raise

                    if cancel_event.is_set():
                        await decky.emit(
                            "build_progress",
                            {
                                "stage": "cancelled",
                                "percent": 0,
                                "message": "HelixSR build cancelled",
                                "done": True,
                                "ok": False,
                            },
                        )
                        terminal_sent = True
                        return

                    assert release_dir is not None
                    result = await run_global_build(
                        release_dir=release_dir,
                        build_preset_k=bool(build_preset_k),
                        no_fg=bool(no_fg),
                        vulkan=bool(vulkan),
                        rebuild=bool(rebuild),
                        progress_cb=_async_build_cb,
                        cancel_event=cancel_event,
                        runtime_dir=self.runtime_dir,
                    )

                    if result.get("cancelled"):
                        await decky.emit(
                            "build_progress",
                            {
                                "stage": "cancelled",
                                "percent": 0,
                                "message": str(result.get("error") or "Build cancelled"),
                                "done": True,
                                "ok": False,
                            },
                        )
                    elif result.get("ok"):
                        await decky.emit(
                            "build_progress",
                            {
                                "stage": "done",
                                "percent": 100,
                                "message": "HelixSR setup complete",
                                "done": True,
                                "ok": True,
                            },
                        )
                    else:
                        await decky.emit(
                            "build_progress",
                            {
                                "stage": "error",
                                "percent": 0,
                                "message": str(result.get("error") or "Build failed"),
                                "done": True,
                                "ok": False,
                            },
                        )
                    terminal_sent = True
                except asyncio.CancelledError:
                    cancel_event.set()
                    if not terminal_sent:
                        await decky.emit(
                            "build_progress",
                            {
                                "stage": "cancelled",
                                "percent": 0,
                                "message": "HelixSR build cancelled",
                                "done": True,
                                "ok": False,
                            },
                        )
                    raise
                except Exception as exc:
                    decky.logger.exception("HelixSR install/build task failed")
                    if not terminal_sent:
                        await decky.emit(
                            "build_progress",
                            {
                                "stage": "error",
                                "percent": 0,
                                "message": str(exc),
                                "done": True,
                                "ok": False,
                            },
                        )

            self._build_task = asyncio.create_task(_pipeline())
            return {
                "ok": True,
                "message": "HelixSR installation and build started",
            }
        except Exception as exc:
            decky.logger.exception("install_and_build_helixsr failed")
            return {"ok": False, "error": str(exc)}

    async def cancel_build(self) -> dict[str, Any]:
        """Cancel the currently active download/build task if running."""
        try:
            self._ensure_initialized()
            if self._build_task is None or self._build_task.done():
                return {
                    "ok": True,
                    "cancelled": False,
                    "message": "No build is currently running",
                }
            if self._build_cancel_event is not None:
                self._build_cancel_event.set()
            return {
                "ok": True,
                "cancelled": True,
                "message": "Cancelling HelixSR build...",
            }
        except Exception as exc:
            decky.logger.exception("cancel_build failed")
            return {"ok": False, "error": str(exc)}

    async def list_steam_games(self, force_refresh: bool = False) -> dict[str, Any]:
        """Enumerate installed Steam games and non-Steam shortcuts with HelixSR metadata."""
        try:
            self._ensure_initialized()
            manifests = load_manifests(self.settings_dir)
            raw_apps = await asyncio.to_thread(
                list_steam_apps_fast,
                cache_dir=self.runtime_dir / "cache",
                manifests=manifests,
                force_refresh=bool(force_refresh),
            )
            games = [_adapt_game_info(app, manifests, self.settings_dir) for app in raw_apps]
            selected_app_id = self.release_manager.get_selected_app_id()
            return {
                "ok": True,
                "games": games,
                "selected_app_id": selected_app_id,
            }
        except Exception as exc:
            decky.logger.exception("list_steam_games failed")
            return {"ok": False, "games": [], "error": str(exc)}

    async def set_selected_game(self, app_id: int | None = None) -> dict[str, Any]:
        """Persist the selected game's app ID into plugin settings.json."""
        try:
            self._ensure_initialized()
            saved = await asyncio.to_thread(
                self.release_manager.set_selected_app_id, app_id
            )
            return {"ok": True, "selected_app_id": saved}
        except Exception as exc:
            decky.logger.exception("set_selected_game failed")
            return {"ok": False, "error": str(exc)}

    async def inspect_game(
        self,
        app_id: int,
        exe_dir_override: str | None = None,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        """Inspect a specific game (or candidate executable directory override)."""
        try:
            self._ensure_initialized()
            manifests = load_manifests(self.settings_dir)
            cache_dir = self.runtime_dir / "cache"
            apps = await asyncio.to_thread(
                list_steam_apps_fast,
                cache_dir=cache_dir,
                manifests=manifests,
                force_refresh=bool(force_refresh),
            )
            target_id = int(app_id)
            matched = next(
                (a for a in apps if int(a.get("app_id") or 0) == target_id), None
            )

            if matched is None:
                if exe_dir_override and Path(exe_dir_override).is_dir():
                    raw = await asyncio.to_thread(
                        inspect_game_cached,
                        exe_dir_override,
                        target_id,
                        Path(exe_dir_override).name,
                        None,
                        exe_dir_override,
                        cache_dir,
                        bool(force_refresh),
                    )
                    return {"ok": True, "game": _adapt_game_info(raw, manifests, self.settings_dir)}
                return {
                    "ok": False,
                    "game": None,
                    "error": f"Steam app {target_id} not found",
                }

            raw = await asyncio.to_thread(
                inspect_game_cached,
                str(matched["install_dir"]),
                target_id,
                str(matched.get("name") or ""),
                matched.get("shortcut_exe"),
                exe_dir_override,
                cache_dir,
                bool(force_refresh),
            )
            is_shortcut = bool(matched.get("is_shortcut", False))
            raw["is_shortcut"] = is_shortcut
            if is_shortcut:
                raw["launch_options"] = str(matched.get("launch_options") or "")
            elif not raw.get("launch_options") and matched.get("launch_options"):
                raw["launch_options"] = str(matched["launch_options"])

            exe_dir_val = raw.get("exe_dir")
            if exe_dir_val and raw.get("installed_way") == "scaler":
                try:
                    await asyncio.to_thread(ensure_asi_bridge_deployed, Path(exe_dir_val), self.plugin_dir)
                except Exception:
                    pass

            return {"ok": True, "game": _adapt_game_info(raw, manifests, self.settings_dir)}
        except Exception as exc:
            decky.logger.exception("inspect_game failed")
            return {"ok": False, "game": None, "error": str(exc)}

    async def apply_game_method(
        self,
        app_id: int,
        exe_dir: str,
        way: str,
        proxy_dll: str = "dxgi.dll",
        fg_on: bool = False,
    ) -> dict[str, Any]:
        """Apply ('s' / 'f') or remove ('r') HelixSR for a target game directory."""
        try:
            self._ensure_initialized()
            active_dir = self.release_manager.get_active_release_dir()
            if active_dir is None:
                return {
                    "ok": False,
                    "way": way,
                    "exe_dir": exe_dir,
                    "error": "HelixSR is not installed yet. Run Install / Build first.",
                }
            return await asyncio.to_thread(
                apply_to_game,
                active_dir,
                self.plugin_dir,
                self.settings_dir,
                int(app_id),
                exe_dir,
                way,
                proxy_dll,
                bool(fg_on),
                self.runtime_dir,
            )
        except Exception as exc:
            decky.logger.exception("apply_game_method failed")
            return {
                "ok": False,
                "way": way,
                "exe_dir": exe_dir,
                "error": str(exc),
            }

    async def update_all_games(self) -> dict[str, Any]:
        """Re-apply the active HelixSR release to all previously patched games."""
        try:
            self._ensure_initialized()
            active_dir = self.release_manager.get_active_release_dir()
            if active_dir is None:
                return {
                    "ok": False,
                    "updated_count": 0,
                    "failed_count": 0,
                    "error": "HelixSR is not installed yet.",
                }
            return await asyncio.to_thread(
                update_all_patched_games,
                active_dir,
                self.plugin_dir,
                self.settings_dir,
                self.runtime_dir,
            )
        except Exception as exc:
            decky.logger.exception("update_all_games failed")
            return {
                "ok": False,
                "updated_count": 0,
                "failed_count": 0,
                "error": str(exc),
            }

    async def get_game_settings(
        self, exe_dir: str, way: str = "scaler"
    ) -> dict[str, Any]:
        """Read INI settings and live ASI socket state for a patched game."""
        try:
            self._ensure_initialized()
            exe_path = Path(exe_dir)
            is_fsr = way in ("f", "fsr")

            if not is_fsr:
                try:
                    await asyncio.to_thread(ensure_asi_bridge_deployed, exe_path, self.plugin_dir)
                except Exception:
                    pass

            scaler_settings = await asyncio.to_thread(read_scaler_settings, exe_path)
            fsr_settings = await asyncio.to_thread(read_fsr_dropin_settings, exe_path)
            live_state = _enrich_live_state(
                await asyncio.to_thread(read_live_state, exe_path)
            )

            # read helixsr-install.json for fsr_upscaler if present
            fsr_upscaler: str | None = None
            install_json = exe_path / "helixsr-install.json"
            if install_json.is_file():
                try:
                    idata = json.loads(install_json.read_text(encoding="utf-8", errors="replace"))
                    if isinstance(idata, dict):
                        up = idata.get("upscaler") or idata.get("fsr_upscaler")
                        if isinstance(up, str) and up.strip():
                            fsr_upscaler = up.strip()
                except (OSError, ValueError):
                    pass

            has_helixsr_ini = (exe_path / "helixsr.ini").is_file()
            preset_k_available = (exe_path / "HelixSR" / "k" / "helixsr.dll").is_file()

            return {
                "ok": True,
                "exe_dir": str(exe_path),
                "way": way,
                "settings": fsr_settings if is_fsr else scaler_settings,
                "fsr_settings": fsr_settings,
                "live_state": live_state,
                "fsr_upscaler": fsr_upscaler,
                "has_helixsr_ini": has_helixsr_ini,
                "preset_k_available": preset_k_available,
                "ini_path": str(
                    exe_path / ("helixsr.ini" if is_fsr else "OptiScaler.ini")
                ),
            }
        except Exception as exc:
            decky.logger.exception("get_game_settings failed")
            return {
                "ok": False,
                "exe_dir": exe_dir,
                "way": way,
                "settings": {},
                "fsr_settings": {},
                "live_state": {"connected": False},
                "error": str(exc),
            }

    async def update_game_settings(
        self, exe_dir: str, updates: dict[str, Any], way: str = "scaler"
    ) -> dict[str, Any]:
        """Persist INI updates and push live-safe keys over the ASI bridge when using scaler."""
        try:
            self._ensure_initialized()
            exe_path = Path(exe_dir)
            is_fsr = way in ("f", "fsr")

            if is_fsr:
                fsr_settings = await asyncio.to_thread(
                    write_fsr_dropin_settings, exe_path, updates
                )
                live_state = _enrich_live_state(
                    await asyncio.to_thread(read_live_state, exe_path)
                )
                return {
                    "ok": True,
                    "exe_dir": str(exe_path),
                    "way": way,
                    "settings": fsr_settings,
                    "fsr_settings": fsr_settings,
                    "live_state": live_state,
                    "live_applied": False,
                    "restart_required_changed": bool(updates),
                    "ini_path": str(exe_path / "helixsr.ini"),
                }

            updated_settings, live_changes, restart_required_changed = (
                await asyncio.to_thread(write_scaler_settings, exe_path, updates)
            )
            fsr_settings = await asyncio.to_thread(read_fsr_dropin_settings, exe_path)

            live_sent = False
            seq_val = 0
            if live_changes:
                live_res = await asyncio.to_thread(
                    send_live_update, exe_path, live_changes
                )
                live_sent = bool(live_res.get("sent", False))
                seq_val = int(live_res.get("seq") or 0)

            ack_confirmed = False
            live_state_raw: dict[str, Any] | None = None
            if live_sent:
                try:
                    live_state_raw = await asyncio.to_thread(
                        wait_for_live_ack, exe_path, seq_val, 1.0, 0.05
                    )
                    ack_confirmed = bool(live_state_raw.get("ack_confirmed", False))
                except Exception:
                    live_state_raw = None

            if live_state_raw is None:
                live_state_raw = await asyncio.to_thread(read_live_state, exe_path)

            live_state = _enrich_live_state(live_state_raw)
            live_applied = bool(live_sent and ack_confirmed)
            preset_k_available = (exe_path / "HelixSR" / "k" / "helixsr.dll").is_file()

            return {
                "ok": True,
                "exe_dir": str(exe_path),
                "way": way,
                "settings": updated_settings,
                "fsr_settings": fsr_settings,
                "live_state": live_state,
                "live_applied": live_applied,
                "live_sent": live_sent,
                "restart_required_changed": bool(restart_required_changed),
                "preset_k_available": preset_k_available,
                "ini_path": str(exe_path / "OptiScaler.ini"),
            }
        except Exception as exc:
            decky.logger.exception("update_game_settings failed")
            return {
                "ok": False,
                "exe_dir": exe_dir,
                "way": way,
                "settings": {},
                "fsr_settings": {},
                "live_state": {"connected": False},
                "live_applied": False,
                "restart_required_changed": False,
                "error": str(exc),
            }

    async def apply_preset(self, exe_dir: str, preset_id: str) -> dict[str, Any]:
        """Apply a named HelixSR-Scaler preset and send live-safe updates."""
        try:
            self._ensure_initialized()
            preset = PRESETS.get(preset_id)
            if preset is None:
                return {
                    "ok": False,
                    "exe_dir": exe_dir,
                    "way": "scaler",
                    "settings": {},
                    "live_state": {"connected": False},
                    "error": f"Unknown preset: {preset_id}",
                }
            return await self.update_game_settings(
                exe_dir, dict(preset), way="scaler"
            )
        except Exception as exc:
            decky.logger.exception("apply_preset failed")
            return {
                "ok": False,
                "exe_dir": exe_dir,
                "way": "scaler",
                "settings": {},
                "live_state": {"connected": False},
                "error": str(exc),
            }

    async def toggle_in_game_overlay(self, exe_dir: str) -> dict[str, Any]:
        """Send an overlay toggle command to a running game via the live ASI bridge."""
        try:
            self._ensure_initialized()
            exe_path = Path(exe_dir)
            res = await asyncio.to_thread(send_toggle_overlay, exe_path)
            live_state = _enrich_live_state(
                await asyncio.to_thread(read_live_state, exe_path)
            )
            return {
                "ok": True,
                "live_sent": bool(res.get("sent", False)),
                "seq": res.get("seq", 0),
                "live_state": live_state,
            }
        except Exception as exc:
            decky.logger.exception("toggle_in_game_overlay failed")
            return {"ok": False, "live_sent": False, "error": str(exc)}

    async def install_reframework(self, exe_dir: str, app_id: int = 0) -> dict[str, Any]:
        """Install REFramework for an RE Engine game directory."""
        try:
            self._ensure_initialized()
            exe_path = Path(exe_dir)
            res = await asyncio.to_thread(
                install_reframework,
                exe_path,
                self.runtime_dir,
                self.settings_dir,
                int(app_id),
            )
            return res
        except Exception as exc:
            decky.logger.exception("install_reframework failed")
            return {"ok": False, "error": str(exc)}

    async def remove_reframework(self, exe_dir: str, app_id: int = 0) -> dict[str, Any]:
        """Remove REFramework from an RE Engine game directory."""
        try:
            self._ensure_initialized()
            exe_path = Path(exe_dir)
            res = await asyncio.to_thread(
                remove_reframework,
                exe_path,
                self.settings_dir,
                int(app_id),
            )
            return res
        except Exception as exc:
            decky.logger.exception("remove_reframework failed")
            return {"ok": False, "error": str(exc)}
