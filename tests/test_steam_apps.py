"""Unit tests for py_modules/helixsr_decky/steam_apps.py."""

from __future__ import annotations

import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
PY_MODULES_DIR = ROOT_DIR / "py_modules"
if str(PY_MODULES_DIR) not in sys.path:
    sys.path.insert(0, str(PY_MODULES_DIR))

from helixsr_decky.steam_apps import (  # noqa: E402
    inspect_game_dir,
    list_steam_apps,
    parse_shortcuts_vdf,
    parse_vdf,
    resolve_game_exe_dir,
)


def _bvdf_str(key: str, val: str) -> bytes:
    return b"\x01" + key.encode("utf-8") + b"\x00" + val.encode("utf-8") + b"\x00"


def _bvdf_int32(key: str, val: int) -> bytes:
    return b"\x02" + key.encode("utf-8") + b"\x00" + struct.pack("<i", val)


def _bvdf_map(key: str, body: bytes) -> bytes:
    return b"\x00" + key.encode("utf-8") + b"\x00" + body + b"\x08"


class TestParseVdf(unittest.TestCase):
    """Tests for text VDF/ACF parsing."""

    def test_nested_braces_comments_and_escaped_quotes(self) -> None:
        vdf_text = '\ufeff// Header comment\n"AppState"\n{\n  "appid" "123456"\n  // Inline comment\n  "name" "Test \\"Quoted\\" Game\\nLine2"\n  "UserConfig"\n  {\n    "language" "english"\n    "BetaKey" "alpha\\\\beta"\n  }\n}\n'
        parsed = parse_vdf(vdf_text)
        self.assertIn("AppState", parsed)
        app_state = parsed["AppState"]
        self.assertEqual(app_state["appid"], "123456")
        self.assertEqual(app_state["name"], 'Test "Quoted" Game\nLine2')
        self.assertEqual(app_state["UserConfig"]["language"], "english")
        self.assertEqual(app_state["UserConfig"]["BetaKey"], "alpha\\beta")

    def test_empty_input(self) -> None:
        self.assertEqual(parse_vdf(""), {})


class TestParseShortcutsVdf(unittest.TestCase):
    """Tests for binary shortcuts.vdf parsing."""

    def test_multiple_shortcuts_and_negative_appid(self) -> None:
        signed_appid = -123456789
        expected_uint32 = signed_appid & 0xFFFFFFFF

        entry0 = (
            _bvdf_int32("appid", signed_appid)
            + _bvdf_str("AppName", "NonSteam Alpha")
            + _bvdf_str("Exe", '"/games/Alpha/alpha.exe"')
            + _bvdf_str("StartDir", '"/games/Alpha"')
            + _bvdf_str("LaunchOptions", "MANGOHUD=1 %command%")
            + _bvdf_int32("LastPlayTime", 1700000100)
        )
        entry1 = (
            _bvdf_int32("appid", 987654321)
            + _bvdf_str("AppName", "NonSteam Beta")
            + _bvdf_str("Exe", "/games/Beta/beta.exe")
            + _bvdf_str("StartDir", "/games/Beta")
            + _bvdf_str("LaunchOptions", "")
            + _bvdf_int32("LastPlayTime", 1700000200)
        )

        payload = _bvdf_map(
            "shortcuts",
            _bvdf_map("0", entry0) + _bvdf_map("1", entry1),
        ) + b"\x08"

        entries = parse_shortcuts_vdf(payload)
        self.assertEqual(len(entries), 2)

        self.assertEqual(entries[0]["appid"], expected_uint32)
        self.assertEqual(entries[0]["AppName"], "NonSteam Alpha")
        self.assertEqual(entries[0]["Exe"], "/games/Alpha/alpha.exe")
        self.assertEqual(entries[0]["StartDir"], "/games/Alpha")
        self.assertEqual(entries[0]["LaunchOptions"], "MANGOHUD=1 %command%")
        self.assertEqual(entries[0]["LastPlayTime"], 1700000100)

        self.assertEqual(entries[1]["appid"], 987654321)
        self.assertEqual(entries[1]["AppName"], "NonSteam Beta")
        self.assertEqual(entries[1]["Exe"], "/games/Beta/beta.exe")
        self.assertEqual(entries[1]["StartDir"], "/games/Beta")

    def test_zero_appid_falls_back_to_deterministic_crc32_id(self) -> None:
        entry = (
            _bvdf_int32("appid", 0)
            + _bvdf_str("AppName", "ZeroId Game")
            + _bvdf_str("Exe", '"/games/Zero/zero.exe"')
            + _bvdf_str("StartDir", '"/games/Zero"')
            + _bvdf_str("LaunchOptions", "")
            + _bvdf_int32("LastPlayTime", 1700000300)
        )
        payload = _bvdf_map("shortcuts", _bvdf_map("0", entry)) + b"\x08"
        entries = parse_shortcuts_vdf(payload)
        self.assertEqual(len(entries), 1)
        self.assertGreaterEqual(entries[0]["appid"], 0x80000000)
        self.assertEqual(parse_shortcuts_vdf(payload)[0]["appid"], entries[0]["appid"])


class TestResolveGameExeDir(unittest.TestCase):
    """Tests for game executable directory discovery and ranking."""

    def test_ue_shipping_ranks_above_root_launcher_and_skips_redist(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "MyUEGame"
            root.mkdir()
            (root / "GameLauncher.exe").write_bytes(b"MZ" + b"\x00" * 512)

            redist_dir = root / "_CommonRedist" / "vcredist"
            redist_dir.mkdir(parents=True)
            (redist_dir / "vc_redist.x64.exe").write_bytes(b"MZ" + b"\x00" * 4096)

            crash_dir = root / "CrashReport"
            crash_dir.mkdir()
            (crash_dir / "CrashReportClient.exe").write_bytes(b"MZ" + b"\x00" * 4096)

            win64_dir = root / "MyGame" / "Binaries" / "Win64"
            win64_dir.mkdir(parents=True)
            (win64_dir / "MyGame-Win64-Shipping.exe").write_bytes(b"MZ" + b"\x00" * 2048)

            best, candidates = resolve_game_exe_dir(root)
            self.assertEqual(best, win64_dir)
            self.assertEqual(candidates[0], str(win64_dir))
            self.assertNotIn(str(redist_dir), candidates)
            self.assertNotIn(str(crash_dir), candidates)

    def test_unity_player_dll_bonus(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "UnityGame"
            tools_dir = root / "Tools"
            unity_dir = root / "App"
            tools_dir.mkdir(parents=True)
            unity_dir.mkdir(parents=True)

            (tools_dir / "helper.exe").write_bytes(b"MZ" + b"\x00" * 2048)
            (unity_dir / "UnityGame.exe").write_bytes(b"MZ" + b"\x00" * 1024)
            (unity_dir / "UnityPlayer.dll").write_bytes(b"MZ")

            best, _ = resolve_game_exe_dir(root)
            self.assertEqual(best, unity_dir)


class TestInspectGameDir(unittest.TestCase):
    """Tests for upscaler, anticheat, and HelixSR install state inspection."""

    def test_detects_upscalers_anticheat_and_scaler_install(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            game_dir = Path(tmp) / "ScalerGame"
            exe_dir = game_dir / "Game" / "Binaries" / "Win64"
            exe_dir.mkdir(parents=True)
            (exe_dir / "Game-Win64-Shipping.exe").write_bytes(b"MZ")
            (exe_dir / "nvngx_dlss.dll").write_bytes(b"MZ")
            (exe_dir / "libxess.dll").write_bytes(b"MZ")
            (exe_dir / "amd_fidelityfx_upscaler_dx12.dll").write_bytes(b"MZ")
            (game_dir / "EasyAntiCheat").mkdir()
            (exe_dir / "BattlEye_Launcher.exe").write_bytes(b"MZ")
            (exe_dir / "HelixSR-Scaler.files").write_text(
                "version=2.3.1\nname=dxgi.dll\n",
                encoding="utf-8",
            )

            info = inspect_game_dir(str(game_dir), app_id=420, name="Scaler Game")
            self.assertEqual(info["exe_dir"], str(exe_dir))
            self.assertEqual(info["native_upscalers"], ["DLSS", "XeSS", "FSR3.1"])
            self.assertIn("EasyAntiCheat", info["anticheat"])
            self.assertIn("BattlEye", info["anticheat"])
            self.assertEqual(info["installed_way"], "scaler")
            self.assertEqual(info["installed_version"], "2.3.1")
            self.assertEqual(info["proxy_dll"], "dxgi.dll")
            self.assertEqual(info["recommended_way"], "s")

    def test_detects_fsr_dropin_install_and_recommends_f(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            game_dir = Path(tmp) / "FsrOnlyGame"
            game_dir.mkdir(parents=True)
            (game_dir / "FsrGame.exe").write_bytes(b"MZ")
            (game_dir / "amd_fidelityfx_upscaler_dx12.dll").write_bytes(b"MZ")
            (game_dir / "helixsr-install.json").write_text(
                json.dumps({"version": "v1.4.0"}),
                encoding="utf-8",
            )

            info = inspect_game_dir(str(game_dir), app_id=555, name="FSR Game")
            self.assertEqual(info["native_upscalers"], ["FSR3.1"])
            self.assertEqual(info["fsr31_targets"], ["amd_fidelityfx_upscaler_dx12.dll"])
            self.assertEqual(info["installed_way"], "fsr")
            self.assertEqual(info["installed_version"], "v1.4.0")
            self.assertEqual(info["recommended_way"], "f")


class TestListSteamApps(unittest.TestCase):
    """Tests for combining Steam library apps and non-Steam shortcuts."""

    def test_filters_steam_tools_and_combines_shortcuts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            steam_root = Path(tmp) / "Steam"
            steamapps = steam_root / "steamapps"
            common = steamapps / "common"
            common.mkdir(parents=True)

            # libraryfolders.vdf pointing to steam_root itself
            (steamapps / "libraryfolders.vdf").write_text(
                f'"libraryfolders"\n{{\n  "0"\n  {{\n    "path" "{steam_root}"\n  }}\n}}\n',
                encoding="utf-8",
            )

            # Real game
            game_dir = common / "CoolGame"
            game_dir.mkdir()
            (game_dir / "CoolGame.exe").write_bytes(b"MZ")
            (steamapps / "appmanifest_1091500.acf").write_text(
                '"AppState"\n{\n  "appid" "1091500"\n  "name" "Cool Game"\n  "installdir" "CoolGame"\n  "LastPlayed" "1700000100"\n}\n',
                encoding="utf-8",
            )

            # Filtered tools
            for app_id, name, folder in (
                (1493710, "Proton Experimental", "Proton - Experimental"),
                (1628350, "Steam Linux Runtime 3.0 (sniper)", "SteamLinuxRuntime_sniper"),
                (228980, "Steamworks Common Redistributables", "Steamworks Shared"),
            ):
                tool_dir = common / folder
                tool_dir.mkdir()
                (tool_dir / "tool.exe").write_bytes(b"MZ")
                (steamapps / f"appmanifest_{app_id}.acf").write_text(
                    f'"AppState"\n{{\n  "appid" "{app_id}"\n  "name" "{name}"\n  "installdir" "{folder}"\n  "LastPlayed" "1700000500"\n}}\n',
                    encoding="utf-8",
                )

            # Non-Steam shortcut
            shortcut_dir = Path(tmp) / "CustomGame"
            shortcut_dir.mkdir()
            shortcut_exe = shortcut_dir / "CustomGame.exe"
            shortcut_exe.write_bytes(b"MZ")

            config_dir = steam_root / "userdata" / "12345" / "config"
            config_dir.mkdir(parents=True)
            shortcut_entry = (
                _bvdf_int32("appid", -42)
                + _bvdf_str("AppName", "Custom Shortcut")
                + _bvdf_str("Exe", f'"{shortcut_exe}"')
                + _bvdf_str("StartDir", f'"{shortcut_dir}"')
                + _bvdf_str("LaunchOptions", 'WINEDLLOVERRIDES="dxgi=n,b" %command%')
                + _bvdf_int32("LastPlayTime", 1700000300)
            )
            (config_dir / "shortcuts.vdf").write_bytes(
                _bvdf_map("shortcuts", _bvdf_map("0", shortcut_entry)) + b"\x08"
            )

            apps = list_steam_apps(steam_root)
            self.assertEqual(len(apps), 2)
            # Sorted by LastPlayed descending: shortcut (1700000300) then Cool Game (1700000100)
            self.assertEqual(apps[0]["name"], "Custom Shortcut")
            self.assertTrue(apps[0]["is_shortcut"])
            self.assertEqual(apps[0]["appid" if "appid" in apps[0] else "app_id"], -42 & 0xFFFFFFFF)
            self.assertEqual(apps[0]["launch_options"], 'WINEDLLOVERRIDES="dxgi=n,b" %command%')

            self.assertEqual(apps[1]["name"], "Cool Game")
            self.assertFalse(apps[1]["is_shortcut"])
            self.assertEqual(apps[1]["app_id"], 1091500)


if __name__ == "__main__":
    unittest.main()
