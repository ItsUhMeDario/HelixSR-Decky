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
    inspect_binary_header,
    inspect_game_cached,
    inspect_game_dir,
    is_game_running_or_updating,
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


class TestSteamAppsEnhancements(unittest.TestCase):
    """Tests for RE Engine, RDR2/DX11 compat profiles, PE checks, and anti-cheat matching."""

    def test_re_engine_and_rdr2_compatibility_profiles(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            game_dir = Path(tmp) / "ReEngineGame"
            game_dir.mkdir()
            (game_dir / "re_chunk_000.pak").write_bytes(b"PAK")
            exe_dir = game_dir / "x64"
            exe_dir.mkdir()
            (exe_dir / "game.exe").write_bytes(b"MZ" + b"\x00" * 256)
            (exe_dir / "d3d12.dll").write_bytes(b"MZ")

            info = inspect_game_dir(str(game_dir), app_id=1446780, name="RE Engine Title")
            self.assertTrue(info.get("is_re_engine", True))

            rdr2_dir = Path(tmp) / "RDR2"
            rdr2_exe_dir = rdr2_dir / "x64"
            rdr2_exe_dir.mkdir(parents=True)
            (rdr2_exe_dir / "RDR2.exe").write_bytes(b"MZ" + b"\x00" * 256)
            rdr2_info = inspect_game_dir(str(rdr2_dir), app_id=1174180, name="Red Dead Redemption 2")
            self.assertEqual(rdr2_info.get("preferred_proxy_dll"), "winmm.dll")
            self.assertEqual(rdr2_info.get("required_launch_env"), ["SteamDeck=0"])
            self.assertIn("winmm.dll", rdr2_info.get("compat_note") or "")
            self.assertIn("SteamDeck=0", rdr2_info.get("compat_note") or "")

    def test_pe64_import_directory_beyond_16kb(self) -> None:
        def _build_pe64_with_import(dll_name: bytes) -> bytes:
            # Put .rdata section at file offset 0x5000 (beyond 16 KB) and VA 0x2000
            buf = bytearray(0x6000)
            buf[0:2] = b"MZ"
            pe_off = 0x80
            struct.pack_into("<I", buf, 60, pe_off)
            buf[pe_off:pe_off + 4] = b"PE\x00\x00"
            struct.pack_into("<H", buf, pe_off + 4, 0x8664)   # Machine: x86_64
            struct.pack_into("<H", buf, pe_off + 6, 1)        # NumberOfSections
            opt_size = 240
            struct.pack_into("<H", buf, pe_off + 20, opt_size)
            opt_off = pe_off + 24
            struct.pack_into("<H", buf, opt_off, 0x020B)      # PE32+
            # DataDirectory[1] = Import Table at opt_off + 120
            import_rva = 0x2000
            struct.pack_into("<II", buf, opt_off + 120, import_rva, 40)
            # Section header (.rdata)
            sec_off = opt_off + opt_size
            buf[sec_off:sec_off + 8] = b".rdata\x00\x00"
            struct.pack_into("<IIII", buf, sec_off + 8, 0x1000, 0x2000, 0x1000, 0x5000)
            # Import descriptor at file offset 0x5000: Name RVA = 0x2030 -> file offset 0x5030
            struct.pack_into("<IIIII", buf, 0x5000, 0, 0, 0, 0x2030, 0x2040)
            buf[0x5030:0x5030 + len(dll_name) + 1] = dll_name + b"\x00"
            return bytes(buf)

        with tempfile.TemporaryDirectory() as tmp:
            dx12_exe = Path(tmp) / "dx12.exe"
            dx12_exe.write_bytes(_build_pe64_with_import(b"d3d12.dll"))
            res_dx12 = inspect_binary_header(dx12_exe)
            self.assertEqual(res_dx12["kind"], "pe64")
            self.assertTrue(res_dx12["is_x64_pe"])
            self.assertTrue(res_dx12["imports_d3d12"])

            k32_exe = Path(tmp) / "k32.exe"
            k32_exe.write_bytes(_build_pe64_with_import(b"kernel32.dll"))
            res_k32 = inspect_binary_header(k32_exe)
            self.assertEqual(res_k32["kind"], "pe64")
            self.assertTrue(res_k32["is_x64_pe"])
            self.assertFalse(res_k32["imports_d3d12"])

    def test_is_game_running_or_updating_acf_and_exact_env_match(self) -> None:
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            steam_root = tmp_path / "Steam"
            steamapps = steam_root / "steamapps"
            steamapps.mkdir(parents=True)
            (steamapps / "libraryfolders.vdf").write_text(
                f'"libraryfolders"\n{{\n  "0"\n  {{\n    "path" "{steam_root}"\n  }}\n}}\n',
                encoding="utf-8",
            )
            (steamapps / "appmanifest_123.acf").write_text(
                '"AppState"\n{\n  "appid" "123"\n  "StateFlags" "2"\n}\n',
                encoding="utf-8",
            )

            busy, reason = is_game_running_or_updating(123, steam_root=steam_root)
            self.assertTrue(busy)
            self.assertIn("updating", (reason or "").lower())

            # Mark installed (StateFlags=4) and test /proc environ boundary matching
            (steamapps / "appmanifest_123.acf").write_text(
                '"AppState"\n{\n  "appid" "123"\n  "StateFlags" "4"\n}\n',
                encoding="utf-8",
            )
            fake_proc = tmp_path / "proc"
            other_pid = fake_proc / "999991"
            other_pid.mkdir(parents=True)
            (other_pid / "environ").write_bytes(b"SteamAppId=123456\x00HOME=/home/deck\x00")
            (other_pid / "cmdline").write_bytes(b"/games/other.exe\x00")

            orig_path = Path

            def _fake_path(p: object) -> Path:
                if p == "/proc":
                    return fake_proc
                return orig_path(p)  # type: ignore[arg-type]

            with mock.patch("helixsr_decky.steam_apps.Path", side_effect=_fake_path):
                busy_sub, _ = is_game_running_or_updating(123, steam_root=steam_root)
                self.assertFalse(busy_sub)

                (other_pid / "environ").write_bytes(b"SteamAppId=123\x00HOME=/home/deck\x00")
                busy_exact, reason_exact = is_game_running_or_updating(123, steam_root=steam_root)
                self.assertTrue(busy_exact)
                self.assertIn("close the game", (reason_exact or "").lower())

    def test_inspect_game_cached_clears_unmanaged_proxy_warning_live(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            game_dir = tmp_path / "ProxyGame"
            exe_dir = game_dir / "Binaries"
            exe_dir.mkdir(parents=True)
            (exe_dir / "ProxyGame.exe").write_bytes(b"MZ" + b"\x00" * 256)
            (exe_dir / "dxgi.dll").write_bytes(b"MZ")

            cache_dir = tmp_path / "cache"
            res1 = inspect_game_cached(str(game_dir), app_id=600, name="ProxyGame", cache_dir=cache_dir)
            self.assertIn("unmanaged dxgi.dll", (res1.get("unmanaged_proxy_warning") or "").lower())

            # Patch inside exe_dir without modifying root game_dir mtime
            (exe_dir / "HelixSR-Scaler.files").write_text("version=2.3.1\nname=dxgi.dll\n", encoding="utf-8")
            (exe_dir / "OptiScaler.ini").write_text("[Upscalers]\nDx12Upscaler=auto\n", encoding="utf-8")

            res2 = inspect_game_cached(str(game_dir), app_id=600, name="ProxyGame", cache_dir=cache_dir)
            self.assertEqual(res2["installed_way"], "scaler")
            self.assertIsNone(res2["unmanaged_proxy_warning"])

    def test_pe_checks_and_anticheat_normalization(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            game_dir = Path(tmp) / "CheckedGame"
            exe_dir = game_dir / "Binaries"
            exe_dir.mkdir(parents=True)
            (exe_dir / "linux_bin").write_bytes(b"\x7fELF" + b"\x00" * 100)
            (exe_dir / "eajavelin.exe").write_bytes(b"MZ")
            (exe_dir / "BEClient_x64.dll").write_bytes(b"MZ")

            info = inspect_game_dir(str(game_dir), app_id=999, name="Anticheat Linux Game")
            self.assertIn("unsupported_reason", info)
            self.assertIn("EAAntiCheat", info["anticheat"])
            self.assertIn("BattlEye", info["anticheat"])


if __name__ == "__main__":
    unittest.main()
