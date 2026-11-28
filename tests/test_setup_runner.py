"""Unit and integration tests for py_modules/helixsr_decky/setup_runner.py and main.Plugin."""

from __future__ import annotations

import importlib
import json
import os
import stat
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT_DIR = Path(__file__).resolve().parent.parent
PY_MODULES_DIR = ROOT_DIR / "py_modules"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(PY_MODULES_DIR) not in sys.path:
    sys.path.insert(0, str(PY_MODULES_DIR))

from helixsr_decky.ini_manager import IniDocument, read_fsr_dropin_settings, write_fsr_dropin_settings  # noqa: E402
from helixsr_decky.setup_runner import (  # noqa: E402
    apply_to_game,
    find_proton_runtime,
    load_manifests,
    run_global_build,
    update_all_patched_games,
)

MOCK_BRIDGE_CODE = """#!/usr/bin/env python3
import json
import sys
from pathlib import Path

args = sys.argv[2:]
if not args:
    sys.exit(2)

cmd = args[0]
if cmd == "status":
    status_file = Path(sys.argv[1]) / "mock_status.json"
    if status_file.is_file():
        print(status_file.read_text(encoding="utf-8"))
    else:
        print(json.dumps({
            "installed_version": "v1.2.3",
            "network_ready": True,
            "hlx_ready": True,
            "fg_ready": True,
            "k_ready": False,
            "k_available": True,
        }))
    sys.exit(0)

if cmd == "install":
    game_dir = Path(args[args.index("--game") + 1])
    way = args[args.index("--way") + 1]
    if way == "scaler":
        proxy = args[args.index("--scaler-name") + 1]
        ver = args[args.index("--scaler-version") + 1]
        (game_dir / proxy).write_bytes(b"MOCK_PROXY")
        (game_dir / "OptiScaler.ini").write_text("[Upscalers]\\nDx12Upscaler=auto\\n", encoding="utf-8")
        (game_dir / "HelixSR-Scaler.files").write_text(f"version={ver}\\nname={proxy}\\n", encoding="utf-8")
    elif way == "fsr":
        (game_dir / "amd_fidelityfx_upscaler_dx12.dll").write_bytes(b"MOCK_FSR")
        (game_dir / "helixsr.ini").write_text("[Upscaling]\\nInt8=auto\\n", encoding="utf-8")
        (game_dir / "helixsr-install.json").write_text(json.dumps({"version": "v1.2.3"}), encoding="utf-8")
    print(json.dumps({"ok": True, "way": way}))
    sys.exit(0)

if cmd == "remove":
    game_dir = Path(args[args.index("--game") + 1])
    for name in ("dxgi.dll", "winmm.dll", "OptiScaler.ini", "HelixSR-Scaler.files", "helixsr-install.json", "helixsr.ini"):
        p = game_dir / name
        if p.exists():
            p.unlink()
    print(json.dumps({"ok": True, "way": "remove"}))
    sys.exit(0)

sys.exit(1)
"""


def _make_fake_wine(base_dir: Path) -> Path:
    wine = base_dir / "files" / "bin" / "wine"
    wine.parent.mkdir(parents=True, exist_ok=True)
    wine.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    wine.chmod(0o755)
    return wine


def _create_mock_release(release_dir: Path, setup_sh_body: str | None = None) -> None:
    (release_dir / "setup").mkdir(parents=True, exist_ok=True)
    (release_dir / "setup" / "helixsr_bridge.py").write_text(MOCK_BRIDGE_CODE, encoding="utf-8")
    (release_dir / "helixsr-scaler").mkdir(parents=True, exist_ok=True)
    (release_dir / "helixsr-scaler" / "HelixSR-Scaler-package.txt").write_text(
        "version=2.3.1\n", encoding="utf-8"
    )
    sh = release_dir / "helixsr-setup.sh"
    sh.write_text(setup_sh_body or "#!/usr/bin/env bash\necho 'HelixSR is ready'\n", encoding="utf-8")
    sh.chmod(sh.stat().st_mode | stat.S_IXUSR)


class TestFindProtonRuntime(unittest.TestCase):
    """Tests for Proton discovery priority."""

    def test_priority_order(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_home = tmp_path / "home"
            fake_home.mkdir()
            steam_root = tmp_path / "Steam"
            common = steam_root / "steamapps" / "common"
            common.mkdir(parents=True)

            exp_wine = _make_fake_wine(common / "Proton - Experimental")
            p9_wine = _make_fake_wine(common / "Proton 9.0 (Beta)")
            hotfix_wine = _make_fake_wine(common / "Proton - Hotfix")
            compat_wine = _make_fake_wine(steam_root / "compatibilitytools.d" / "GE-Proton9-20")

            with mock.patch.dict(os.environ, {"HOME": str(fake_home)}):
                self.assertEqual(find_proton_runtime(steam_root), exp_wine)

                exp_wine.unlink()
                self.assertEqual(find_proton_runtime(steam_root), p9_wine)

                p9_wine.unlink()
                self.assertEqual(find_proton_runtime(steam_root), hotfix_wine)

                hotfix_wine.unlink()
                self.assertEqual(find_proton_runtime(steam_root), compat_wine)


class TestRunGlobalBuild(unittest.IsolatedAsyncioTestCase):
    """Tests for run_global_build flags, PATH, progress streaming, and cancellation."""

    async def test_flags_proton_path_and_stage_progress(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_home = tmp_path / "home"
            fake_home.mkdir()
            steam_root = tmp_path / "Steam"
            proton_wine = _make_fake_wine(steam_root / "steamapps" / "common" / "Proton - Experimental")

            runtime_dir = tmp_path / "runtime"
            release_dir = runtime_dir / "releases" / "v1.2.3"
            args_record = tmp_path / "recorded_args.txt"
            path_record = tmp_path / "recorded_path.txt"

            setup_script = (
                "#!/usr/bin/env bash\n"
                "set -e\n"
                f'printf "%s\\n" "$@" > "{args_record}"\n'
                f'printf "%s" "$PATH" > "{path_record}"\n'
                'echo "Setting up python venv"\n'
                'echo "Downloading dxc"\n'
                'echo "Extracting weights"\n'
                'echo "Precomputing tables"\n'
                'echo "Compiling shader cache"\n'
                'echo "Building hlx module"\n'
                'echo "Compiling preset-k vulkan"\n'
                'echo "HelixSR is ready"\n'
            )
            _create_mock_release(release_dir, setup_script)

            stages: list[tuple[str, int, str]] = []

            async def _progress(stage: str, pct: int, msg: str) -> None:
                stages.append((stage, pct, msg))

            with mock.patch.dict(os.environ, {"HOME": str(fake_home)}):
                result = await run_global_build(
                    release_dir=release_dir,
                    build_preset_k=True,
                    no_fg=True,
                    vulkan=True,
                    rebuild=True,
                    progress_cb=_progress,
                    runtime_dir=runtime_dir,
                    steam_root=steam_root,
                )

            self.assertTrue(result["ok"])
            self.assertFalse(result["cancelled"])
            self.assertEqual(result["status"]["installed_version"], "v1.2.3")

            recorded_args = args_record.read_text(encoding="utf-8").splitlines()
            self.assertEqual(
                recorded_args,
                ["--yes", "--preset-k", "--no-fg", "--vulkan", "--rebuild"],
            )
            recorded_path = path_record.read_text(encoding="utf-8").split(":")
            self.assertIn(str(proton_wine.parent), recorded_path)

            stage_names = [s[0] for s in stages]
            for expected_stage in ("starting", "python", "dxc", "weights", "tables", "shaders", "hlx", "preset-k", "done"):
                self.assertIn(expected_stage, stage_names)
            self.assertEqual(stages[-1][1], 100)

    async def test_cancellation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_home = tmp_path / "home"
            fake_home.mkdir()
            steam_root = tmp_path / "Steam"
            steam_root.mkdir()

            runtime_dir = tmp_path / "runtime"
            release_dir = runtime_dir / "releases" / "v1.2.3"
            setup_script = (
                "#!/usr/bin/env bash\n"
                'echo "Setting up python venv"\n'
                "sleep 10\n"
            )
            _create_mock_release(release_dir, setup_script)

            cancel_event = threading.Event()
            stages: list[str] = []

            async def _progress(stage: str, pct: int, msg: str) -> None:
                stages.append(stage)
                if stage == "python":
                    cancel_event.set()

            with mock.patch.dict(os.environ, {"HOME": str(fake_home)}):
                result = await run_global_build(
                    release_dir=release_dir,
                    progress_cb=_progress,
                    cancel_event=cancel_event,
                    runtime_dir=runtime_dir,
                    steam_root=steam_root,
                )

            self.assertFalse(result["ok"])
            self.assertTrue(result["cancelled"])
            self.assertIn("cancelled", stages)


class TestApplyAndUpdateGames(unittest.TestCase):
    """Tests for apply_to_game ('s', 'f', 'r') and update_all_patched_games."""

    def test_apply_s_f_r_and_update_all(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            runtime_dir = tmp_path / "runtime"
            release_dir = runtime_dir / "releases" / "v1.2.3"
            plugin_dir = tmp_path / "plugin"
            settings_dir = tmp_path / "settings"
            _create_mock_release(release_dir)

            asi_src = plugin_dir / "bin" / "HelixSRDeckyBridge.asi"
            asi_src.parent.mkdir(parents=True)
            asi_src.write_bytes(b"MOCK_ASI_BINARY")

            game_s = tmp_path / "GameScaler"
            game_s.mkdir()
            game_f = tmp_path / "GameFSR"
            game_f.mkdir()

            # 1. Install Method s (Scaler)
            res_s = apply_to_game(
                release_dir=release_dir,
                plugin_dir=plugin_dir,
                settings_dir=settings_dir,
                app_id=1001,
                exe_dir=str(game_s),
                way="s",
                proxy_dll="winmm.dll",
                fg_on=True,
                runtime_dir=runtime_dir,
            )
            self.assertTrue(res_s["ok"])
            self.assertEqual(res_s["launch_override_dll"], "winmm")
            self.assertEqual(
                (game_s / "plugins" / "HelixSRDeckyBridge.asi").read_bytes(),
                b"MOCK_ASI_BINARY",
            )
            opti_doc = IniDocument.from_file(game_s / "OptiScaler.ini")
            self.assertEqual(opti_doc.get("Plugins", "LoadAsiPlugins"), "true")

            manifests = load_manifests(settings_dir)
            self.assertIn("1001", manifests)
            self.assertEqual(manifests["1001"]["way"], "s")
            self.assertEqual(manifests["1001"]["proxy_dll"], "winmm.dll")

            # 2. Install Method f (FSR Drop-in) and customize helixsr.ini
            res_f = apply_to_game(
                release_dir=release_dir,
                plugin_dir=plugin_dir,
                settings_dir=settings_dir,
                app_id=1002,
                exe_dir=str(game_f),
                way="f",
                runtime_dir=runtime_dir,
            )
            self.assertTrue(res_f["ok"])
            self.assertIsNone(res_f["launch_override_dll"])
            write_fsr_dropin_settings(game_f, {"Int8": "on", "Sharpness": "0.65"})

            # 3. update_all_patched_games re-applies both and preserves f's helixsr.ini
            upd = update_all_patched_games(
                release_dir=release_dir,
                plugin_dir=plugin_dir,
                settings_dir=settings_dir,
                runtime_dir=runtime_dir,
            )
            self.assertTrue(upd["ok"])
            self.assertEqual(upd["updated_count"], 2)
            self.assertEqual(upd["failed_count"], 0)
            self.assertEqual(read_fsr_dropin_settings(game_f)["Int8"], "on")
            self.assertEqual(read_fsr_dropin_settings(game_f)["Sharpness"], "0.65")

            # 4. Remove Method r cleans up ASI, IPC files, bridge artifacts, and manifest
            (game_s / ".helixsr_decky_cmd.ini").write_text("seq=1\n", encoding="utf-8")
            (game_s / ".helixsr_decky_state.json").write_text("{}", encoding="utf-8")

            res_r = apply_to_game(
                release_dir=release_dir,
                plugin_dir=plugin_dir,
                settings_dir=settings_dir,
                app_id=1001,
                exe_dir=str(game_s),
                way="r",
                runtime_dir=runtime_dir,
            )
            self.assertTrue(res_r["ok"])
            self.assertFalse((game_s / "plugins" / "HelixSRDeckyBridge.asi").exists())
            self.assertFalse((game_s / ".helixsr_decky_cmd.ini").exists())
            self.assertFalse((game_s / ".helixsr_decky_state.json").exists())
            self.assertFalse((game_s / "winmm.dll").exists())
            self.assertNotIn("1001", load_manifests(settings_dir))


class TestMainPluginGetCoreStatus(unittest.IsolatedAsyncioTestCase):
    """Tests for main.Plugin.get_core_status readiness key mapping."""

    async def test_hlx_dlss_and_hlx_fsr4_mapping(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            plugin_dir = tmp_path / "plugin"
            runtime_dir = tmp_path / "runtime"
            settings_dir = tmp_path / "settings"
            plugin_dir.mkdir()
            runtime_dir.mkdir()
            settings_dir.mkdir()

            release_dir = runtime_dir / "releases" / "v2.0.0"
            _create_mock_release(release_dir)
            (release_dir / "mock_status.json").write_text(
                json.dumps(
                    {
                        "installed_version": "v2.0.0",
                        "network_ready": True,
                        "hlx_ready": False,
                        "fg_ready": True,
                        "k_ready": False,
                    }
                ),
                encoding="utf-8",
            )

            mock_decky = types.SimpleNamespace(
                DECKY_PLUGIN_DIR=str(plugin_dir),
                DECKY_PLUGIN_RUNTIME_DIR=str(runtime_dir),
                DECKY_PLUGIN_SETTINGS_DIR=str(settings_dir),
                logger=mock.MagicMock(),
                emit=mock.AsyncMock(),
            )

            with mock.patch.dict(sys.modules, {"decky": mock_decky}):
                if "main" in sys.modules:
                    del sys.modules["main"]
                main_mod = importlib.import_module("main")
                plugin = main_mod.Plugin()
                plugin._ensure_initialized()
                plugin.release_manager.set_active_release_dir(release_dir, tag="v2.0.0")

                status = await plugin.get_core_status()
                self.assertTrue(status["ok"])
                self.assertTrue(status["ready"]["hlx_dlss"])
                self.assertFalse(status["ready"]["hlx_fsr4"])
                self.assertTrue(status["ready"]["framegen"])
                self.assertFalse(status["ready"]["preset_k"])

                # Flip flags and re-check to prove exact mapping
                (release_dir / "mock_status.json").write_text(
                    json.dumps(
                        {
                            "installed_version": "v2.0.0",
                            "network_ready": False,
                            "hlx_ready": True,
                            "fg_ready": False,
                            "k_ready": True,
                        }
                    ),
                    encoding="utf-8",
                )
                status2 = await plugin.get_core_status()
                self.assertFalse(status2["ready"]["hlx_dlss"])
                self.assertTrue(status2["ready"]["hlx_fsr4"])
                self.assertFalse(status2["ready"]["framegen"])
                self.assertTrue(status2["ready"]["preset_k"])


if __name__ == "__main__":
    unittest.main()
