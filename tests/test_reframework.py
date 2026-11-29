"""Unit tests for py_modules/helixsr_decky/reframework.py and main.Plugin REFramework RPCs."""

from __future__ import annotations

import importlib
import io
import json
import sys
import tempfile
import types
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT_DIR = Path(__file__).resolve().parent.parent
PY_MODULES_DIR = ROOT_DIR / "py_modules"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(PY_MODULES_DIR) not in sys.path:
    sys.path.insert(0, str(PY_MODULES_DIR))

from helixsr_decky.reframework import (  # noqa: E402
    get_reframework_status,
    install_reframework,
    remove_reframework,
    verify_pe_x64_dll,
)


def _make_x64_dll() -> bytes:
    # MZ header + e_lfanew at 0x3C pointing to PE header, machine=0x8664 (x64), opt_magic=0x020B (PE32+), characteristics=0x2000 (DLL)
    header = bytearray(0x200)
    header[0:2] = b"MZ"
    # e_lfanew = 0x80
    header[0x3C:0x40] = b"\x80\x00\x00\x00"
    # PE signature at 0x80
    header[0x80:0x84] = b"PE\x00\x00"
    # Machine = 0x8664 (AMD64) at 0x84
    header[0x84:0x86] = b"\x64\x86"
    # Characteristics = 0x2000 (IMAGE_FILE_DLL) at 0x96
    header[0x96:0x98] = b"\x00\x20"
    # Opt magic = 0x020B (PE32+) at 0x98
    header[0x98:0x9A] = b"\x0b\x02"
    return bytes(header)


def _make_zip_bytes(dll_data: bytes) -> bytes:
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("dinput8.dll", dll_data)
        zf.writestr("reframework_revision.txt", "v1.2.0-nightly")
    return bio.getvalue()


class TestReframework(unittest.IsolatedAsyncioTestCase):
    """Tests for REFramework verification, installation, removal, and RPCs."""

    def test_verify_pe_x64_dll(self) -> None:
        valid = _make_x64_dll()
        self.assertTrue(verify_pe_x64_dll(valid))

        # Invalid machine (x86 = 0x014c)
        invalid_machine = bytearray(valid)
        invalid_machine[0x84:0x86] = b"\x4c\x01"
        self.assertFalse(verify_pe_x64_dll(bytes(invalid_machine)))

        # Not enough bytes or no MZ
        self.assertFalse(verify_pe_x64_dll(b"SHORT"))
        self.assertFalse(verify_pe_x64_dll(b"ZZ" + valid[2:]))

    def test_install_and_remove_reframework_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            exe_dir = tmp_path / "Game"
            exe_dir.mkdir()
            runtime_dir = tmp_path / "runtime"
            settings_dir = tmp_path / "settings"

            dll_data = _make_x64_dll()
            zip_bytes = _make_zip_bytes(dll_data)

            mock_release_json = json.dumps({
                "tag_name": "v1.2.0",
                "draft": False,
                "assets": [
                    {
                        "name": "reframework.zip",
                        "size": len(zip_bytes),
                        "browser_download_url": "https://example.com/reframework.zip",
                        "digest": f"sha256:{__import__('hashlib').sha256(zip_bytes).hexdigest()}",
                    }
                ],
            }).encode("utf-8")

            def mock_urlopen(req, *args, **kwargs):
                url = req.get_full_url() if hasattr(req, "get_full_url") else str(req)
                resp = mock.MagicMock()
                if "releases/latest" in url:
                    resp.read.return_value = mock_release_json
                elif "reframework.zip" in url:
                    resp.read.return_value = zip_bytes
                else:
                    resp.read.return_value = b""
                resp.__enter__ = lambda s: resp
                resp.__exit__ = lambda s, et, ev, tb: None
                return resp

            with mock.patch("urllib.request.urlopen", side_effect=mock_urlopen):
                # 1. Install REFramework
                res = install_reframework(exe_dir, runtime_dir, settings_dir)
                self.assertTrue(res["ok"])
                self.assertTrue((exe_dir / "dinput8.dll").is_file())
                self.assertEqual(get_reframework_status(exe_dir, settings_dir)["state"], "installed")

                # 2. Refusal to overwrite unmanaged / externally modified dinput8.dll
                (exe_dir / "dinput8.dll").write_bytes(b"EXTERNAL_MODIFIED_DLL")
                status_mod = get_reframework_status(exe_dir, settings_dir)
                self.assertEqual(status_mod["state"], "modified")

                with self.assertRaises(RuntimeError):
                    install_reframework(exe_dir, runtime_dir, settings_dir)

                # Reset to managed DLL
                (exe_dir / "dinput8.dll").unlink()
                install_reframework(exe_dir, runtime_dir, settings_dir)

                # 3. Hash-verified remove_reframework
                rem_res = remove_reframework(exe_dir, settings_dir)
                self.assertTrue(rem_res["ok"])
                self.assertFalse((exe_dir / "dinput8.dll").exists())
                self.assertEqual(get_reframework_status(exe_dir, settings_dir)["state"], "absent")

    async def test_main_plugin_reframework_rpcs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            plugin_dir = tmp_path / "plugin"
            runtime_dir = tmp_path / "runtime"
            settings_dir = tmp_path / "settings"
            plugin_dir.mkdir()
            runtime_dir.mkdir()
            settings_dir.mkdir()

            game_dir = tmp_path / "REGame"
            game_dir.mkdir()
            dll_data = _make_x64_dll()
            zip_bytes = _make_zip_bytes(dll_data)
            mock_release_json = json.dumps({
                "tag_name": "v1.2.0",
                "draft": False,
                "assets": [{
                    "name": "reframework.zip",
                    "size": len(zip_bytes),
                    "browser_download_url": "https://example.com/reframework.zip",
                }],
            }).encode("utf-8")

            mock_decky = types.SimpleNamespace(
                DECKY_PLUGIN_DIR=str(plugin_dir),
                DECKY_PLUGIN_RUNTIME_DIR=str(runtime_dir),
                DECKY_PLUGIN_SETTINGS_DIR=str(settings_dir),
                logger=mock.MagicMock(),
                emit=mock.AsyncMock(),
            )

            def mock_urlopen(req, *args, **kwargs):
                url = req.get_full_url() if hasattr(req, "get_full_url") else str(req)
                resp = mock.MagicMock()
                if "releases/latest" in url:
                    resp.read.return_value = mock_release_json
                elif "reframework.zip" in url:
                    resp.read.return_value = zip_bytes
                resp.__enter__ = lambda s: resp
                resp.__exit__ = lambda s, et, ev, tb: None
                return resp

            with mock.patch.dict(sys.modules, {"decky": mock_decky}), mock.patch("urllib.request.urlopen", side_effect=mock_urlopen):
                if "main" in sys.modules:
                    del sys.modules["main"]
                main_mod = importlib.import_module("main")
                plugin = main_mod.Plugin()
                plugin._ensure_initialized()

                install_res = await plugin.install_reframework(app_id=9999, exe_dir=str(game_dir))
                self.assertTrue(install_res["ok"])
                self.assertTrue((game_dir / "dinput8.dll").is_file())

                rem_res = await plugin.remove_reframework(app_id=9999, exe_dir=str(game_dir))
                self.assertTrue(rem_res["ok"])
                self.assertFalse((game_dir / "dinput8.dll").exists())


if __name__ == "__main__":
    unittest.main()
