"""Unit and integration tests for ssl_utils, steam_apps caching/fast scan, and main.Plugin RPCs."""

from __future__ import annotations

import importlib
import json
import os
import ssl
import sys
import tempfile
import types
import unittest
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator
from unittest import mock

ROOT_DIR = Path(__file__).resolve().parent.parent
PY_MODULES_DIR = ROOT_DIR / "py_modules"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(PY_MODULES_DIR) not in sys.path:
    sys.path.insert(0, str(PY_MODULES_DIR))

from helixsr_decky import setup_runner, ssl_utils, steam_apps  # noqa: E402
from helixsr_decky.ssl_utils import create_verified_ssl_context, find_ca_bundle  # noqa: E402
from helixsr_decky.steam_apps import (  # noqa: E402
    inspect_game_cached,
    list_steam_apps_fast,
    read_steam_launch_options,
    resolve_game_exe_dir,
)

# Self-signed test X.509 CA certificate so SSL tests never depend on host CA files.
_TEST_CA_PEM = """-----BEGIN CERTIFICATE-----
MIIDETCCAfmgAwIBAgIUHBPB5tplXEoPx6tEMxU7opwVy4QwDQYJKoZIhvcNAQEL
BQAwGDEWMBQGA1UEAwwNSGVsaXhTUlRlc3RDQTAeFw0yNjExMjcyMzE3MTNaFw0z
NjExMjQyMzE3MTNaMBgxFjAUBgNVBAMMDUhlbGl4U1JUZXN0Q0EwggEiMA0GCSqG
SIb3DQEBAQUAA4IBDwAwggEKAoIBAQDEVGn4lQMT8G5olvYVv3po+dQ/X6L4AAUQ
Irl2bUhboLeRQXKFLzFUYcDAfi9inQDOgoDFOZSvZ2tWMPUTXvyWHXHhGwFcqak+
/Y6BiaD1sn2nBsB9rz/7PamgwWUI838gqYVRDOaimWLO9rDZ3jzoTwueKxugSkdM
/Ht9eA0oI+qLaRHMUXBPAKJB9uE4Lr7fzI9ziUCb3yt8VFb0ziSUZnuz7pM97P79
eVP6CXrUl+Tu200aOhNQH7jXCvBQiwz9OS8SGG6rsx8uYZdYfsLFw/gCPTgi5IuT
LvfAnwy8OpZbbOAY1h/TvC+foLL0WV6p+lAl+7tVcFqoiVlF0USDAgMBAAGjUzBR
MB0GA1UdDgQWBBT6tVh+MJmW6FU93ndEOQ8P1UQpsDAfBgNVHSMEGDAWgBT6tVh+
MJmW6FU93ndEOQ8P1UQpsDAPBgNVHRMBAf8EBTADAQH/MA0GCSqGSIb3DQEBCwUA
A4IBAQBqa3UJbeZxQQxd7KhhprJvGOGL94xwsJXakPFm0F18EvXixrG0rQ8AdONz
qMQkxQRb9BZSOcAiX5yJMRe2d6LKhyp8OpERxeToWs3bVGj6w7qqoE5k0V5RvCEv
iL21BMzulcDsMChiTncYwJWa++Xo0Dtnzf5RlSPlASvrMVfhtf9q4qiG7QMVLg6n
hTCwfLUZXnwYukQEQIhVgBhotTmqL3QrD0yURB/WCSZJjg3Lruk3VnX/uafTm09V
AxfYYkMBXxu0yshql2hjLvWUNbZgcPk4U36TPgMWYk09f0+sWRPa/PzDaaM5EY+O
cKiynfnUTGlD4RJuM8+fXGB9SXV0
-----END CERTIFICATE-----
"""


def _write_acf(steamapps_dir: Path, app_id: int, name: str, installdir: str, last_played: int = 1700000000) -> Path:
    acf_path = steamapps_dir / f"appmanifest_{app_id}.acf"
    acf_path.write_text(
        f'"AppState"\n{{\n\t"appid"\t\t"{app_id}"\n\t"name"\t\t"{name}"\n'
        f'\t"installdir"\t\t"{installdir}"\n\t"LastPlayed"\t\t"{last_played}"\n}}\n',
        encoding="utf-8",
    )
    return acf_path


@contextmanager
def _loaded_plugin(tmp_path: Path, decky_user_home: Path | None = None) -> Iterator[tuple[Any, Any]]:
    """Import main.Plugin with a mocked `decky` module and isolated plugin directories."""
    plugin_dir = tmp_path / "plugin"
    runtime_dir = tmp_path / "runtime"
    settings_dir = tmp_path / "settings"
    plugin_dir.mkdir(parents=True, exist_ok=True)
    runtime_dir.mkdir(parents=True, exist_ok=True)
    settings_dir.mkdir(parents=True, exist_ok=True)

    mock_decky = types.SimpleNamespace(
        DECKY_PLUGIN_DIR=str(plugin_dir),
        DECKY_PLUGIN_RUNTIME_DIR=str(runtime_dir),
        DECKY_PLUGIN_SETTINGS_DIR=str(settings_dir),
        logger=mock.MagicMock(),
        emit=mock.AsyncMock(),
    )

    env_patch: dict[str, str] = {}
    if decky_user_home is not None:
        env_patch["DECKY_USER_HOME"] = str(decky_user_home)

    prev_main = sys.modules.pop("main", None)
    try:
        with mock.patch.dict(os.environ, env_patch, clear=False):
            with mock.patch.dict(sys.modules, {"decky": mock_decky}):
                main_mod = importlib.import_module("main")
                yield main_mod, mock_decky
    finally:
        sys.modules.pop("main", None)
        if prev_main is not None:
            sys.modules["main"] = prev_main


class TestSslUtils(unittest.TestCase):
    """Tests for CA bundle discovery, verified SSLContext, and subprocess env injection."""

    def test_find_ca_bundle_prioritizes_ssl_cert_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ca_file = Path(tmp) / "custom-ca.pem"
            ca_file.write_text(_TEST_CA_PEM, encoding="utf-8")

            with mock.patch.dict(os.environ, {"SSL_CERT_FILE": str(ca_file)}):
                self.assertEqual(find_ca_bundle(), str(ca_file))

    def test_find_ca_bundle_falls_back_cleanly_when_unset_or_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fallback_ca = tmp_path / "fallback.pem"
            fallback_ca.write_text(_TEST_CA_PEM, encoding="utf-8")

            clean_env = {k: v for k, v in os.environ.items() if k != "SSL_CERT_FILE"}
            with mock.patch.dict(os.environ, clean_env, clear=True):
                with mock.patch.dict(sys.modules, {"certifi": None}):
                    with mock.patch.object(
                        ssl_utils, "SYSTEM_CA_BUNDLES", (str(tmp_path / "nope.pem"), str(fallback_ca))
                    ):
                        self.assertEqual(find_ca_bundle(), str(fallback_ca))

                    with mock.patch.object(
                        ssl_utils, "SYSTEM_CA_BUNDLES", (str(tmp_path / "missing.pem"),)
                    ):
                        self.assertIsNone(find_ca_bundle())

            with mock.patch.dict(os.environ, {"SSL_CERT_FILE": str(tmp_path / "nonexistent.pem")}):
                result = find_ca_bundle()
                self.assertTrue(result is None or Path(result).is_file())

    def test_create_verified_ssl_context_always_verified_and_loads_bundle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ca_file = Path(tmp) / "test-ca.pem"
            ca_file.write_text(_TEST_CA_PEM, encoding="utf-8")

            with mock.patch.dict(os.environ, {"SSL_CERT_FILE": str(ca_file)}):
                ctx = create_verified_ssl_context()
                self.assertIsInstance(ctx, ssl.SSLContext)
                self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
                self.assertTrue(ctx.check_hostname)
                self.assertEqual(ctx.cert_store_stats()["x509"], 1)

        with mock.patch("helixsr_decky.ssl_utils.find_ca_bundle", return_value=None):
            ctx_default = create_verified_ssl_context()
            self.assertIsInstance(ctx_default, ssl.SSLContext)
            self.assertEqual(ctx_default.verify_mode, ssl.CERT_REQUIRED)
            self.assertTrue(ctx_default.check_hostname)

    def test_build_subprocess_env_injects_ssl_cert_file_and_requests_ca_bundle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            runtime_dir = tmp_path / "runtime"
            runtime_dir.mkdir()
            bundle_path = str(tmp_path / "ca-bundle.pem")

            with mock.patch.object(
                setup_runner, "_resolve_target_user", return_value=(1000, 1000, str(tmp_path), "deck")
            ):
                with mock.patch.object(setup_runner, "find_ca_bundle", return_value=bundle_path):
                    env, _ = setup_runner._build_subprocess_env(
                        runtime_dir=runtime_dir, steam_root=None, include_proton_path=False
                    )
                    self.assertEqual(env["SSL_CERT_FILE"], bundle_path)
                    self.assertEqual(env["REQUESTS_CA_BUNDLE"], bundle_path)

                clean_env = {
                    k: v
                    for k, v in os.environ.items()
                    if k not in ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE")
                }
                with mock.patch.dict(os.environ, clean_env, clear=True):
                    with mock.patch.object(setup_runner, "find_ca_bundle", return_value=None):
                        env_none, _ = setup_runner._build_subprocess_env(
                            runtime_dir=runtime_dir, steam_root=None, include_proton_path=False
                        )
                        self.assertNotIn("SSL_CERT_FILE", env_none)
                        self.assertNotIn("REQUESTS_CA_BUNDLE", env_none)


class TestSteamAppsFastAndCache(unittest.TestCase):
    """Tests for exe ranking, launch option lookup, fast game list, and inspect cache."""

    def test_resolve_game_exe_dir_penalizes_engine_binaries_and_boosts_matching_stem(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)

            # 1. Unreal Engine layout: Engine/Binaries/Win64 must rank below <GameName>/Binaries/Win64
            ue_root = tmp_path / "AwesomeQuest"
            engine_bin = ue_root / "Engine" / "Binaries" / "Win64"
            game_bin = ue_root / "AwesomeQuest" / "Binaries" / "Win64"
            engine_bin.mkdir(parents=True)
            game_bin.mkdir(parents=True)

            (engine_bin / "Engine-Win64-Shipping.exe").write_bytes(b"MZ" + b"\x00" * 4096)
            (game_bin / "AwesomeQuest-Win64-Shipping.exe").write_bytes(b"MZ" + b"\x00" * 4096)

            best_ue, candidates_ue = resolve_game_exe_dir(ue_root)
            self.assertEqual(best_ue, game_bin)
            self.assertLess(candidates_ue.index(str(game_bin)), candidates_ue.index(str(engine_bin)))

            # 2. Stem-matching exe receives score boost over neutral non-matching exe
            stem_root = tmp_path / "StarRunner"
            other_dir = stem_root / "alpha"
            match_dir = stem_root / "beta"
            other_dir.mkdir(parents=True)
            match_dir.mkdir(parents=True)

            (other_dir / "GenericEntry.exe").write_bytes(b"MZ" + b"\x00" * 2048)
            (match_dir / "StarRunner.exe").write_bytes(b"MZ" + b"\x00" * 2048)

            best_stem, candidates_stem = resolve_game_exe_dir(stem_root)
            self.assertEqual(best_stem, match_dir)
            self.assertEqual(candidates_stem[0], str(match_dir))

    def test_read_steam_launch_options_case_insensitive_vdf(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            steam_root = Path(tmp)
            cfg_dir = steam_root / "userdata" / "100001" / "config"
            cfg_dir.mkdir(parents=True)
            (cfg_dir / "localconfig.vdf").write_text(
                '"UserLocalConfigStore"\n'
                '{\n'
                '  "Software"\n'
                '  {\n'
                '    "Valve"\n'
                '    {\n'
                '      "Steam"\n'
                '      {\n'
                '        "apps"\n'
                '        {\n'
                '          "730"\n'
                '          {\n'
                '            "LaunchOptions"\t\t"DXVK_HUD=fps %command%"\n'
                '          }\n'
                '          "999"\n'
                '          {\n'
                '            "launchoptions"\t\t"PROTON_ENABLE_NVAPI=1 %command%"\n'
                '          }\n'
                '        }\n'
                '      }\n'
                '    }\n'
                '  }\n'
                '}\n',
                encoding="utf-8",
            )

            self.assertEqual(read_steam_launch_options(steam_root, 730), "DXVK_HUD=fps %command%")
            self.assertEqual(read_steam_launch_options(steam_root, 999), "PROTON_ENABLE_NVAPI=1 %command%")
            self.assertEqual(read_steam_launch_options(steam_root, 404), "")

    def test_list_steam_apps_fast_manifest_caching_and_invalidation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            steam_root = tmp_path / "Steam"
            steamapps_dir = steam_root / "steamapps"
            common_dir = steamapps_dir / "common"
            game_alpha = common_dir / "GameAlpha"
            game_alpha.mkdir(parents=True)
            (game_alpha / "GameAlpha.exe").write_bytes(b"MZ")
            _write_acf(steamapps_dir, 1001, "GameAlpha", "GameAlpha", last_played=1700000100)

            cache_dir = tmp_path / "cache"
            manifests = {
                "1001": {
                    "app_id": 1001,
                    "way": "s",
                    "proxy_dll": "dxgi.dll",
                    "release_tag": "v2.3.1",
                    "exe_dir": str(game_alpha),
                }
            }

            with mock.patch("os.walk", side_effect=AssertionError("should not walk")):
                games1 = list_steam_apps_fast(
                    steam_root=steam_root,
                    cache_dir=cache_dir,
                    manifests=manifests,
                    force_refresh=False,
                )
            self.assertEqual(len(games1), 1)
            self.assertEqual(games1[0]["app_id"], 1001)
            self.assertEqual(games1[0]["installed_way"], "scaler")
            self.assertEqual(games1[0]["proxy_dll"], "dxgi.dll")
            self.assertEqual(games1[0]["installed_version"], "v2.3.1")
            self.assertTrue((cache_dir / "games_list_cache.json").is_file())

            # Second call hits cache without walking or re-reading manifests
            with mock.patch("os.walk", side_effect=AssertionError("should not walk")):
                with mock.patch.object(
                    steam_apps,
                    "_collect_raw_steam_entries",
                    side_effect=AssertionError("should hit cache"),
                ):
                    games2 = list_steam_apps_fast(
                        steam_root=steam_root,
                        cache_dir=cache_dir,
                        manifests=manifests,
                        force_refresh=False,
                    )
            self.assertEqual(games2, games1)

            # force_refresh=True bypasses cache
            with mock.patch("os.walk", side_effect=AssertionError("should not walk")):
                with mock.patch.object(
                    steam_apps,
                    "_collect_raw_steam_entries",
                    wraps=steam_apps._collect_raw_steam_entries,
                ) as spy_collect:
                    games3 = list_steam_apps_fast(
                        steam_root=steam_root,
                        cache_dir=cache_dir,
                        manifests=manifests,
                        force_refresh=True,
                    )
            self.assertEqual(spy_collect.call_count, 1)
            self.assertEqual(games3, games1)

            # steamapps mtime change invalidates cache automatically
            game_beta = common_dir / "GameBeta"
            game_beta.mkdir(parents=True)
            (game_beta / "GameBeta.exe").write_bytes(b"MZ")
            _write_acf(steamapps_dir, 1002, "GameBeta", "GameBeta", last_played=1700000200)
            old_ns = steamapps_dir.stat().st_mtime_ns
            os.utime(steamapps_dir, ns=(old_ns, old_ns + 1_000_000_000))

            with mock.patch("os.walk", side_effect=AssertionError("should not walk")):
                games4 = list_steam_apps_fast(
                    steam_root=steam_root,
                    cache_dir=cache_dir,
                    manifests=manifests,
                    force_refresh=False,
                )
            self.assertEqual([g["app_id"] for g in games4], [1002, 1001])

    def test_inspect_game_cached_writes_cache_avoids_walk_and_detects_live_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            steam_root = tmp_path / "Steam"
            cfg_dir = steam_root / "userdata" / "55" / "config"
            cfg_dir.mkdir(parents=True)
            (cfg_dir / "localconfig.vdf").write_text(
                '"UserLocalConfigStore"\n{"Software"\n{"Valve"\n{"Steam"\n{"apps"\n'
                '{"500"\n{"LaunchOptions"\t"GAMEMODERUN=1 %command%"}\n}\n}\n}\n}\n}\n',
                encoding="utf-8",
            )

            game_dir = steam_root / "steamapps" / "common" / "CyberGame"
            exe_dir = game_dir / "CyberGame" / "Binaries" / "Win64"
            exe_dir.mkdir(parents=True)
            (exe_dir / "CyberGame-Win64-Shipping.exe").write_bytes(b"MZ" + b"\x00" * 1024)
            (exe_dir / "nvngx_dlss.dll").write_bytes(b"DLL")

            cache_dir = tmp_path / "cache"
            res1 = inspect_game_cached(
                str(game_dir),
                app_id=500,
                name="CyberGame",
                cache_dir=cache_dir,
                steam_root=steam_root,
            )
            self.assertTrue((cache_dir / "game_inspect_cache.json").is_file())
            self.assertEqual(res1["exe_dir"], str(exe_dir))
            self.assertEqual(res1["native_upscalers"], ["DLSS"])
            self.assertEqual(res1["installed_way"], "none")
            self.assertEqual(res1["launch_options"], "GAMEMODERUN=1 %command%")

            # Add OptiScaler.ini / HelixSR-Scaler.files inside exe_dir without changing game_dir mtime
            (exe_dir / "OptiScaler.ini").write_text("[Upscalers]\nDx12Upscaler=fsr31\n", encoding="utf-8")
            (exe_dir / "HelixSR-Scaler.files").write_text(
                "version=2.3.1\nname=winmm.dll\n", encoding="utf-8"
            )

            with mock.patch("os.walk", side_effect=AssertionError("should not walk")):
                res2 = inspect_game_cached(
                    str(game_dir),
                    app_id=500,
                    name="CyberGame",
                    cache_dir=cache_dir,
                    steam_root=steam_root,
                )
            self.assertEqual(res2["exe_dir"], str(exe_dir))
            self.assertEqual(res2["native_upscalers"], ["DLSS"])
            self.assertEqual(res2["installed_way"], "scaler")
            self.assertEqual(res2["installed_version"], "2.3.1")
            self.assertEqual(res2["proxy_dll"], "winmm.dll")


class TestMainPluginNewRpcs(unittest.IsolatedAsyncioTestCase):
    """End-to-end tests for main.Plugin build options, fast game list/inspect, and _uninstall."""

    async def test_set_build_options_persists_and_get_core_status_returns_it(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            with _loaded_plugin(tmp_path) as (main_mod, _):
                plugin1 = main_mod.Plugin()
                plugin1._ensure_initialized()

                saved = await plugin1.set_build_options(
                    {"build_preset_k": True, "vulkan": True}
                )
                self.assertTrue(saved["ok"])
                self.assertEqual(
                    saved["build_options"],
                    {
                        "build_preset_k": True,
                        "no_fg": False,
                        "vulkan": True,
                        "rebuild": False,
                    },
                )

                # Fresh Plugin instance reads persisted options from settings.json
                plugin2 = main_mod.Plugin()
                with mock.patch.object(main_mod, "find_proton_runtime", return_value=None):
                    status = await plugin2.get_core_status()

                self.assertTrue(status["ok"])
                self.assertEqual(
                    status["build_options"],
                    {
                        "build_preset_k": True,
                        "no_fg": False,
                        "vulkan": True,
                        "rebuild": False,
                    },
                )

    async def test_list_steam_games_inspect_game_and_uninstall(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_home = tmp_path / "home"
            steam_root = fake_home / ".local" / "share" / "Steam"
            steamapps_dir = steam_root / "steamapps"
            exe_dir = steamapps_dir / "common" / "NeonQuest" / "Binaries" / "Win64"
            exe_dir.mkdir(parents=True)
            (exe_dir / "NeonQuest-Win64-Shipping.exe").write_bytes(b"MZ" + b"\x00" * 512)
            (exe_dir / "nvngx_dlss.dll").write_bytes(b"DLL")
            _write_acf(steamapps_dir, 777, "NeonQuest", "NeonQuest", last_played=1700000500)

            cfg_dir = steam_root / "userdata" / "42" / "config"
            cfg_dir.mkdir(parents=True)
            (cfg_dir / "localconfig.vdf").write_text(
                '"UserLocalConfigStore"\n{"Software"\n{"Valve"\n{"Steam"\n{"apps"\n'
                '{"777"\n{"LaunchOptions"\t"DXVK_ASYNC=1 %command%"}\n}\n}\n}\n}\n}\n',
                encoding="utf-8",
            )

            with _loaded_plugin(tmp_path, decky_user_home=fake_home) as (main_mod, mock_decky):
                plugin = main_mod.Plugin()
                await plugin._main()

                listed = await plugin.list_steam_games(force_refresh=False)
                self.assertTrue(listed["ok"])
                self.assertEqual(len(listed["games"]), 1)
                self.assertEqual(listed["games"][0]["app_id"], 777)
                self.assertEqual(listed["games"][0]["name"], "NeonQuest")

                inspected = await plugin.inspect_game(777, None, False)
                self.assertTrue(inspected["ok"])
                game = inspected["game"]
                self.assertEqual(game["app_id"], 777)
                self.assertEqual(game["exe_dir"], str(exe_dir))
                self.assertTrue(game["detected_upscalers"]["dlss"])
                self.assertEqual(game["launch_options"], "DXVK_ASYNC=1 %command%")

                await plugin._uninstall()
                mock_decky.logger.info.assert_any_call("HelixSR-Decky uninstalled")

    async def test_set_selected_game_persists_and_list_steam_games_returns_it(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_home = tmp_path / "home"
            steam_root = fake_home / ".local" / "share" / "Steam"
            steamapps_dir = steam_root / "steamapps"
            game_dir = steamapps_dir / "common" / "PersistQuest"
            game_dir.mkdir(parents=True)
            (game_dir / "PersistQuest.exe").write_bytes(b"MZ")
            _write_acf(steamapps_dir, 888, "PersistQuest", "PersistQuest", last_played=1700000500)

            with _loaded_plugin(tmp_path, decky_user_home=fake_home) as (main_mod, _):
                plugin1 = main_mod.Plugin()
                await plugin1._main()

                shortcut_id = 0x8000ABCD
                saved = await plugin1.set_selected_game(shortcut_id)
                self.assertTrue(saved["ok"])
                self.assertEqual(saved["selected_app_id"], shortcut_id)

                plugin2 = main_mod.Plugin()
                await plugin2._main()
                listed = await plugin2.list_steam_games(force_refresh=False)
                self.assertTrue(listed["ok"])
                self.assertEqual(listed["selected_app_id"], shortcut_id)


if __name__ == "__main__":
    unittest.main()
