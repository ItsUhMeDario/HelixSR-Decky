"""Comment-preserving INI parser/writer and HelixSR settings mapper."""

from __future__ import annotations

import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .constants import LIVE_SETTING_KEYS, RESTART_SETTING_KEYS

_SECTION_RE = re.compile(r"^(\s*)\[([^\]]+)\](\s*)$")
_KV_RE = re.compile(r"^(\s*)([^=;#\r\n]+?)(\s*=\s*)(.*)$")

OPTISCALER_KEY_MAP: dict[str, tuple[str, str]] = {
    "Dx12Upscaler": ("Upscalers", "Dx12Upscaler"),
    "Dx11Upscaler": ("Upscalers", "Dx11Upscaler"),
    "VulkanUpscaler": ("Upscalers", "VulkanUpscaler"),
    "HelixSRDlss": ("DLSS", "HelixSR"),
    "FfxUpscalerIndex": ("FSR", "UpscalerIndex"),
    "FfxFGIndex": ("FSR", "FGIndex"),
    "DlssModel": ("HelixSR", "DlssModel"),
    "Int8": ("HelixSR", "Int8"),
    "DeepReuse": ("HelixSR", "DeepReuse"),
    "PauseFGInMenu": ("HelixSR", "PauseFGInMenu"),
    "WaveSize": ("HelixSR", "WaveSize"),
    "QuickFlow": ("HelixSR", "QuickFlow"),
    "VulkanComputeQueue": ("HelixSR", "VulkanComputeQueue"),
    "FGEnabled": ("FrameGen", "Enabled"),
    "FGInput": ("FrameGen", "FGInput"),
    "FGNvngxReplacement": ("FrameGen", "FGNvngxReplacement"),
    "FGDLSSGOverrideInterpolationCount": ("DLSSG", "OverrideInterpolationCount"),
    "FGDLSSGOverrideForceDMFG": ("DLSSG", "OverrideForceDMFG"),
    "FGDLSSGForceDMFG": ("DLSSG", "ForceDMFG"),
    "FGDLSSGFramerateTargetDMFG": ("DLSSG", "FramerateTargetDMFG"),
    "OverrideSharpness": ("Sharpness", "OverrideSharpness"),
    "Sharpness": ("Sharpness", "Sharpness"),
    "SpoofingDxgi": ("Spoofing", "Dxgi"),
    "SpoofingVulkan": ("Spoofing", "Vulkan"),
    "OverlayMenu": ("Menu", "OverlayMenu"),
    "ShowFps": ("Menu", "ShowFps"),
    "FpsOverlayType": ("Menu", "FpsOverlayType"),
    "DisableOverlays": ("Hotfix", "DisableOverlays"),
    "LoadAsiPlugins": ("Plugins", "LoadAsiPlugins"),
}

HELIXSR_SECONDARY_REL = Path("HelixSR") / "helixsr.ini"
HLX_FSR4_SECONDARY_REL = (
    Path("OptiScaler") / "custom" / "HLX FSR 4 Full" / "ffx" / "hlx_fsr4.ini"
)
HELIXSR_FG_SECONDARY_REL = (
    Path("OptiScaler") / "custom" / "HelixSR-FG" / "dlssg" / "helixsr.ini"
)

HELIXSR_SECONDARY_MAP: dict[str, str] = {
    "Int8": "Upscaling",
    "DeepReuse": "Upscaling",
    "WaveSize": "Compatibility",
}

HLX_FSR4_KEYS: dict[str, str] = {
    "DeepReuse": "HLX",
}

HELIXSR_FG_KEYS: dict[str, str] = {
    "MaxGeneratedFrames": "DlssFrameGeneration",
    "SceneChange": "DlssFrameGeneration",
    "LatencyPacing": "DlssFrameGeneration",
}

FSR_DROPIN_KEY_MAP: dict[str, tuple[str, str]] = {
    "Int8": ("Upscaling", "Int8"),
    "NetworkResolution": ("Upscaling", "NetworkResolution"),
    "DeepReuse": ("Upscaling", "DeepReuse"),
    "Sharpener": ("Sharpening", "Sharpener"),
    "Sharpness": ("Sharpening", "Sharpness"),
    "WaveSize": ("Compatibility", "WaveSize"),
}


def _format_ini_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=str(path.parent),
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


@dataclass
class _IniLine:
    raw: str
    kind: str  # "section", "kv", "comment", "blank", "other"
    section: str | None = None
    key: str | None = None
    leading: str = ""
    sep: str = "="
    value: str = ""
    trailing: str = ""


class IniDocument:
    """Line-preserving INI document supporting comment/format retention and atomic saves."""

    def __init__(self, text: str = "") -> None:
        self._bom: str = "\ufeff" if text.startswith("\ufeff") else ""
        if self._bom:
            text = text[1:]
        self.line_ending: str = "\r\n" if "\r\n" in text else "\n"
        self.had_trailing_newline: bool = text.endswith(("\n", "\r\n"))
        self._lines: list[_IniLine] = []
        self._parse(text)

    @classmethod
    def from_file(cls, path: Path) -> IniDocument:
        """Load an IniDocument from disk, or return an empty document if missing."""
        if not path.is_file():
            return cls("")
        return cls(path.read_bytes().decode("utf-8", errors="replace"))

    def _parse(self, text: str) -> None:
        if not text:
            return
        normalized = text.replace("\r\n", "\n").replace("\r", "\n")
        raw_lines = normalized.split("\n")
        if raw_lines and raw_lines[-1] == "":
            raw_lines.pop()

        current_section: str | None = None
        for raw in raw_lines:
            stripped = raw.strip()
            if not stripped:
                self._lines.append(
                    _IniLine(raw=raw, kind="blank", section=current_section)
                )
                continue
            if stripped.startswith((";", "#")):
                self._lines.append(
                    _IniLine(raw=raw, kind="comment", section=current_section)
                )
                continue

            sec_match = _SECTION_RE.match(raw)
            if sec_match:
                current_section = sec_match.group(2).strip()
                self._lines.append(
                    _IniLine(
                        raw=raw,
                        kind="section",
                        section=current_section,
                        leading=sec_match.group(1),
                        trailing=sec_match.group(3),
                    )
                )
                continue

            kv_match = _KV_RE.match(raw)
            if kv_match:
                key_name = kv_match.group(2).strip()
                self._lines.append(
                    _IniLine(
                        raw=raw,
                        kind="kv",
                        section=current_section,
                        key=key_name,
                        leading=kv_match.group(1),
                        sep=kv_match.group(3),
                        value=kv_match.group(4).strip(),
                    )
                )
                continue

            self._lines.append(
                _IniLine(raw=raw, kind="other", section=current_section)
            )

    def get(
        self, section: str, key: str, default: str | None = None
    ) -> str | None:
        """Return the value for (section, key) using case-insensitive matching."""
        sec_low = section.lower()
        key_low = key.lower()
        for entry in self._lines:
            if (
                entry.kind == "kv"
                and entry.section is not None
                and entry.section.lower() == sec_low
                and entry.key is not None
                and entry.key.lower() == key_low
            ):
                return entry.value
        return default

    def find_section_for_key(self, key: str) -> str | None:
        """Find the first section containing an uncommented occurrence of key."""
        key_low = key.lower()
        for entry in self._lines:
            if (
                entry.kind == "kv"
                and entry.section is not None
                and entry.key is not None
                and entry.key.lower() == key_low
            ):
                return entry.section
        return None

    def set(self, section: str, key: str, value: Any) -> None:
        """Set (section, key) in-place if present, or insert/append cleanly."""
        val_str = _format_ini_value(value)
        sec_low = section.lower()
        key_low = key.lower()

        section_header_idx: int | None = None
        section_last_content_idx: int | None = None
        section_sep: str | None = None
        actual_section_name: str = section

        for idx, entry in enumerate(self._lines):
            if entry.kind == "section" and entry.section is not None:
                if entry.section.lower() == sec_low:
                    section_header_idx = idx
                    section_last_content_idx = idx
                    actual_section_name = entry.section
                elif section_header_idx is not None:
                    break
                continue

            if section_header_idx is not None:
                if entry.kind == "kv":
                    if section_sep is None:
                        section_sep = entry.sep
                    if entry.key is not None and entry.key.lower() == key_low:
                        entry.value = val_str
                        entry.raw = f"{entry.leading}{entry.key}{entry.sep}{val_str}"
                        return
                if entry.kind != "blank":
                    section_last_content_idx = idx

        sep_to_use = section_sep if section_sep is not None else "="

        if section_header_idx is not None and section_last_content_idx is not None:
            new_line = _IniLine(
                raw=f"{key}{sep_to_use}{val_str}",
                kind="kv",
                section=actual_section_name,
                key=key,
                leading="",
                sep=sep_to_use,
                value=val_str,
            )
            self._lines.insert(section_last_content_idx + 1, new_line)
            return

        if self._lines and self._lines[-1].kind != "blank":
            self._lines.append(_IniLine(raw="", kind="blank"))

        self._lines.append(
            _IniLine(raw=f"[{section}]", kind="section", section=section)
        )
        self._lines.append(
            _IniLine(
                raw=f"{key}{sep_to_use}{val_str}",
                kind="kv",
                section=section,
                key=key,
                leading="",
                sep=sep_to_use,
                value=val_str,
            )
        )

    def to_string(self) -> str:
        """Serialize the INI document back to text using the original line ending."""
        if not self._lines:
            return self._bom
        body = self.line_ending.join(entry.raw for entry in self._lines)
        if self.had_trailing_newline or self._lines:
            return f"{self._bom}{body}{self.line_ending}"
        return f"{self._bom}{body}"

    def save(self, path: Path) -> None:
        """Atomically write the INI document to disk."""
        _atomic_write_text(path, self.to_string())


def _get_existing_or_default(
    doc: IniDocument, preferred_section: str, key: str
) -> str | None:
    found_section = doc.find_section_for_key(key)
    target_section = found_section if found_section is not None else preferred_section
    return doc.get(target_section, key)


def _set_existing_or_default(
    doc: IniDocument, preferred_section: str, key: str, value: Any
) -> None:
    found_section = doc.find_section_for_key(key)
    target_section = found_section if found_section is not None else preferred_section
    doc.set(target_section, key, value)


def read_scaler_settings(exe_dir: Path) -> dict[str, str]:
    """Read flat HelixSR Scaler settings from OptiScaler.ini and companion INIs."""
    settings: dict[str, str] = {}
    opti_path = exe_dir / "OptiScaler.ini"
    opti_doc = IniDocument.from_file(opti_path)

    if opti_path.is_file():
        for flat_key, (section, ini_key) in OPTISCALER_KEY_MAP.items():
            val = opti_doc.get(section, ini_key)
            if val is not None:
                settings[flat_key] = val

    helixsr_sec_path = exe_dir / HELIXSR_SECONDARY_REL
    if helixsr_sec_path.is_file():
        sec_doc = IniDocument.from_file(helixsr_sec_path)
        for flat_key, pref_section in HELIXSR_SECONDARY_MAP.items():
            if flat_key not in settings:
                val = _get_existing_or_default(sec_doc, pref_section, flat_key)
                if val is not None:
                    settings[flat_key] = val

    fg_sec_path = exe_dir / HELIXSR_FG_SECONDARY_REL
    if fg_sec_path.is_file():
        fg_doc = IniDocument.from_file(fg_sec_path)
        for flat_key, pref_section in HELIXSR_FG_KEYS.items():
            val = _get_existing_or_default(fg_doc, pref_section, flat_key)
            if val is not None:
                settings[flat_key] = val

    return settings


def write_scaler_settings(
    exe_dir: Path, updates: dict[str, Any]
) -> tuple[dict[str, str], dict[str, str], bool]:
    """Apply flat Scaler settings updates across OptiScaler.ini and companion INIs.

    Returns (updated_settings, live_changes_dict, restart_required_changed).
    """
    previous = read_scaler_settings(exe_dir)
    live_keys_set = set(LIVE_SETTING_KEYS)
    restart_keys_set = set(RESTART_SETTING_KEYS)

    opti_path = exe_dir / "OptiScaler.ini"
    opti_doc = IniDocument.from_file(opti_path)
    opti_dirty = False

    helixsr_sec_path = exe_dir / HELIXSR_SECONDARY_REL
    helixsr_sec_doc = (
        IniDocument.from_file(helixsr_sec_path) if helixsr_sec_path.is_file() else None
    )
    helixsr_sec_dirty = False

    hlx_fsr4_path = exe_dir / HLX_FSR4_SECONDARY_REL
    hlx_fsr4_doc = (
        IniDocument.from_file(hlx_fsr4_path) if hlx_fsr4_path.is_file() else None
    )
    hlx_fsr4_dirty = False

    fg_sec_path = exe_dir / HELIXSR_FG_SECONDARY_REL
    fg_sec_doc = IniDocument.from_file(fg_sec_path) if fg_sec_path.is_file() else None
    fg_sec_dirty = False

    live_changes: dict[str, str] = {}
    restart_required_changed = False

    for key, raw_val in updates.items():
        if raw_val is None:
            continue
        val_str = _format_ini_value(raw_val)
        handled = False

        if key in OPTISCALER_KEY_MAP:
            section, ini_key = OPTISCALER_KEY_MAP[key]
            opti_doc.set(section, ini_key, val_str)
            opti_dirty = True
            handled = True

        if key in HELIXSR_SECONDARY_MAP and helixsr_sec_doc is not None:
            _set_existing_or_default(
                helixsr_sec_doc, HELIXSR_SECONDARY_MAP[key], key, val_str
            )
            helixsr_sec_dirty = True
            handled = True

        if key in HLX_FSR4_KEYS and hlx_fsr4_doc is not None:
            _set_existing_or_default(hlx_fsr4_doc, HLX_FSR4_KEYS[key], key, val_str)
            hlx_fsr4_dirty = True
            handled = True

        if key in HELIXSR_FG_KEYS:
            if fg_sec_doc is not None:
                _set_existing_or_default(fg_sec_doc, HELIXSR_FG_KEYS[key], key, val_str)
                fg_sec_dirty = True
            handled = True

        if not handled:
            continue

        if previous.get(key) != val_str:
            if key in live_keys_set:
                live_changes[key] = val_str
            if key in restart_keys_set:
                restart_required_changed = True

    if (
        "FGEnabled" in updates
        and _format_ini_value(updates["FGEnabled"]).strip().lower()
        in ("true", "1", "on", "yes")
    ):
        if "FGInput" not in updates:
            cur_fg_input = (opti_doc.get("FrameGen", "FGInput") or "").strip().lower()
            if not cur_fg_input or cur_fg_input in ("auto", "nofg"):
                opti_doc.set("FrameGen", "FGInput", "nvngxfg")
                opti_dirty = True
                if previous.get("FGInput") != "nvngxfg":
                    restart_required_changed = True
        if "FGNvngxReplacement" not in updates:
            cur_rep = (
                (opti_doc.get("FrameGen", "FGNvngxReplacement") or "").strip().lower()
            )
            if not cur_rep or cur_rep == "auto":
                opti_doc.set("FrameGen", "FGNvngxReplacement", "HelixSR-FG")
                opti_dirty = True
                if previous.get("FGNvngxReplacement") != "HelixSR-FG":
                    restart_required_changed = True

    if (
        "FGEnabled" in updates
        and _format_ini_value(updates["FGEnabled"]).strip().lower()
        in ("false", "0", "off", "no")
        and "FGDLSSGOverrideInterpolationCount" not in updates
    ):
        opti_doc.set("DLSSG", "OverrideInterpolationCount", "auto")
        opti_dirty = True

    if (
        "ShowFps" in updates
        and _format_ini_value(updates["ShowFps"]).strip().lower()
        in ("true", "1", "on", "yes")
        and "FpsOverlayType" not in updates
        and opti_doc.get("Menu", "FpsOverlayType") is None
    ):
        opti_doc.set("Menu", "FpsOverlayType", "1")
        opti_dirty = True

    if opti_dirty:
        opti_doc.save(opti_path)
    if helixsr_sec_dirty and helixsr_sec_doc is not None:
        helixsr_sec_doc.save(helixsr_sec_path)
    if hlx_fsr4_dirty and hlx_fsr4_doc is not None:
        hlx_fsr4_doc.save(hlx_fsr4_path)
    if fg_sec_dirty and fg_sec_doc is not None:
        fg_sec_doc.save(fg_sec_path)

    updated = read_scaler_settings(exe_dir)
    return updated, live_changes, restart_required_changed


def read_fsr_dropin_settings(target_dir: Path) -> dict[str, str]:
    """Read standalone FSR 3.1 drop-in settings from target_dir/helixsr.ini."""
    ini_path = target_dir / "helixsr.ini"
    if not ini_path.is_file():
        return {}
    doc = IniDocument.from_file(ini_path)
    result: dict[str, str] = {}
    for flat_key, (section, ini_key) in FSR_DROPIN_KEY_MAP.items():
        val = doc.get(section, ini_key)
        if val is not None:
            result[flat_key] = val
    return result


def write_fsr_dropin_settings(
    target_dir: Path, updates: dict[str, Any]
) -> dict[str, str]:
    """Write standalone FSR 3.1 drop-in settings to target_dir/helixsr.ini."""
    ini_path = target_dir / "helixsr.ini"
    doc = IniDocument.from_file(ini_path)
    dirty = False

    for key, raw_val in updates.items():
        if raw_val is None or key not in FSR_DROPIN_KEY_MAP:
            continue
        section, ini_key = FSR_DROPIN_KEY_MAP[key]
        doc.set(section, ini_key, _format_ini_value(raw_val))
        dirty = True

    if dirty:
        doc.save(ini_path)

    return read_fsr_dropin_settings(target_dir)
