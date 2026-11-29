"""Proton discovery, HelixSR global setup runner, and per-game patch orchestration."""

from __future__ import annotations

import asyncio
import errno
import inspect
import json
import os
import pty
import pwd
import re
import shutil
import signal
import subprocess
import tempfile
import time
from collections import deque
from pathlib import Path
from typing import Any, Callable

from .ini_manager import (
    IniDocument,
    read_fsr_dropin_settings,
    read_scaler_settings,
    write_fsr_dropin_settings,
    write_scaler_settings,
)
from .ssl_utils import find_ca_bundle
from .steam_apps import (
    GAME_COMPAT_PROFILES,
    get_library_folders,
    get_steam_root,
    is_game_running_or_updating,
)

ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;?]*[a-zA-Z]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")

STAGE_RULES: tuple[tuple[str, int, tuple[str, ...]], ...] = (
    ("done", 98, ("setup complete", "all done", "helixsr is ready", "build complete")),
    ("preset-k", 92, ("preset-k", "preset k", "preset_k", "compile vulkan")),
    ("hlx", 85, ("hlx", "launch_synth", "framegen", "frame gen", "helixsr-fg")),
    ("shaders", 72, ("shader", "spirv", "spir-v", ".spv", "hlsl", "compiling shader")),
    ("tables", 60, ("table", "lut", "coefficient", "precomput")),
    ("weights", 45, ("weight", "extract", "model", "ngxsd", "dlss", "fsr4")),
    ("dxc", 30, ("dxc", "directx shader compiler")),
    ("python", 15, ("python", "venv", "pip ", "installing packages", "requirements")),
)

ProgressCallback = Callable[[str, int, str], Any]


def _infer_runtime_dir(release_dir: Path, runtime_dir: Path | None = None) -> Path:
    if runtime_dir is not None:
        return Path(runtime_dir)
    if release_dir.parent.name == "releases":
        return release_dir.parent.parent
    try:
        import decky  # type: ignore

        return Path(decky.DECKY_PLUGIN_RUNTIME_DIR)
    except ImportError:
        return release_dir.parent


def _is_non_root_home(home_path: str) -> bool:
    cleaned = home_path.strip()
    if not cleaned:
        return False
    return os.path.normpath(cleaned) not in ("/", "/root")


def _get_decky_user_home() -> str | None:
    env_home = os.environ.get("DECKY_USER_HOME", "").strip()
    if _is_non_root_home(env_home):
        return env_home
    try:
        import decky  # type: ignore

        decky_home = str(getattr(decky, "HOME", "") or "").strip()
        if _is_non_root_home(decky_home):
            return decky_home
    except ImportError:
        pass
    return None


def _resolve_target_user() -> tuple[int, int, str, str]:
    """Return (uid, gid, home_dir, username) for the non-root SteamOS user."""
    decky_home = _get_decky_user_home()
    if os.geteuid() != 0:
        uid = os.getuid()
        gid = os.getgid()
        try:
            pw = pwd.getpwuid(uid)
            return uid, gid, os.environ.get("HOME") or decky_home or pw.pw_dir, pw.pw_name
        except KeyError:
            return (
                uid,
                gid,
                os.environ.get("HOME") or decky_home or str(Path.home()),
                os.environ.get("USER", "deck"),
            )

    candidates: list[str] = []
    for env_key in ("DECKY_USER", "SUDO_USER", "USER"):
        val = os.environ.get(env_key, "").strip()
        if val and val != "root" and val not in candidates:
            candidates.append(val)

    for name in candidates:
        try:
            pw = pwd.getpwnam(name)
            if pw.pw_uid != 0:
                resolved_home = (
                    decky_home
                    if decky_home and Path(decky_home).is_dir()
                    else pw.pw_dir
                )
                return pw.pw_uid, pw.pw_gid, resolved_home, pw.pw_name
        except KeyError:
            continue

    if decky_home:
        norm_decky_home = os.path.normpath(decky_home)
        try:
            for pw in pwd.getpwall():
                if pw.pw_uid != 0 and os.path.normpath(pw.pw_dir) == norm_decky_home:
                    return pw.pw_uid, pw.pw_gid, decky_home, pw.pw_name
        except OSError:
            pass
        home_path = Path(decky_home)
        if home_path.is_dir():
            try:
                st = home_path.stat()
                if st.st_uid != 0:
                    try:
                        pw = pwd.getpwuid(st.st_uid)
                        return pw.pw_uid, pw.pw_gid, decky_home, pw.pw_name
                    except KeyError:
                        return st.st_uid, st.st_gid, decky_home, home_path.name
            except OSError:
                pass

    try:
        pw = pwd.getpwnam("deck")
        return pw.pw_uid, pw.pw_gid, decky_home or pw.pw_dir, pw.pw_name
    except KeyError:
        pass

    return 0, 0, decky_home or os.environ.get("HOME") or "/root", "root"


def _chown_tree_if_root(path: Path, uid: int, gid: int) -> None:
    if os.geteuid() != 0 or uid == 0 or not path.exists():
        return
    try:
        os.chown(path, uid, gid)
    except OSError:
        return
    if path.is_dir():
        for root, dirs, files in os.walk(path):
            for name in dirs:
                try:
                    os.chown(Path(root) / name, uid, gid)
                except OSError:
                    pass
            for name in files:
                try:
                    os.chown(Path(root) / name, uid, gid)
                except OSError:
                    pass


def _resolve_user_steam_root(steam_root: Path | None, home_dir: str) -> Path | None:
    if steam_root is not None:
        return steam_root
    discovered = get_steam_root()
    if discovered is not None:
        return discovered

    home_path = Path(home_dir)
    for rel in (
        ".local/share/Steam",
        ".steam/steam",
        ".steam/root",
        ".var/app/com.valvesoftware.Steam/.local/share/Steam",
    ):
        candidate = home_path / rel
        if candidate.is_dir():
            return candidate
    return None


def _proton_sort_key(proton_dir_name: str) -> tuple[int, str]:
    low = proton_dir_name.lower()
    if "experimental" in low:
        return (0, "")
    if re.match(r"^proton\s+9\b", low):
        return (1, "")
    if "hotfix" in low:
        return (2, "")
    return (3, low)


def _probe_wine_binary(wine_bin: Path) -> bool:
    """Verify wine binary exists, is executable, and has an ELF or script header."""
    try:
        if not wine_bin.is_file() or not os.access(wine_bin, os.X_OK):
            return False
        with open(wine_bin, "rb") as fh:
            head = fh.read(4)
        return head.startswith(b"\x7fELF") or head.startswith(b"#!")
    except OSError:
        return False


def find_proton_runtime(steam_root: Path | None = None) -> Path | None:
    """Discover a Proton wine binary across Steam libraries and compatibilitytools.d."""
    _, _, home_dir, _ = _resolve_target_user()
    resolved_root = _resolve_user_steam_root(steam_root, home_dir)

    library_folders: list[Path] = []
    if resolved_root is not None:
        try:
            library_folders = get_library_folders(resolved_root)
        except TypeError:
            library_folders = get_library_folders()
    else:
        library_folders = get_library_folders()

    proton_candidates: list[tuple[tuple[int, int, str], Path]] = []

    for lib_dir in library_folders:
        common_dir = lib_dir / "steamapps" / "common"
        if not common_dir.is_dir():
            continue
        try:
            entries = sorted(common_dir.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue
        for entry in entries:
            if not entry.is_dir() or not entry.name.lower().startswith("proton"):
                continue
            for rel_bin in (("files", "bin", "wine"), ("dist", "bin", "wine")):
                wine_bin = entry.joinpath(*rel_bin)
                if _probe_wine_binary(wine_bin):
                    tier, low_name = _proton_sort_key(entry.name)
                    rev_order = -sum(
                        ord(ch) for ch in low_name[:4]
                    ) if low_name else 0
                    proton_candidates.append(((tier, rev_order, entry.name.lower()), wine_bin))
                    break

    if proton_candidates:
        def _rank(item: tuple[tuple[int, int, str], Path]) -> tuple[int, str]:
            tier, _, name_low = item[0]
            inv_name = "".join(chr(255 - min(255, ord(c))) for c in name_low)
            return (tier, inv_name)

        proton_candidates.sort(key=_rank)
        return proton_candidates[0][1]

    compat_dirs: list[Path] = []
    for cand in (
        Path(home_dir) / ".local" / "share" / "Steam" / "compatibilitytools.d",
        Path("~/.local/share/Steam/compatibilitytools.d").expanduser(),
        resolved_root / "compatibilitytools.d" if resolved_root is not None else None,
    ):
        if cand is not None and cand.is_dir() and cand not in compat_dirs:
            compat_dirs.append(cand)

    for compat_dir in compat_dirs:
        try:
            tools = sorted(
                compat_dir.iterdir(), key=lambda p: p.name.lower(), reverse=True
            )
        except OSError:
            continue
        for tool_dir in tools:
            if not tool_dir.is_dir():
                continue
            for rel_bin in (("files", "bin", "wine"), ("dist", "bin", "wine")):
                wine_bin = tool_dir.joinpath(*rel_bin)
                if _probe_wine_binary(wine_bin):
                    return wine_bin

    return None


def read_scaler_version(release_dir: Path) -> str:
    """Read HelixSR-Scaler version from HelixSR-Scaler-package.txt, defaulting to 2.3.1."""
    pkg_file = Path(release_dir) / "helixsr-scaler" / "HelixSR-Scaler-package.txt"
    if not pkg_file.is_file():
        return "2.3.1"
    try:
        for raw_line in pkg_file.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw_line.strip()
            if not line or line.startswith(("#", ";")):
                continue
            if "=" in line:
                key, val = line.split("=", 1)
                if key.strip().lower() in ("version", "scaler_version") and val.strip():
                    return val.strip().lstrip("vV")
                continue
            return line.lstrip("vV")
    except OSError:
        pass
    return "2.3.1"


def resolve_asi_plugins_dir(exe_path: Path) -> Path:
    """Return OptiScaler plugins dir if OptiScaler folder exists, else legacy plugins dir."""
    exe_path = Path(exe_path)
    opti_dir = exe_path / "OptiScaler"
    if opti_dir.is_dir():
        return opti_dir / "plugins"
    return exe_path / "plugins"


def ensure_asi_bridge_deployed(exe_path: Path, plugin_path: Path) -> bool:
    """Deploy HelixSRDeckyBridge.asi if OptiScaler is configured in the game directory."""
    exe_path = Path(exe_path)
    plugin_path = Path(plugin_path)

    opti_ini = exe_path / "OptiScaler.ini"
    files_marker = exe_path / "HelixSR-Scaler.files"
    if not opti_ini.is_file() and not files_marker.is_file():
        return False

    uid, gid, _, _ = _resolve_target_user()
    opti_sub = exe_path / "OptiScaler"
    if opti_sub.is_dir():
        stale_asi = exe_path / "plugins" / "HelixSRDeckyBridge.asi"
        try:
            if stale_asi.is_file():
                stale_asi.unlink()
        except OSError:
            pass

    target_plugins_dir = resolve_asi_plugins_dir(exe_path)
    asi_src = plugin_path / "bin" / "HelixSRDeckyBridge.asi"
    if not asi_src.is_file():
        return False

    modified = False
    try:
        target_plugins_dir.mkdir(parents=True, exist_ok=True)
        _chown_tree_if_root(target_plugins_dir, uid, gid)
        target_asi = target_plugins_dir / "HelixSRDeckyBridge.asi"
        
        needs_copy = True
        if target_asi.is_file():
            try:
                if target_asi.read_bytes() == asi_src.read_bytes():
                    needs_copy = False
            except OSError:
                pass

        if needs_copy:
            shutil.copy2(asi_src, target_asi)
            _chown_tree_if_root(target_asi, uid, gid)
            modified = True
    except OSError:
        pass

    if opti_ini.is_file():
        try:
            doc = IniDocument.from_file(opti_ini)
            current_val = doc.get("Plugins", "LoadAsiPlugins")
            if str(current_val).strip().lower() != "true":
                doc.set("Plugins", "LoadAsiPlugins", "true")
                doc.save(opti_ini)
                _chown_tree_if_root(opti_ini, uid, gid)
                modified = True
        except OSError:
            pass

    return modified


def _build_subprocess_env(
    runtime_dir: Path,
    steam_root: Path | None = None,
    include_proton_path: bool = True,
) -> tuple[dict[str, str], dict[str, Any]]:
    uid, gid, home_dir, username = _resolve_target_user()
    xdg_data_home = runtime_dir / "xdg_data"
    xdg_data_home.mkdir(parents=True, exist_ok=True)
    _chown_tree_if_root(xdg_data_home, uid, gid)

    env = os.environ.copy()
    # Pop restricted/unwanted env vars
    for pop_key in ("PYTHONHOME", "PYTHONPATH", "LD_PRELOAD", "_MEIPASS", "APPDIR"):
        env.pop(pop_key, None)
    if "LD_LIBRARY_PATH_ORIG" in env:
        env["LD_LIBRARY_PATH"] = env["LD_LIBRARY_PATH_ORIG"]

    env["HOME"] = home_dir
    env["USER"] = username
    env["LOGNAME"] = username
    env["XDG_DATA_HOME"] = str(xdg_data_home)
    env["NO_COLOR"] = "1"
    if ca_bundle := find_ca_bundle():
        env["SSL_CERT_FILE"] = ca_bundle
        env["REQUESTS_CA_BUNDLE"] = ca_bundle

    if include_proton_path:
        proton_wine = find_proton_runtime(steam_root)
        if proton_wine is not None:
            bin_dir = str(proton_wine.parent)
            existing_path = env.get("PATH", "/usr/bin:/bin")
            if bin_dir not in existing_path.split(":"):
                env["PATH"] = f"{bin_dir}:{existing_path}"

    user_kwargs: dict[str, Any] = {}
    if os.geteuid() == 0 and uid != 0:
        user_kwargs["user"] = uid
        user_kwargs["group"] = gid

    return env, user_kwargs


def _parse_bridge_json(stdout: str) -> dict[str, Any] | None:
    text = stdout.strip()
    if not text:
        return None
    try:
        data = json.loads(text)
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError:
        pass
    for line in reversed(text.splitlines()):
        stripped = line.strip()
        if stripped.startswith("{") and stripped.endswith("}"):
            try:
                data = json.loads(stripped)
                if isinstance(data, dict):
                    return data
            except json.JSONDecodeError:
                continue
    return None


def _parse_text_status(stdout: str) -> dict[str, Any]:
    low = stdout.lower()
    version_match = re.search(
        r"(?:installed[_\s]+version|version)\s*[:=]\s*([^\s,;]+)",
        stdout,
        re.IGNORECASE,
    )
    return {
        "installed_version": version_match.group(1) if version_match else None,
        "network_ready": "network_ready=true" in low or "network: ready" in low,
        "fg_ready": "fg_ready=true" in low or "fg: ready" in low,
        "hlx_ready": "hlx_ready=true" in low or "hlx: ready" in low,
        "k_available": "k_available=true" in low or "preset-k available" in low,
        "k_ready": "k_ready=true" in low or "preset-k: ready" in low,
    }


def get_build_status(
    release_dir: Path,
    runtime_dir: Path | None = None,
) -> dict[str, Any]:
    """Query HelixSR build readiness via helixsr_bridge.py (or helixsr-setup.py fallback)."""
    release_path = Path(release_dir)
    if not release_path.is_dir():
        raise FileNotFoundError(f"Release directory does not exist: {release_path}")

    resolved_runtime = _infer_runtime_dir(release_path, runtime_dir)
    env, user_kwargs = _build_subprocess_env(
        resolved_runtime, include_proton_path=False
    )
    scaler_version = read_scaler_version(release_path)

    bridge_py = release_path / "setup" / "helixsr_bridge.py"
    setup_py = release_path / "helixsr-setup.py"

    if bridge_py.is_file():
        cmd = ["python3", str(bridge_py), str(release_path), "status"]
    elif setup_py.is_file():
        helix_sub = release_path / "HelixSR"
        target_arg = helix_sub if helix_sub.is_dir() else release_path
        cmd = ["python3", str(setup_py), str(target_arg), "--status"]
    else:
        raise FileNotFoundError(
            f"Neither setup/helixsr_bridge.py nor helixsr-setup.py found in {release_path}"
        )

    proc = subprocess.run(
        cmd,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        env=env,
        cwd=str(release_path),
        timeout=10,
        start_new_session=True,
        **user_kwargs,
    )

    parsed = _parse_bridge_json(proc.stdout)
    if parsed is None:
        if proc.returncode != 0 and not proc.stdout.strip():
            err = proc.stderr.strip() or f"Status command failed ({proc.returncode})"
            raise RuntimeError(err)
        parsed = _parse_text_status(proc.stdout)

    network_ready = bool(parsed.get("network_ready", False))
    fg_ready = bool(parsed.get("fg_ready", False))
    hlx_ready = bool(parsed.get("hlx_ready", False))
    installed_version = parsed.get("installed_version") or parsed.get("version")
    if not installed_version and (network_ready or hlx_ready):
        installed_version = release_path.name

    return {
        "installed_version": installed_version,
        "scaler_version": scaler_version,
        "network_ready": network_ready,
        "fg_ready": fg_ready,
        "hlx_ready": hlx_ready,
        "k_available": bool(parsed.get("k_available", False)),
        "k_ready": bool(parsed.get("k_ready", False)),
        "release_dir": str(release_path),
    }


def _classify_stage(line: str, current_stage: str, current_pct: int) -> tuple[str, int]:
    low = line.lower()
    for stage, pct, keywords in STAGE_RULES:
        if any(kw in low for kw in keywords):
            return stage, max(current_pct, pct)
    return current_stage, current_pct


async def _emit_progress(
    progress_cb: ProgressCallback | None,
    stage: str,
    percent: int,
    message: str,
) -> None:
    if progress_cb is None:
        return
    res = progress_cb(stage, max(0, min(100, int(percent))), message)
    if inspect.isawaitable(res):
        await res


async def run_global_build(
    release_dir: Path,
    build_preset_k: bool = False,
    no_fg: bool = True,
    vulkan: bool = False,
    rebuild: bool = False,
    progress_cb: ProgressCallback | None = None,
    cancel_event: Any = None,
    runtime_dir: Path | None = None,
    steam_root: Path | None = None,
) -> dict[str, Any]:
    """Run helixsr-setup.sh in a PTY subprocess and stream stage progress."""
    release_path = Path(release_dir)
    setup_sh = release_path / "helixsr-setup.sh"
    if not setup_sh.is_file():
        raise FileNotFoundError(f"helixsr-setup.sh not found in {release_path}")

    resolved_runtime = _infer_runtime_dir(release_path, runtime_dir)
    uid, gid, _, _ = _resolve_target_user()
    env, user_kwargs = _build_subprocess_env(
        resolved_runtime, steam_root=steam_root, include_proton_path=True
    )
    if os.geteuid() == 0 and user_kwargs.get("user", 0) != 0:
        _chown_tree_if_root(
            release_path, user_kwargs["user"], user_kwargs["group"]
        )

    cmd = ["bash", str(setup_sh), "--yes"]
    if build_preset_k:
        cmd.append("--preset-k")
    if no_fg:
        cmd.append("--no-fg")
    if vulkan:
        cmd.append("--vulkan")
    if rebuild:
        cmd.append("--rebuild")

    await _emit_progress(progress_cb, "starting", 2, "Starting HelixSR setup...")

    master_fd, slave_fd = pty.openpty()
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[bytes | None] = asyncio.Queue()
    reader_registered = False
    proc: asyncio.subprocess.Process | None = None

    def _on_pty_readable() -> None:
        try:
            chunk = os.read(master_fd, 4096)
        except OSError as exc:
            if exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                return
            queue.put_nowait(None)
            try:
                loop.remove_reader(master_fd)
            except Exception:
                pass
            return

        if not chunk:
            queue.put_nowait(None)
            try:
                loop.remove_reader(master_fd)
            except Exception:
                pass
        else:
            queue.put_nowait(chunk)

    try:
        os.set_blocking(master_fd, False)
        loop.add_reader(master_fd, _on_pty_readable)
        reader_registered = True

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=slave_fd,
            stdout=slave_fd,
            stderr=slave_fd,
            env=env,
            cwd=str(release_path),
            start_new_session=True,
            close_fds=True,
            **user_kwargs,
        )
    finally:
        try:
            os.close(slave_fd)
        except OSError:
            pass

    current_stage = "starting"
    current_pct = 2
    buffer = ""
    log_tail: deque[str] = deque(maxlen=40)
    cancelled = False

    async def _terminate_proc_group() -> None:
        if proc is None or proc.returncode is not None:
            return
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(proc.pid, sig)
            except ProcessLookupError:
                return
            except OSError:
                try:
                    proc.send_signal(sig)
                except ProcessLookupError:
                    return
            try:
                await asyncio.wait_for(proc.wait(), timeout=1.5)
                return
            except asyncio.TimeoutError:
                continue

    try:
        eof_reached = False
        last_output_mono = time.monotonic()
        idle_timeout_sec: float = 600.0
        all_lines: list[str] = []

        while not eof_reached:
            if cancel_event is not None and cancel_event.is_set():
                cancelled = True
                await _terminate_proc_group()
                break

            if time.monotonic() - last_output_mono > idle_timeout_sec:
                cancelled = True
                await _terminate_proc_group()
                await _emit_progress(
                    progress_cb, "error", current_pct, "HelixSR build timed out (no output)."
                )
                break

            try:
                chunk = await asyncio.wait_for(queue.get(), timeout=0.25)
            except asyncio.TimeoutError:
                if proc.returncode is not None and queue.empty():
                    break
                continue

            if chunk is None:
                eof_reached = True
                break

            last_output_mono = time.monotonic()
            text = chunk.decode("utf-8", errors="replace")
            buffer += text.replace("\r\n", "\n").replace("\r", "\n")
            while "\n" in buffer:
                raw_line, buffer = buffer.split("\n", 1)
                clean_line = ANSI_ESCAPE_RE.sub("", raw_line).strip()
                if not clean_line:
                    continue
                log_tail.append(clean_line)
                all_lines.append(clean_line)
                current_stage, current_pct = _classify_stage(
                    clean_line, current_stage, current_pct
                )
                await _emit_progress(
                    progress_cb, current_stage, current_pct, clean_line
                )

        if buffer.strip() and not cancelled:
            clean_tail = ANSI_ESCAPE_RE.sub("", buffer).strip()
            if clean_tail:
                log_tail.append(clean_tail)
                all_lines.append(clean_tail)
                current_stage, current_pct = _classify_stage(
                    clean_tail, current_stage, current_pct
                )
                await _emit_progress(
                    progress_cb, current_stage, current_pct, clean_tail
                )

        # Write stripped log lines to resolved_runtime / "logs" / "last_build.log"
        try:
            logs_dir = resolved_runtime / "logs"
            logs_dir.mkdir(parents=True, exist_ok=True)
            _chown_tree_if_root(logs_dir, uid, gid)
            build_log_path = logs_dir / "last_build.log"
            build_log_path.write_text("\n".join(all_lines) + ("\n" if all_lines else ""), encoding="utf-8")
            _chown_tree_if_root(build_log_path, uid, gid)
        except OSError:
            pass

        if cancelled:
            await _emit_progress(
                progress_cb, "cancelled", current_pct, "HelixSR build cancelled"
            )
            return {
                "ok": False,
                "cancelled": True,
                "error": "HelixSR build cancelled",
                "log_tail": list(log_tail),
            }

        returncode = await proc.wait()
        if returncode != 0:
            err_msg = (
                log_tail[-1]
                if log_tail
                else f"helixsr-setup.sh exited with code {returncode}"
            )
            return {
                "ok": False,
                "cancelled": False,
                "returncode": returncode,
                "error": err_msg,
                "log_tail": list(log_tail),
            }

        status = get_build_status(release_path, runtime_dir=resolved_runtime)
        await _emit_progress(progress_cb, "done", 100, "HelixSR build complete")
        return {
            "ok": True,
            "cancelled": False,
            "returncode": 0,
            "status": status,
            "log_tail": list(log_tail),
        }
    finally:
        if reader_registered:
            try:
                loop.remove_reader(master_fd)
            except Exception:
                pass
        try:
            os.close(master_fd)
        except OSError:
            pass


def _manifests_path(settings_dir: Path) -> Path:
    return Path(settings_dir) / "manifests.json"


def load_manifests(settings_dir: Path) -> dict[str, dict[str, Any]]:
    """Load recorded per-game patch manifests from settings_dir/manifests.json."""
    path = _manifests_path(settings_dir)
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}

    if isinstance(raw, dict):
        if "games" in raw and isinstance(raw["games"], dict):
            return {str(k): v for k, v in raw["games"].items() if isinstance(v, dict)}
        return {str(k): v for k, v in raw.items() if isinstance(v, dict)}

    if isinstance(raw, list):
        out: dict[str, dict[str, Any]] = {}
        for item in raw:
            if isinstance(item, dict) and item.get("app_id") is not None:
                out[str(item["app_id"])] = item
        return out

    return {}


def _save_manifests(settings_dir: Path, manifests: dict[str, dict[str, Any]]) -> None:
    path = _manifests_path(settings_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(manifests, fh, indent=2)
            fh.write("\n")
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _manifest_key(app_id: int, exe_dir: Path) -> str:
    if int(app_id) > 0:
        return str(int(app_id))
    return f"path:{exe_dir}"


def _run_bridge_command(
    release_path: Path,
    args: list[str],
    runtime_dir: Path,
) -> dict[str, Any]:
    bridge_py = release_path / "setup" / "helixsr_bridge.py"
    if not bridge_py.is_file():
        raise FileNotFoundError(f"helixsr_bridge.py not found at {bridge_py}")

    env, user_kwargs = _build_subprocess_env(runtime_dir, include_proton_path=False)
    cmd = ["python3", str(bridge_py), str(release_path), *args]
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        env=env,
        cwd=str(release_path),
        timeout=120,
        **user_kwargs,
    )

    parsed = _parse_bridge_json(proc.stdout)
    if proc.returncode != 0 or (parsed is not None and not parsed.get("ok", True)):
        err_msg = (
            (parsed.get("error") if parsed else None)
            or proc.stderr.strip()
            or proc.stdout.strip()
            or f"helixsr_bridge.py exited with code {proc.returncode}"
        )
        raise RuntimeError(err_msg)

    if parsed is None:
        return {"ok": True, "stdout": proc.stdout.strip()}
    if not parsed.get("ok"):
        raise RuntimeError(str(parsed.get("error") or "Bridge command failed"))
    return parsed


def apply_to_game(
    release_dir: Path,
    plugin_dir: Path,
    settings_dir: Path,
    app_id: int,
    exe_dir: str,
    way: str,
    proxy_dll: str = "dxgi.dll",
    fg_on: bool = False,
    runtime_dir: Path | None = None,
) -> dict[str, Any]:
    """Install (way='s'|'f') or remove (way='r') HelixSR for a game directory."""
    if way not in ("s", "f", "r"):
        raise ValueError(f"Unsupported method way={way!r}; expected 's', 'f', or 'r'")

    release_path = Path(release_dir)
    plugin_path = Path(plugin_dir)
    settings_path = Path(settings_dir)
    exe_path = Path(exe_dir)
    resolved_runtime = _infer_runtime_dir(release_path, runtime_dir)
    uid, gid, _, _ = _resolve_target_user()

    if way in ("s", "f") and not exe_path.is_dir():
        raise FileNotFoundError(f"Game executable directory does not exist: {exe_path}")

    # Guard at top: check if game is running or updating
    busy, reason = is_game_running_or_updating(app_id, exe_path)
    if busy:
        raise RuntimeError(reason or "Game is currently running or updating. Close the game before applying or removing HelixSR.")

    if os.geteuid() == 0 and uid != 0 and exe_path.is_dir():
        pass

    manifests = load_manifests(settings_path)
    key = _manifest_key(app_id, exe_path)

    if way == "s":
        compat_prof = GAME_COMPAT_PROFILES.get(int(app_id), {})
        if compat_prof.get("dx11_scaler_bridge"):
            fg_on = False

        scaler_dir = release_path / "helixsr-scaler"
        scaler_ver = read_scaler_version(release_path)
        _run_bridge_command(
            release_path,
            [
                "install",
                "--game",
                str(exe_path),
                "--way",
                "scaler",
                "--scaler",
                str(scaler_dir),
                "--scaler-version",
                scaler_ver,
                "--scaler-name",
                proxy_dll,
                "--fg",
                "on" if fg_on else "off",
            ],
            runtime_dir=resolved_runtime,
        )

        ensure_asi_bridge_deployed(exe_path, plugin_path)

        opti_path = exe_path / "OptiScaler.ini"
        if opti_path.is_file():
            try:
                opti_doc = IniDocument.from_file(opti_path)
                opti_doc.set("Plugins", "LoadAsiPlugins", "true")
                if compat_prof.get("dx11_scaler_bridge"):
                    opti_doc.set("Upscalers", "Dx11Upscaler", "ffx_12")
                    opti_doc.set("FrameGen", "Enabled", "false")
                    opti_doc.set("FrameGen", "FGInput", "nofg")
                opti_doc.save(opti_path)
                _chown_tree_if_root(opti_path, uid, gid)
            except OSError:
                pass

        manifests[key] = {
            "app_id": int(app_id),
            "exe_dir": str(exe_path),
            "way": "s",
            "proxy_dll": proxy_dll,
            "fg_on": bool(fg_on),
            "release_tag": release_path.name,
            "updated_at": time.time(),
        }
        _save_manifests(settings_path, manifests)

        return {
            "ok": True,
            "way": "s",
            "app_id": int(app_id),
            "exe_dir": str(exe_path),
            "proxy_dll": proxy_dll,
            "launch_override_dll": Path(proxy_dll).stem,
            "message": f"Installed HelixSR-Scaler ({proxy_dll})",
        }

    if way == "f":
        _run_bridge_command(
            release_path,
            [
                "install",
                "--game",
                str(exe_path),
                "--way",
                "fsr",
            ],
            runtime_dir=resolved_runtime,
        )

        manifests[key] = {
            "app_id": int(app_id),
            "exe_dir": str(exe_path),
            "way": "f",
            "proxy_dll": None,
            "fg_on": False,
            "release_tag": release_path.name,
            "updated_at": time.time(),
        }
        _save_manifests(settings_path, manifests)

        return {
            "ok": True,
            "way": "f",
            "app_id": int(app_id),
            "exe_dir": str(exe_path),
            "proxy_dll": None,
            "launch_override_dll": None,
            "message": "Installed HelixSR FSR 3.1 drop-in",
        }

    # way == "r"
    for cleanup_path in (
        exe_path / "OptiScaler" / "plugins" / "HelixSRDeckyBridge.asi",
        exe_path / "plugins" / "HelixSRDeckyBridge.asi",
        exe_path / ".helixsr_decky_cmd.ini",
        exe_path / ".helixsr_decky_state.json",
    ):
        try:
            cleanup_path.unlink(missing_ok=True)
        except OSError:
            pass

    if exe_path.is_dir():
        _run_bridge_command(
            release_path,
            ["remove", "--game", str(exe_path)],
            runtime_dir=resolved_runtime,
        )

    manifests.pop(key, None)
    _save_manifests(settings_path, manifests)

    return {
        "ok": True,
        "way": "r",
        "app_id": int(app_id),
        "exe_dir": str(exe_path),
        "proxy_dll": None,
        "launch_override_dll": None,
        "message": "Removed HelixSR from game directory",
    }


def update_all_patched_games(
    release_dir: Path,
    plugin_dir: Path,
    settings_dir: Path,
    runtime_dir: Path | None = None,
) -> dict[str, Any]:
    """Re-apply the active HelixSR release to every previously patched game."""
    release_path = Path(release_dir)
    plugin_path = Path(plugin_dir)
    settings_path = Path(settings_dir)
    resolved_runtime = _infer_runtime_dir(release_path, runtime_dir)

    manifests = load_manifests(settings_path)
    details: list[dict[str, Any]] = []
    updated_count = 0
    failed_count = 0

    for entry in manifests.values():
        way = str(entry.get("way") or "")
        if way not in ("s", "f"):
            continue
        app_id = int(entry.get("app_id") or 0)
        exe_dir = str(entry.get("exe_dir") or "")
        proxy_dll = str(entry.get("proxy_dll") or "dxgi.dll")
        fg_on = bool(entry.get("fg_on", False))
        game_name = str(entry.get("name") or Path(exe_dir).name or app_id)

        try:
            saved_fsr: dict[str, str] = {}
            saved_scaler: dict[str, str] = {}
            if way == "f" and exe_dir:
                saved_fsr = read_fsr_dropin_settings(Path(exe_dir))
            elif way == "s" and exe_dir:
                saved_scaler = read_scaler_settings(Path(exe_dir))

            apply_to_game(
                release_dir=release_path,
                plugin_dir=plugin_path,
                settings_dir=settings_path,
                app_id=app_id,
                exe_dir=exe_dir,
                way=way,
                proxy_dll=proxy_dll,
                fg_on=fg_on,
                runtime_dir=resolved_runtime,
            )

            if way == "f" and saved_fsr and exe_dir:
                write_fsr_dropin_settings(Path(exe_dir), saved_fsr)
            elif way == "s" and saved_scaler and exe_dir:
                write_scaler_settings(Path(exe_dir), saved_scaler)
                opti_ini = Path(exe_dir) / "OptiScaler.ini"
                if opti_ini.is_file():
                    try:
                        doc = IniDocument.from_file(opti_ini)
                        doc.set("Plugins", "LoadAsiPlugins", "true")
                        doc.save(opti_ini)
                    except OSError:
                        pass

            updated_count += 1
            details.append(
                {
                    "app_id": app_id,
                    "name": game_name,
                    "exe_dir": exe_dir,
                    "ok": True,
                }
            )
        except Exception as exc:
            failed_count += 1
            details.append(
                {
                    "app_id": app_id,
                    "name": game_name,
                    "exe_dir": exe_dir,
                    "ok": False,
                    "error": str(exc),
                }
            )

    return {
        "ok": failed_count == 0,
        "updated_count": updated_count,
        "failed_count": failed_count,
        "total": updated_count + failed_count,
        "details": details,
    }
