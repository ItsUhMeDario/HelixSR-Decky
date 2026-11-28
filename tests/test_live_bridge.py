"""Unit tests for py_modules/helixsr_decky/live_bridge.py."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
PY_MODULES_DIR = ROOT_DIR / "py_modules"
if str(PY_MODULES_DIR) not in sys.path:
    sys.path.insert(0, str(PY_MODULES_DIR))

from helixsr_decky import live_bridge  # noqa: E402
from helixsr_decky.live_bridge import (  # noqa: E402
    CMD_FILENAME,
    STATE_FILENAME,
    read_live_state,
    send_live_update,
    send_toggle_overlay,
)


class TestLiveBridge(unittest.TestCase):
    """Tests for live command writing and state reading."""

    def setUp(self) -> None:
        live_bridge._LAST_SEQ_BY_DIR.clear()

    def test_send_live_update_filters_non_live_keys_and_formats_cmd(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            exe_dir = Path(tmp)

            # Only restart-only keys -> should not send
            res_noop = send_live_update(
                exe_dir, {"Int8": "on", "DeepReuse": "1:2", "UnknownKey": "abc"}
            )
            self.assertEqual(res_noop, {"sent": False, "seq": 0})
            self.assertFalse((exe_dir / CMD_FILENAME).exists())

            # Mixed live and non-live keys -> only live keys written atomically
            res = send_live_update(
                exe_dir,
                {
                    "Dx12Upscaler": "ffx",
                    "Sharpness": "0.45",
                    "FGEnabled": True,
                    "Int8": "on",
                    "OverlayMenu": "false",
                },
            )
            self.assertEqual(res, {"sent": True, "seq": 1})

            cmd_text = (exe_dir / CMD_FILENAME).read_text(encoding="utf-8")
            lines = cmd_text.splitlines()
            self.assertEqual(lines[0], "seq=1")
            self.assertEqual(lines[1], "action=apply")
            self.assertIn("Dx12Upscaler=ffx", lines)
            self.assertIn("Sharpness=0.45", lines)
            self.assertIn("FGEnabled=true", lines)
            self.assertNotIn("Int8=on", lines)
            self.assertNotIn("OverlayMenu=false", lines)

            # Verify no leftover .tmp files
            tmp_files = list(exe_dir.glob("*.tmp"))
            self.assertEqual(tmp_files, [])

    def test_monotonic_seq_across_calls_and_restarts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            exe_dir = Path(tmp)
            r1 = send_live_update(exe_dir, {"Sharpness": "0.2"})
            r2 = send_toggle_overlay(exe_dir)
            self.assertEqual(r1["seq"], 1)
            self.assertEqual(r2["seq"], 2)

            # Simulate plugin restart by clearing in-memory seq cache
            live_bridge._LAST_SEQ_BY_DIR.clear()
            r3 = send_live_update(exe_dir, {"Sharpness": "0.3"})
            self.assertEqual(r3["seq"], 3)

            # Simulate higher last_seq reported by bridge state.json after restart
            (exe_dir / STATE_FILENAME).write_text(
                json.dumps({"connected": True, "last_seq": 10}),
                encoding="utf-8",
            )
            live_bridge._LAST_SEQ_BY_DIR.clear()
            r4 = send_toggle_overlay(exe_dir)
            self.assertEqual(r4["seq"], 11)

    def test_send_toggle_overlay(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            exe_dir = Path(tmp)
            res = send_toggle_overlay(exe_dir)
            self.assertTrue(res["sent"])
            self.assertEqual(res["seq"], 1)
            cmd_text = (exe_dir / CMD_FILENAME).read_text(encoding="utf-8")
            self.assertEqual(cmd_text, "seq=1\naction=toggle_overlay\n")

    def test_read_live_state_variants(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            exe_dir = Path(tmp)
            state_path = exe_dir / STATE_FILENAME

            # 1. Missing file
            missing = read_live_state(exe_dir)
            self.assertFalse(missing["connected"])
            self.assertFalse(missing["live_supported"])
            self.assertIsNone(missing["pid"])

            # 2. Fresh valid JSON
            state_path.write_text(
                json.dumps(
                    {
                        "connected": True,
                        "live_supported": True,
                        "pid": 4321,
                        "api": "dx12",
                        "active_backend": "ffx",
                        "last_seq": 5,
                        "last_status": "ok",
                        "last_error": "",
                    }
                ),
                encoding="utf-8",
            )
            fresh = read_live_state(exe_dir, max_age_sec=10.0)
            self.assertTrue(fresh["connected"])
            self.assertTrue(fresh["live_supported"])
            self.assertEqual(fresh["pid"], 4321)
            self.assertEqual(fresh["api"], "dx12")
            self.assertEqual(fresh["active_backend"], "ffx")
            self.assertEqual(fresh["last_seq"], 5)
            self.assertEqual(fresh["last_status"], "ok")

            # 3. Stale mtime -> connected=False, live_supported=False
            old_ts = time.time() - 30.0
            os.utime(state_path, (old_ts, old_ts))
            stale = read_live_state(exe_dir, max_age_sec=5.0)
            self.assertFalse(stale["connected"])
            self.assertFalse(stale["live_supported"])
            self.assertEqual(stale["pid"], 4321)

            # 4. Corrupt JSON -> safe defaults
            state_path.write_text("{corrupt json", encoding="utf-8")
            corrupt = read_live_state(exe_dir)
            self.assertFalse(corrupt["connected"])
            self.assertFalse(corrupt["live_supported"])
            self.assertEqual(corrupt["last_seq"], 0)


if __name__ == "__main__":
    unittest.main()
