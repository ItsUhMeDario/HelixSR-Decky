"""HelixSR-Decky Python modules for Steam discovery, INI management, and live IPC."""

from __future__ import annotations

from .constants import (
    ANTICHEAT_SIGNATURES,
    FSR31_DLL_NAMES,
    GITHUB_RELEASES_LATEST_URL,
    LIVE_SETTING_KEYS,
    PRESETS,
    RESTART_SETTING_KEYS,
    SCALER_PROXY_NAMES,
)
from .ini_manager import (
    IniDocument,
    read_fsr_dropin_settings,
    read_scaler_settings,
    write_fsr_dropin_settings,
    write_scaler_settings,
)
from .live_bridge import (
    CMD_FILENAME,
    STATE_FILENAME,
    read_live_state,
    send_live_update,
    send_toggle_overlay,
)
from .ssl_utils import (
    create_verified_ssl_context,
    find_ca_bundle,
)
from .steam_apps import (
    get_library_folders,
    get_steam_root,
    inspect_game_cached,
    inspect_game_dir,
    list_steam_apps,
    list_steam_apps_fast,
    parse_shortcuts_vdf,
    parse_vdf,
    read_steam_launch_options,
    resolve_game_exe_dir,
)

__all__ = [
    "ANTICHEAT_SIGNATURES",
    "CMD_FILENAME",
    "FSR31_DLL_NAMES",
    "GITHUB_RELEASES_LATEST_URL",
    "IniDocument",
    "LIVE_SETTING_KEYS",
    "PRESETS",
    "RESTART_SETTING_KEYS",
    "SCALER_PROXY_NAMES",
    "STATE_FILENAME",
    "create_verified_ssl_context",
    "find_ca_bundle",
    "get_library_folders",
    "get_steam_root",
    "inspect_game_cached",
    "inspect_game_dir",
    "list_steam_apps",
    "list_steam_apps_fast",
    "parse_shortcuts_vdf",
    "parse_vdf",
    "read_fsr_dropin_settings",
    "read_live_state",
    "read_scaler_settings",
    "read_steam_launch_options",
    "resolve_game_exe_dir",
    "send_live_update",
    "send_toggle_overlay",
    "write_fsr_dropin_settings",
    "write_scaler_settings",
]
