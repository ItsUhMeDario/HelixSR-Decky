"""Unit tests for py_modules/helixsr_decky/ini_manager.py."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
PY_MODULES_DIR = ROOT_DIR / "py_modules"
if str(PY_MODULES_DIR) not in sys.path:
    sys.path.insert(0, str(PY_MODULES_DIR))

from helixsr_decky.ini_manager import (  # noqa: E402
    HELIXSR_FG_SECONDARY_REL,
    HELIXSR_SECONDARY_REL,
    HLX_FSR4_SECONDARY_REL,
    IniDocument,
    read_fsr_dropin_settings,
    read_scaler_settings,
    write_fsr_dropin_settings,
    write_scaler_settings,
)


class TestIniDocument(unittest.TestCase):
    """Tests for comment/format-preserving IniDocument."""

    def test_preserves_bom_crlf_comments_blank_lines_whitespace_and_casing(self) -> None:
        original = (
            "\ufeff"
            "; Leading semicolon comment\r\n"
            "# Hash comment\r\n"
            "\r\n"
            "[Upscalers]\r\n"
            "  dx12Upscaler = auto\r\n"
            "; Keep this comment between keys\r\n"
            "VulkanUpscaler = fsr22\r\n"
            "\r\n"
            "[Sharpness]\r\n"
            "OverrideSharpness = false\r\n"
        )
        doc = IniDocument(original)
        self.assertEqual(doc.get("upscalers", "DX12UPSCALER"), "auto")

        doc.set("upscalers", "DX12UPSCALER", "ffx")
        doc.set("Upscalers", "NewKey", "val1")

        out = doc.to_string()
        self.assertTrue(out.startswith("\ufeff"))
        self.assertIn("\r\n", out)
        self.assertNotIn("\r\n", out.replace("\r\n", ""))  # Only CRLF line endings
        self.assertIn("; Leading semicolon comment\r\n# Hash comment\r\n\r\n", out)
        self.assertIn("  dx12Upscaler = ffx\r\n", out)
        self.assertIn("; Keep this comment between keys\r\n", out)
        self.assertIn("NewKey = val1\r\n", out)
        self.assertIn("[Sharpness]\r\nOverrideSharpness = false\r\n", out)


class TestScalerSettings(unittest.TestCase):
    """Tests for read_scaler_settings and write_scaler_settings."""

    def test_classifies_live_vs_restart_and_syncs_companion_inis(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            exe_dir = Path(tmp)
            opti_path = exe_dir / "OptiScaler.ini"
            opti_path.write_text(
                "[Upscalers]\nDx12Upscaler=auto\n[FrameGen]\nFGInput=nvngxfg\nFGNvngxReplacement=HelixSR-FG\n[Sharpness]\nSharpness=0.25\n[HelixSR]\nInt8=auto\nDeepReuse=auto\n",
                encoding="utf-8",
            )

            sec_path = exe_dir / HELIXSR_SECONDARY_REL
            sec_path.parent.mkdir(parents=True, exist_ok=True)
            sec_path.write_text(
                "[Upscaling]\nInt8=auto\nDeepReuse=auto\n[Compatibility]\nWaveSize=auto\n",
                encoding="utf-8",
            )

            hlx_path = exe_dir / HLX_FSR4_SECONDARY_REL
            hlx_path.parent.mkdir(parents=True, exist_ok=True)
            hlx_path.write_text("[HLX]\nDeepReuse=auto\n", encoding="utf-8")

            fg_path = exe_dir / HELIXSR_FG_SECONDARY_REL
            fg_path.parent.mkdir(parents=True, exist_ok=True)
            fg_path.write_text(
                "[DlssFrameGeneration]\nMaxGeneratedFrames=2\nSceneChange=off\nLatencyPacing=off\n",
                encoding="utf-8",
            )

            # 1. Pure live changes -> restart_required_changed must be False
            updated, live_changes, restart_changed = write_scaler_settings(
                exe_dir,
                {
                    "Dx12Upscaler": "ffx",
                    "Sharpness": "0.40",
                    "FGEnabled": True,
                },
            )
            self.assertFalse(restart_changed)
            self.assertEqual(
                live_changes,
                {"Dx12Upscaler": "ffx", "Sharpness": "0.40", "FGEnabled": "true"},
            )
            self.assertEqual(updated["Dx12Upscaler"], "ffx")
            self.assertEqual(updated["FGEnabled"], "true")

            # 2. Mixed restart + unchanged live key -> restart_required_changed True, unchanged live key omitted
            updated2, live_changes2, restart_changed2 = write_scaler_settings(
                exe_dir,
                {
                    "Dx12Upscaler": "ffx",  # unchanged
                    "DeepReuse": "1:2",
                    "Int8": "on",
                    "MaxGeneratedFrames": "3",
                    "SceneChange": "on",
                    "LatencyPacing": "on",
                },
            )
            self.assertTrue(restart_changed2)
            self.assertEqual(live_changes2, {})
            self.assertEqual(updated2["DeepReuse"], "1:2")
            self.assertEqual(updated2["MaxGeneratedFrames"], "3")

            # Verify companion INIs were synced
            sec_doc = IniDocument.from_file(sec_path)
            self.assertEqual(sec_doc.get("Upscaling", "Int8"), "on")
            self.assertEqual(sec_doc.get("Upscaling", "DeepReuse"), "1:2")

            hlx_doc = IniDocument.from_file(hlx_path)
            self.assertEqual(hlx_doc.get("HLX", "DeepReuse"), "1:2")

            fg_doc = IniDocument.from_file(fg_path)
            self.assertEqual(fg_doc.get("DlssFrameGeneration", "MaxGeneratedFrames"), "3")
            self.assertEqual(fg_doc.get("DlssFrameGeneration", "SceneChange"), "on")
            self.assertEqual(fg_doc.get("DlssFrameGeneration", "LatencyPacing"), "on")

            # Also verify read_scaler_settings reads merged view
            merged = read_scaler_settings(exe_dir)
            self.assertEqual(merged["SceneChange"], "on")
            self.assertEqual(merged["Dx12Upscaler"], "ffx")


class TestFsrDropinSettings(unittest.TestCase):
    """Tests for read_fsr_dropin_settings and write_fsr_dropin_settings."""

    def test_round_trip_sections(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target_dir = Path(tmp)
            self.assertEqual(read_fsr_dropin_settings(target_dir), {})

            written = write_fsr_dropin_settings(
                target_dir,
                {
                    "Int8": "on",
                    "NetworkResolution": "half",
                    "DeepReuse": "1:4",
                    "Sharpener": "rcas",
                    "Sharpness": "0.55",
                    "WaveSize": "64",
                    "IgnoredUnknownKey": "xyz",
                },
            )
            expected = {
                "Int8": "on",
                "NetworkResolution": "half",
                "DeepReuse": "1:4",
                "Sharpener": "rcas",
                "Sharpness": "0.55",
                "WaveSize": "64",
            }
            self.assertEqual(written, expected)
            self.assertEqual(read_fsr_dropin_settings(target_dir), expected)

            doc = IniDocument.from_file(target_dir / "helixsr.ini")
            self.assertEqual(doc.get("Upscaling", "Int8"), "on")
            self.assertEqual(doc.get("Upscaling", "NetworkResolution"), "half")
            self.assertEqual(doc.get("Upscaling", "DeepReuse"), "1:4")
            self.assertEqual(doc.get("Sharpening", "Sharpener"), "rcas")
            self.assertEqual(doc.get("Sharpening", "Sharpness"), "0.55")
            self.assertEqual(doc.get("Compatibility", "WaveSize"), "64")


class TestScalerSettingsSpecifics(unittest.TestCase):
    """Tests for specific scaler settings, live model keys, FG defaults, and restart flags."""

    def test_scaler_settings_specific_rules(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            exe_dir = Path(tmp)
            opti_path = exe_dir / "OptiScaler.ini"
            opti_path.write_text(
                "[Upscalers]\nDx12Upscaler=auto\n[DLSS]\nHelixSR=false\n[DLSSG]\nOverrideInterpolationCount=3\n[FrameGen]\nFGInput=auto\nFGNvngxReplacement=auto\n[Menu]\nShowFps=false\n",
                encoding="utf-8",
            )

            # Custom upscaler names ("HLX FSR 4 Full") and DlssModel/HelixSRDlss are live-swappable
            updated, live_changes, restart_changed = write_scaler_settings(
                exe_dir,
                {
                    "FGEnabled": False,
                    "ShowFps": True,
                    "DisableOverlays": False,
                    "Dx12Upscaler": "HLX FSR 4 Full",
                    "DlssModel": "k",
                    "HelixSRDlss": True,
                },
            )
            self.assertTrue(restart_changed)
            self.assertEqual(live_changes["Dx12Upscaler"], "HLX FSR 4 Full")
            self.assertEqual(live_changes["DlssModel"], "k")
            self.assertEqual(live_changes["HelixSRDlss"], "true")
            self.assertEqual(updated["Dx12Upscaler"], "HLX FSR 4 Full")
            self.assertEqual(updated["DlssModel"], "k")
            self.assertEqual(updated["HelixSRDlss"], "true")
            self.assertEqual(updated["ShowFps"], "true")
            self.assertEqual(updated["FGDLSSGOverrideInterpolationCount"], "auto")

            # Enabling FGEnabled automatically wires nvngxfg + HelixSR-FG when auto
            updated_fg, live_fg, _ = write_scaler_settings(exe_dir, {"FGEnabled": True})
            self.assertEqual(live_fg["FGEnabled"], "true")
            self.assertEqual(updated_fg["FGInput"], "nvngxfg")
            self.assertEqual(updated_fg["FGNvngxReplacement"], "HelixSR-FG")


if __name__ == "__main__":
    unittest.main()
