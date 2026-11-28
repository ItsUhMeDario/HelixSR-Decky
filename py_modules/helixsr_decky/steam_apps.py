"""Steam library and non-Steam shortcut discovery for HelixSR-Decky."""

from __future__ import annotations

import json
import os
import struct
import tempfile
import zlib
from pathlib import Path
from typing import Any

from .constants import ANTICHEAT_SIGNATURES, FSR31_DLL_NAMES

_SKIP_SCAN_DIRS: frozenset[str] = frozenset(
    {
        "helixsr",
        "helixsr-scaler-backup",
        "__pycache__",
        "redists",
        "_commonredist",
        "directx",
        "redist",
        "support",
        "crashreport",
    }
)

_SKIP_UPSCALER_SCAN_DIRS: frozenset[str] = frozenset(
    {
        "helixsr",
        "helixsr-scaler-backup",
        "optiscaler",
        "backups",
        "backup",
    }
)

_PENALIZED_EXE_TOKENS: tuple[str, ...] = (
    "crash",
    "unins",
    "setup",
    "redist",
    "launcher",
    "updater",
)

_STEAM_TOOL_NAME_TOKENS: tuple[str, ...] = (
    "proton",
    "steamlinuxruntime",
    "steam linux runtime",
    "steamworks",
    "steamvr",
)

_STEAM_TOOL_APPIDS: frozenset[int] = frozenset(
    {
        228980,   # Steamworks Common Redistributables
        250820,   # SteamVR
        1070560,  # Steam Linux Runtime 1.0 (scout)
        1391110,  # Steam Linux Runtime 2.0 (soldier)
        1628350,  # Steam Linux Runtime 3.0 (sniper)
    }
)


def _strip_outer_quotes(value: str) -> str:
    s = value.strip()
    if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
        return s[1:-1]
    return s


def _get_ci(mapping: dict[str, Any], key: str, default: Any = None) -> Any:
    if key in mapping:
        return mapping[key]
    lower_key = key.lower()
    for k, v in mapping.items():
        if k.lower() == lower_key:
            return v
    return default


def parse_vdf(text: str) -> dict[str, Any]:
    """Parse Valve KeyValues text format (VDF/ACF) into nested dicts."""
    if not text:
        return {}
    if text.startswith("\ufeff"):
        text = text[1:]

    tokens: list[tuple[str, str]] = []
    n = len(text)
    i = 0

    while i < n:
        ch = text[i]
        if ch.isspace():
            i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            nl = text.find("\n", i + 2)
            i = n if nl == -1 else nl + 1
            continue
        if ch in ("{", "}"):
            tokens.append(("BRACE", ch))
            i += 1
            continue
        if ch == '"':
            i += 1
            buf: list[str] = []
            while i < n:
                c = text[i]
                if c == "\\":
                    if i + 1 < n:
                        nxt = text[i + 1]
                        if nxt == "n":
                            buf.append("\n")
                        elif nxt == "t":
                            buf.append("\t")
                        elif nxt in ('"', "\\"):
                            buf.append(nxt)
                        else:
                            buf.append(nxt)
                        i += 2
                        continue
                    i += 1
                    break
                if c == '"':
                    i += 1
                    break
                buf.append(c)
                i += 1
            tokens.append(("STR", "".join(buf)))
            continue

        # Unquoted token
        start = i
        while i < n and not text[i].isspace() and text[i] not in ("{", "}", '"'):
            if text[i] == "/" and i + 1 < n and text[i + 1] == "/":
                break
            i += 1
        word = text[start:i]
        if word:
            tokens.append(("STR", word))

    idx = 0
    num_tokens = len(tokens)

    def _parse_map(stop_on_brace: bool) -> dict[str, Any]:
        nonlocal idx
        result: dict[str, Any] = {}
        while idx < num_tokens:
            kind, val = tokens[idx]
            if kind == "BRACE":
                if val == "}":
                    if stop_on_brace:
                        idx += 1
                        return result
                    idx += 1
                    continue
                idx += 1
                continue

            key = val
            idx += 1
            if idx >= num_tokens:
                break

            next_kind, next_val = tokens[idx]
            if next_kind == "BRACE" and next_val == "{":
                idx += 1
                result[key] = _parse_map(stop_on_brace=True)
            elif next_kind == "STR":
                idx += 1
                result[key] = next_val
            elif next_kind == "BRACE" and next_val == "}":
                if stop_on_brace:
                    idx += 1
                    return result
        return result

    return _parse_map(stop_on_brace=False)


def parse_shortcuts_vdf(data: bytes) -> list[dict[str, Any]]:
    """Parse Steam binary userdata/*/config/shortcuts.vdf into shortcut dicts."""
    if not data:
        return []

    pos = 0
    length = len(data)

    def _read_cstring() -> str:
        nonlocal pos
        if pos >= length:
            raise ValueError("Unexpected EOF reading binary VDF string")
        end = data.find(b"\x00", pos)
        if end == -1:
            raw = data[pos:]
            pos = length
        else:
            raw = data[pos:end]
            pos = end + 1
        return raw.decode("utf-8", errors="replace")

    def _read_map() -> dict[str, Any]:
        nonlocal pos
        out: dict[str, Any] = {}
        while pos < length:
            tag = data[pos]
            pos += 1
            if tag == 0x08:
                return out
            key = _read_cstring()
            if tag == 0x00:
                out[key] = _read_map()
            elif tag == 0x01:
                out[key] = _read_cstring()
            elif tag == 0x02:
                if pos + 4 > length:
                    raise ValueError("Unexpected EOF reading uint32 in binary VDF")
                (val,) = struct.unpack_from("<I", data, pos)
                pos += 4
                out[key] = val & 0xFFFFFFFF
            elif tag == 0x03:
                if pos + 4 > length:
                    raise ValueError("Unexpected EOF reading float32 in binary VDF")
                (val,) = struct.unpack_from("<f", data, pos)
                pos += 4
                out[key] = val
            elif tag in (0x07, 0x0A):
                if pos + 8 > length:
                    raise ValueError("Unexpected EOF reading 64-bit int in binary VDF")
                fmt = "<Q" if tag == 0x07 else "<q"
                (val,) = struct.unpack_from(fmt, data, pos)
                pos += 8
                out[key] = val
            else:
                raise ValueError(f"Unsupported binary VDF tag 0x{tag:02x}")
        return out

    try:
        root = _read_map()
    except (ValueError, struct.error):
        return []

    shortcuts_map = _get_ci(root, "shortcuts")
    if not isinstance(shortcuts_map, dict):
        return []

    entries: list[dict[str, Any]] = []
    for raw_entry in shortcuts_map.values():
        if not isinstance(raw_entry, dict):
            continue
        raw_appid = _get_ci(raw_entry, "appid", 0)
        try:
            appid = int(raw_appid) & 0xFFFFFFFF
        except (TypeError, ValueError):
            appid = 0

        app_name = str(_get_ci(raw_entry, "AppName", "") or "")
        exe = _strip_outer_quotes(str(_get_ci(raw_entry, "Exe", "") or ""))
        if appid == 0 and (exe or app_name):
            appid = (
                zlib.crc32(f"{exe}{app_name}".encode("utf-8")) | 0x80000000
            ) & 0xFFFFFFFF
        start_dir = _strip_outer_quotes(str(_get_ci(raw_entry, "StartDir", "") or ""))
        launch_options = str(_get_ci(raw_entry, "LaunchOptions", "") or "")
        raw_last_played = _get_ci(raw_entry, "LastPlayTime", 0)
        try:
            last_played = int(raw_last_played)
        except (TypeError, ValueError):
            last_played = 0

        entries.append(
            {
                "appid": appid,
                "AppName": app_name,
                "Exe": exe,
                "StartDir": start_dir,
                "LaunchOptions": launch_options,
                "LastPlayTime": last_played,
            }
        )

    return entries


def get_steam_root() -> Path | None:
    """Locate the Steam installation root directory on Linux/SteamOS."""
    candidates: list[Path] = []
    decky_user_home = os.environ.get("DECKY_USER_HOME", "").strip()
    if decky_user_home:
        candidates.append(Path(decky_user_home) / ".local" / "share" / "Steam")

    candidates.extend(
        [
            Path("~/.local/share/Steam"),
            Path("~/.steam/steam"),
            Path("~/.steam/root"),
            Path("~/.var/app/com.valvesoftware.Steam/.local/share/Steam"),
            Path("/home/deck/.local/share/Steam"),
        ]
    )
    for raw in candidates:
        expanded = raw.expanduser()
        if expanded.is_dir():
            return expanded
    return None


def get_library_folders(steam_root: Path | None = None) -> list[Path]:
    """Return all valid Steam library folder Paths from libraryfolders.vdf."""
    root = steam_root or get_steam_root()
    if root is None or not root.is_dir():
        return []

    folders: list[Path] = []
    seen: set[str] = set()

    def _add(p: Path) -> None:
        try:
            resolved = str(p.resolve())
        except OSError:
            resolved = str(p)
        if resolved not in seen and p.is_dir():
            seen.add(resolved)
            folders.append(p)

    _add(root)

    vdf_path = root / "steamapps" / "libraryfolders.vdf"
    if vdf_path.is_file():
        try:
            parsed = parse_vdf(vdf_path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            parsed = {}
        lib_section = _get_ci(parsed, "libraryfolders")
        if isinstance(lib_section, dict):
            for entry in lib_section.values():
                if isinstance(entry, dict):
                    path_str = _get_ci(entry, "path")
                    if isinstance(path_str, str) and path_str.strip():
                        _add(Path(path_str.strip()))
                elif isinstance(entry, str) and entry.strip():
                    _add(Path(entry.strip()))

    return folders


def _resolve_valid_shortcut_exe(
    install_dir: Path, shortcut_exe: str | None
) -> Path | None:
    if not shortcut_exe:
        return None
    cleaned = _strip_outer_quotes(shortcut_exe)
    if not cleaned:
        return None
    candidate = Path(cleaned)
    candidates = [candidate]
    if not candidate.is_absolute():
        candidates.insert(0, install_dir / candidate)

    for p in candidates:
        try:
            if p.is_file() and p.suffix.lower() == ".exe":
                return p
        except OSError:
            continue
    return None


def _is_ffx_dll(filename_lower: str) -> bool:
    return filename_lower.startswith("amd_fidelityfx_") and filename_lower.endswith(
        ".dll"
    )


def resolve_game_exe_dir(
    install_dir: Path, shortcut_exe: str | None = None
) -> tuple[Path | None, list[str]]:
    """Find the most likely game binary directory and ranked candidate directories."""
    shortcut_path = _resolve_valid_shortcut_exe(install_dir, shortcut_exe)
    prioritized_dir = shortcut_path.parent if shortcut_path is not None else None

    if not install_dir.is_dir():
        if prioritized_dir is not None and prioritized_dir.is_dir():
            return prioritized_dir, [str(prioritized_dir)]
        return None, []

    dir_records: list[dict[str, Any]] = []
    global_max_size = 0
    install_alnum = "".join(ch for ch in install_dir.name.lower() if ch.isalnum())

    for current_root, dirs, files in os.walk(install_dir):
        cur_path = Path(current_root)
        try:
            rel_parts = cur_path.relative_to(install_dir).parts
        except ValueError:
            rel_parts = ()

        depth = len(rel_parts)
        if depth >= 8:
            dirs[:] = []
        else:
            dirs[:] = [
                d for d in dirs if d.lower() not in _SKIP_SCAN_DIRS
            ]

        exe_files = [f for f in files if f.lower().endswith(".exe")]
        if not exe_files:
            continue

        files_lower = {f.lower() for f in files}
        rel_posix_lower = "/".join(rel_parts).lower()

        dir_bonus = 0
        if "engine/binaries" in rel_posix_lower:
            dir_bonus -= 80
        elif "binaries/win64" in rel_posix_lower or "binaries/win32" in rel_posix_lower:
            dir_bonus += 80
        if depth == 0:
            dir_bonus += 25
        if "unityplayer.dll" in files_lower:
            dir_bonus += 50
        if (
            "nvngx_dlss.dll" in files_lower
            or "libxess.dll" in files_lower
            or any(_is_ffx_dll(f) for f in files_lower)
        ):
            dir_bonus += 60

        best_exe_score: int | None = None
        dir_max_size = 0

        for exe_name in exe_files:
            exe_lower = exe_name.lower()
            exe_score = 0
            if exe_lower.endswith("-win64-shipping.exe"):
                exe_score += 100
            exe_stem_alnum = "".join(
                ch for ch in Path(exe_name).stem.lower() if ch.isalnum()
            )
            if install_alnum and exe_stem_alnum and exe_stem_alnum == install_alnum:
                exe_score += 40
            if any(tok in exe_lower for tok in _PENALIZED_EXE_TOKENS):
                exe_score -= 80
            if best_exe_score is None or exe_score > best_exe_score:
                best_exe_score = exe_score

            try:
                sz = (cur_path / exe_name).stat().st_size
            except OSError:
                sz = 0
            if sz > dir_max_size:
                dir_max_size = sz

        if dir_max_size > global_max_size:
            global_max_size = dir_max_size

        dir_records.append(
            {
                "path": cur_path,
                "base_score": (best_exe_score or 0) + dir_bonus,
                "max_size": dir_max_size,
                "depth": depth,
            }
        )

    for rec in dir_records:
        size_bonus = (
            int(round(20 * (rec["max_size"] / global_max_size)))
            if global_max_size > 0
            else 0
        )
        rec["total_score"] = rec["base_score"] + size_bonus

    dir_records.sort(
        key=lambda r: (-r["total_score"], r["depth"], str(r["path"]).lower())
    )
    ranked_paths: list[Path] = [r["path"] for r in dir_records]

    if prioritized_dir is not None and prioritized_dir.is_dir():
        try:
            prio_resolved = prioritized_dir.resolve()
        except OSError:
            prio_resolved = prioritized_dir
        filtered = []
        for p in ranked_paths:
            try:
                if p.resolve() == prio_resolved:
                    continue
            except OSError:
                if p == prioritized_dir:
                    continue
            filtered.append(p)
        ranked_paths = [prioritized_dir] + filtered

    if not ranked_paths:
        return None, []
    return ranked_paths[0], [str(p) for p in ranked_paths]


def _should_skip_upscaler_dir(dir_name: str) -> bool:
    low = dir_name.lower()
    return low in _SKIP_UPSCALER_SCAN_DIRS or "backup" in low


def _read_scaler_files_metadata(exe_dir: Path) -> tuple[str | None, str | None]:
    meta_file = exe_dir / "HelixSR-Scaler.files"
    if not meta_file.is_file():
        return None, None
    version: str | None = None
    proxy_dll: str | None = None
    try:
        for line in meta_file.read_text(encoding="utf-8", errors="replace").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith(("#", ";")):
                continue
            if "=" not in stripped:
                continue
            k, v = stripped.split("=", 1)
            k_low = k.strip().lower()
            v_clean = v.strip()
            if k_low == "version" and v_clean:
                version = v_clean
            elif k_low == "name" and v_clean:
                proxy_dll = v_clean
    except OSError:
        pass
    return version, proxy_dll


def _read_fsr_install_version(dir_path: Path) -> str | None:
    manifest = dir_path / "helixsr-install.json"
    if not manifest.is_file():
        return None
    try:
        data = json.loads(manifest.read_text(encoding="utf-8", errors="replace"))
        if isinstance(data, dict):
            ver = data.get("version")
            if isinstance(ver, str) and ver.strip():
                return ver.strip()
    except (OSError, json.JSONDecodeError):
        pass
    return None


def _read_json_dict(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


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


def _detect_live_install_state(
    best_dir: Path | None,
    install_path: Path,
    fsr31_targets: list[str],
) -> tuple[str, str | None, str | None]:
    """Check live files on disk in best_dir and fsr31_targets parent dirs."""
    installed_way = "none"
    installed_version: str | None = None
    proxy_dll: str | None = None

    if best_dir is not None and best_dir.is_dir():
        if (best_dir / "HelixSR-Scaler.files").is_file() or (
            best_dir / "OptiScaler.ini"
        ).is_file():
            installed_way = "scaler"
            installed_version, proxy_dll = _read_scaler_files_metadata(best_dir)
        elif (best_dir / "helixsr-install.json").is_file():
            installed_way = "fsr"
            installed_version = _read_fsr_install_version(best_dir)

    if installed_way == "none":
        for rel_target in fsr31_targets:
            target_path = Path(rel_target)
            target_dir = (
                target_path.parent
                if target_path.is_absolute()
                else (install_path / target_path).parent
            )
            if (target_dir / "helixsr-install.json").is_file():
                installed_way = "fsr"
                installed_version = _read_fsr_install_version(target_dir)
                break

    return installed_way, installed_version, proxy_dll


def read_steam_launch_options(steam_root: Path | None, app_id: int) -> str:
    """Read Steam LaunchOptions for app_id from userdata/*/config/localconfig.vdf."""
    if not app_id:
        return ""
    root = steam_root or get_steam_root()
    if root is None or not root.is_dir():
        return ""
    userdata_dir = root / "userdata"
    if not userdata_dir.is_dir():
        return ""

    def _safe_mtime_ns(p: Path) -> int:
        try:
            return p.stat().st_mtime_ns
        except OSError:
            return 0

    cfg_files = sorted(
        userdata_dir.glob("*/config/localconfig.vdf"),
        key=_safe_mtime_ns,
        reverse=True,
    )
    app_key = str(int(app_id) & 0xFFFFFFFF)

    for cfg_path in cfg_files:
        try:
            parsed = parse_vdf(cfg_path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        node: Any = parsed
        for section in (
            "userlocalconfigstore",
            "software",
            "valve",
            "steam",
            "apps",
            app_key,
        ):
            if not isinstance(node, dict):
                node = None
                break
            node = _get_ci(node, section)
        if isinstance(node, dict):
            launch_opts = _get_ci(node, "launchoptions")
            if isinstance(launch_opts, str):
                return launch_opts

    return ""


def inspect_game_dir(
    install_dir: str,
    app_id: int = 0,
    name: str = "",
    shortcut_exe: str | None = None,
    exe_dir_override: str | None = None,
) -> dict[str, Any]:
    """Inspect a game directory for binaries, native upscalers, anticheat, and HelixSR state."""
    install_path = Path(install_dir)
    best_dir, exe_candidates = resolve_game_exe_dir(
        install_path, shortcut_exe=shortcut_exe
    )

    if exe_dir_override:
        override_path = Path(exe_dir_override)
        if override_path.is_dir():
            best_dir = override_path
            override_str = str(override_path)
            if override_str not in exe_candidates:
                exe_candidates = [override_str] + exe_candidates

    found_upscalers: set[str] = set()
    fsr31_targets: list[str] = []
    seen_targets: set[str] = set()
    found_anticheat: set[str] = set()

    fsr31_lower_names = {n.lower() for n in FSR31_DLL_NAMES}

    def _scan_tree(root: Path, relative_base: Path) -> None:
        if not root.is_dir():
            return
        for cur_root, dirs, files in os.walk(root):
            cur_path = Path(cur_root)
            try:
                depth = len(cur_path.relative_to(root).parts)
            except ValueError:
                depth = 0

            for d in dirs:
                d_low = d.lower()
                for sig in ANTICHEAT_SIGNATURES:
                    if sig.lower() in d_low:
                        found_anticheat.add(sig)

            if depth >= 8:
                dirs[:] = []
            else:
                dirs[:] = [d for d in dirs if not _should_skip_upscaler_dir(d)]

            for fname in files:
                f_low = fname.lower()
                for sig in ANTICHEAT_SIGNATURES:
                    if sig.lower() in f_low:
                        found_anticheat.add(sig)

                if f_low == "nvngx_dlss.dll":
                    found_upscalers.add("DLSS")
                elif f_low == "libxess.dll":
                    found_upscalers.add("XeSS")
                elif f_low.startswith("ffx_fsr2") and f_low.endswith(".dll"):
                    found_upscalers.add("FSR2")
                elif f_low in fsr31_lower_names:
                    found_upscalers.add("FSR3.1")

                if _is_ffx_dll(f_low):
                    full_dll = cur_path / fname
                    try:
                        rel_str = full_dll.relative_to(relative_base).as_posix()
                    except ValueError:
                        rel_str = full_dll.as_posix()
                    if rel_str not in seen_targets:
                        seen_targets.add(rel_str)
                        fsr31_targets.append(rel_str)

    _scan_tree(install_path, install_path)
    if best_dir is not None and best_dir.is_dir():
        try:
            best_dir.relative_to(install_path)
        except ValueError:
            _scan_tree(best_dir, install_path)

    upscaler_order = ("DLSS", "XeSS", "FSR2", "FSR3.1")
    native_upscalers = [u for u in upscaler_order if u in found_upscalers]
    fsr31_targets.sort()
    anticheat = [sig for sig in ANTICHEAT_SIGNATURES if sig in found_anticheat]

    installed_way, installed_version, proxy_dll = _detect_live_install_state(
        best_dir, install_path, fsr31_targets
    )

    if (
        fsr31_targets
        and "DLSS" not in found_upscalers
        and "XeSS" not in found_upscalers
    ):
        recommended_way = "f"
    else:
        recommended_way = "s"

    return {
        "app_id": int(app_id) & 0xFFFFFFFF if app_id else 0,
        "name": name,
        "is_shortcut": bool(shortcut_exe),
        "install_dir": str(install_path),
        "exe_dir": str(best_dir) if best_dir is not None else None,
        "exe_candidates": exe_candidates,
        "native_upscalers": native_upscalers,
        "fsr31_targets": fsr31_targets,
        "anticheat": anticheat,
        "recommended_way": recommended_way,
        "installed_way": installed_way,
        "installed_version": installed_version,
        "proxy_dll": proxy_dll,
        "launch_options": "",
    }


def inspect_game_cached(
    install_dir: str,
    app_id: int = 0,
    name: str = "",
    shortcut_exe: str | None = None,
    exe_dir_override: str | None = None,
    cache_dir: Path | None = None,
    force_refresh: bool = False,
    steam_root: Path | None = None,
) -> dict[str, Any]:
    """Inspect a game with disk-cached deep scan fields and live HelixSR state checks."""
    install_path = Path(install_dir)
    try:
        install_mtime_ns: int | None = install_path.stat().st_mtime_ns
    except OSError:
        install_mtime_ns = None

    cache_path = Path(cache_dir) / "game_inspect_cache.json" if cache_dir is not None else None
    cache_key = f"{install_dir}|{exe_dir_override or ''}"
    cached_entry: dict[str, Any] | None = None

    if cache_path is not None and not force_refresh and install_mtime_ns is not None:
        cache_data = _read_json_dict(cache_path)
        candidate = cache_data.get(cache_key)
        if isinstance(candidate, dict) and candidate.get("mtime_ns") == install_mtime_ns:
            cached_exe_dir = candidate.get("exe_dir")
            if cached_exe_dir is None or Path(str(cached_exe_dir)).is_dir():
                cached_entry = candidate

    if cached_entry is not None:
        raw_exe_dir = cached_entry.get("exe_dir")
        best_dir = Path(str(raw_exe_dir)) if raw_exe_dir else None
        fsr31_targets = [str(t) for t in (cached_entry.get("fsr31_targets") or [])]
        installed_way, installed_version, proxy_dll = _detect_live_install_state(
            best_dir, install_path, fsr31_targets
        )
        result: dict[str, Any] = {
            "app_id": int(app_id) & 0xFFFFFFFF if app_id else 0,
            "name": name,
            "is_shortcut": bool(shortcut_exe),
            "install_dir": str(install_path),
            "exe_dir": str(best_dir) if best_dir is not None else None,
            "exe_candidates": list(cached_entry.get("exe_candidates") or []),
            "native_upscalers": list(cached_entry.get("native_upscalers") or []),
            "fsr31_targets": fsr31_targets,
            "anticheat": list(cached_entry.get("anticheat") or []),
            "recommended_way": str(cached_entry.get("recommended_way") or "s"),
            "installed_way": installed_way,
            "installed_version": installed_version,
            "proxy_dll": proxy_dll,
            "launch_options": "",
        }
    else:
        result = inspect_game_dir(
            install_dir,
            app_id=app_id,
            name=name,
            shortcut_exe=shortcut_exe,
            exe_dir_override=exe_dir_override,
        )
        if cache_path is not None and install_mtime_ns is not None:
            cache_data = _read_json_dict(cache_path)
            cache_data[cache_key] = {
                "mtime_ns": install_mtime_ns,
                "exe_dir": result["exe_dir"],
                "exe_candidates": result["exe_candidates"],
                "native_upscalers": result["native_upscalers"],
                "fsr31_targets": result["fsr31_targets"],
                "anticheat": result["anticheat"],
                "recommended_way": result["recommended_way"],
            }
            _atomic_write_json(cache_path, cache_data)

    if not result["is_shortcut"] and not result.get("launch_options") and app_id:
        result["launch_options"] = read_steam_launch_options(
            steam_root, int(app_id) & 0xFFFFFFFF
        )

    return result


def _is_steam_tool(app_id: int, name: str) -> bool:
    if app_id in _STEAM_TOOL_APPIDS:
        return True
    name_low = name.lower()
    return any(tok in name_low for tok in _STEAM_TOOL_NAME_TOKENS)


def _collect_raw_steam_entries(root: Path) -> list[dict[str, Any]]:
    """Parse Steam app manifests and non-Steam shortcuts without directory walking."""
    entries: list[dict[str, Any]] = []
    seen_app_ids: set[int] = set()

    for lib_folder in get_library_folders(root):
        steamapps_dir = lib_folder / "steamapps"
        if not steamapps_dir.is_dir():
            continue
        common_dir = steamapps_dir / "common"
        for acf_path in sorted(steamapps_dir.glob("appmanifest_*.acf")):
            try:
                parsed = parse_vdf(
                    acf_path.read_text(encoding="utf-8", errors="replace")
                )
            except OSError:
                continue
            app_state = _get_ci(parsed, "AppState")
            if not isinstance(app_state, dict):
                continue

            raw_appid = _get_ci(app_state, "appid")
            try:
                app_id = int(raw_appid) & 0xFFFFFFFF
            except (TypeError, ValueError):
                continue

            name = str(_get_ci(app_state, "name", "") or "").strip()
            installdir_name = str(_get_ci(app_state, "installdir", "") or "").strip()
            if not installdir_name or _is_steam_tool(app_id, name):
                continue

            install_path = common_dir / installdir_name
            if not install_path.is_dir():
                continue

            raw_last_played = _get_ci(app_state, "LastPlayed", 0)
            try:
                last_played = int(raw_last_played)
            except (TypeError, ValueError):
                last_played = 0

            if app_id in seen_app_ids:
                continue
            seen_app_ids.add(app_id)

            entries.append(
                {
                    "app_id": app_id,
                    "name": name or installdir_name,
                    "install_path": install_path,
                    "last_played": last_played,
                    "is_shortcut": False,
                    "shortcut_exe": None,
                    "launch_options": "",
                }
            )

    userdata_dir = root / "userdata"
    if userdata_dir.is_dir():
        for shortcuts_file in sorted(userdata_dir.glob("*/config/shortcuts.vdf")):
            try:
                raw_bytes = shortcuts_file.read_bytes()
            except OSError:
                continue
            for entry in parse_shortcuts_vdf(raw_bytes):
                app_id = entry["appid"]
                if app_id and app_id in seen_app_ids:
                    continue

                exe_str = entry["Exe"]
                start_dir_str = entry["StartDir"]
                install_path: Path | None = None
                if start_dir_str and Path(start_dir_str).is_dir():
                    install_path = Path(start_dir_str)
                elif exe_str:
                    parent = Path(exe_str).parent
                    if parent.is_dir():
                        install_path = parent

                if install_path is None:
                    continue

                if app_id:
                    seen_app_ids.add(app_id)

                entries.append(
                    {
                        "app_id": app_id,
                        "name": entry["AppName"] or install_path.name,
                        "install_path": install_path,
                        "last_played": entry["LastPlayTime"],
                        "is_shortcut": True,
                        "shortcut_exe": exe_str or None,
                        "launch_options": entry["LaunchOptions"],
                    }
                )

    return entries


def _find_manifest_for_app(
    manifests: dict[str, dict[str, Any]] | None,
    app_id: int,
    install_path: Path,
) -> dict[str, Any] | None:
    if not manifests:
        return None
    if app_id > 0:
        direct = manifests.get(str(app_id))
        if isinstance(direct, dict):
            return direct
    path_key = manifests.get(f"path:{install_path}")
    if isinstance(path_key, dict):
        return path_key
    install_str = str(install_path)
    for item in manifests.values():
        if not isinstance(item, dict):
            continue
        if app_id > 0 and int(item.get("app_id") or 0) == app_id:
            return item
        m_exe = str(item.get("exe_dir") or "")
        if m_exe and (m_exe == install_str or m_exe.startswith(install_str + "/")):
            return item
    return None


def list_steam_apps_fast(
    steam_root: Path | None = None,
    cache_dir: Path | None = None,
    manifests: dict[str, dict[str, Any]] | None = None,
    force_refresh: bool = False,
) -> list[dict[str, Any]]:
    """Fast cached Steam game enumeration without os.walk or deep directory inspection."""
    root = steam_root or get_steam_root()
    if root is None or not root.is_dir():
        return []

    steamapps_fp: list[list[Any]] = []
    for lib_folder in get_library_folders(root):
        steamapps_dir = lib_folder / "steamapps"
        if not steamapps_dir.is_dir():
            continue
        try:
            steamapps_fp.append([str(steamapps_dir), steamapps_dir.stat().st_mtime_ns])
        except OSError:
            steamapps_fp.append([str(steamapps_dir), 0])

    shortcuts_fp: list[list[Any]] = []
    userdata_dir = root / "userdata"
    if userdata_dir.is_dir():
        for shortcuts_file in sorted(userdata_dir.glob("*/config/shortcuts.vdf")):
            try:
                shortcuts_fp.append([str(shortcuts_file), shortcuts_file.stat().st_mtime_ns])
            except OSError:
                shortcuts_fp.append([str(shortcuts_file), 0])

    manifests_fp: list[list[Any]] = []
    if manifests:
        for key in sorted(manifests.keys()):
            val = manifests[key]
            if isinstance(val, dict):
                manifests_fp.append(
                    [
                        str(key),
                        val.get("way"),
                        val.get("proxy_dll"),
                        val.get("exe_dir"),
                    ]
                )

    fingerprint: dict[str, Any] = {
        "steam_root": str(root),
        "steamapps": steamapps_fp,
        "shortcuts": shortcuts_fp,
        "manifests": manifests_fp,
    }

    cache_path = Path(cache_dir) / "games_list_cache.json" if cache_dir is not None else None
    if cache_path is not None and not force_refresh:
        cached = _read_json_dict(cache_path)
        if cached.get("fingerprint") == fingerprint and isinstance(cached.get("games"), list):
            return list(cached["games"])

    collected: list[tuple[int, dict[str, Any]]] = []
    for raw_entry in _collect_raw_steam_entries(root):
        app_id = int(raw_entry["app_id"])
        install_path: Path = raw_entry["install_path"]
        manifest = _find_manifest_for_app(manifests, app_id, install_path)

        installed_way = "none"
        installed_version: str | None = None
        proxy_dll: str | None = None
        exe_dir_str: str | None = None

        if manifest is not None:
            m_way = str(manifest.get("way") or "")
            m_exe_dir = str(manifest.get("exe_dir") or "")
            if m_exe_dir:
                exe_dir_str = m_exe_dir
            if m_way == "s":
                installed_way = "scaler"
                proxy_dll = manifest.get("proxy_dll")
                installed_version = manifest.get("release_tag")
                if m_exe_dir and Path(m_exe_dir).is_dir():
                    ver, file_proxy = _read_scaler_files_metadata(Path(m_exe_dir))
                    if ver:
                        installed_version = ver
                    if file_proxy:
                        proxy_dll = file_proxy
            elif m_way == "f":
                installed_way = "fsr"
                installed_version = manifest.get("release_tag")
                if m_exe_dir and Path(m_exe_dir).is_dir():
                    ver = _read_fsr_install_version(Path(m_exe_dir))
                    if ver:
                        installed_version = ver

        if installed_way == "none":
            check_dirs = [install_path]
            shortcut_exe = raw_entry.get("shortcut_exe")
            if shortcut_exe:
                sc_parent = Path(str(shortcut_exe)).parent
                if sc_parent != install_path and sc_parent.is_dir():
                    check_dirs.insert(0, sc_parent)
            for check_dir in check_dirs:
                if (check_dir / "OptiScaler.ini").is_file() or (
                    check_dir / "HelixSR-Scaler.files"
                ).is_file():
                    installed_way = "scaler"
                    installed_version, proxy_dll = _read_scaler_files_metadata(check_dir)
                    exe_dir_str = exe_dir_str or str(check_dir)
                    break
                if (check_dir / "helixsr-install.json").is_file():
                    installed_way = "fsr"
                    installed_version = _read_fsr_install_version(check_dir)
                    exe_dir_str = exe_dir_str or str(check_dir)
                    break

        info: dict[str, Any] = {
            "app_id": app_id,
            "name": raw_entry["name"],
            "is_shortcut": bool(raw_entry["is_shortcut"]),
            "shortcut_exe": raw_entry["shortcut_exe"],
            "install_dir": str(install_path),
            "exe_dir": exe_dir_str,
            "exe_candidates": [],
            "native_upscalers": [],
            "fsr31_targets": [],
            "anticheat": [],
            "recommended_way": "s",
            "installed_way": installed_way,
            "installed_version": installed_version,
            "proxy_dll": proxy_dll,
            "launch_options": raw_entry["launch_options"],
        }
        collected.append((int(raw_entry["last_played"]), info))

    collected.sort(key=lambda item: (-item[0], item[1]["name"].lower()))
    games = [item[1] for item in collected]

    if cache_path is not None:
        _atomic_write_json(
            cache_path,
            {"fingerprint": fingerprint, "games": games},
        )

    return games


def list_steam_apps(steam_root: Path | None = None) -> list[dict[str, Any]]:
    """Enumerate installed Steam games and non-Steam shortcuts sorted by LastPlayed."""
    root = steam_root or get_steam_root()
    if root is None or not root.is_dir():
        return []

    collected: list[tuple[int, dict[str, Any]]] = []
    for raw_entry in _collect_raw_steam_entries(root):
        info = inspect_game_dir(
            str(raw_entry["install_path"]),
            app_id=raw_entry["app_id"],
            name=raw_entry["name"],
            shortcut_exe=raw_entry["shortcut_exe"],
        )
        info["is_shortcut"] = bool(raw_entry["is_shortcut"])
        if raw_entry["is_shortcut"]:
            info["launch_options"] = raw_entry["launch_options"]
        collected.append((int(raw_entry["last_played"]), info))

    collected.sort(key=lambda item: (-item[0], item[1]["name"].lower()))
    return [item[1] for item in collected]
