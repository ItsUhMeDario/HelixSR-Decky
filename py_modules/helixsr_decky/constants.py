"""Shared constants and presets for HelixSR-Decky."""

from __future__ import annotations

GITHUB_RELEASES_LATEST_URL = (
    "https://api.github.com/repos/lonewolf0622/HelixSR/releases/latest"
)

SCALER_PROXY_NAMES: tuple[str, ...] = (
    "dxgi.dll",
    "winmm.dll",
    "version.dll",
    "dbghelp.dll",
    "d3d12.dll",
    "wininet.dll",
    "winhttp.dll",
)

FSR31_DLL_NAMES: tuple[str, ...] = (
    "amd_fidelityfx_upscaler_dx12.dll",
    "amd_fidelityfx_dx12.dll",
    "amd_fidelityfx_vk.dll",
)

ANTICHEAT_SIGNATURES: tuple[str, ...] = (
    "EasyAntiCheat",
    "BattlEye",
    "GameGuard",
    "XIGNCODE3",
    "EQU8",
    "AntiCheatExpert",
    "EAAntiCheat",
    "mhyprot",
)

LIVE_SETTING_KEYS: tuple[str, ...] = (
    "Dx12Upscaler",
    "Dx11Upscaler",
    "VulkanUpscaler",
    "FfxUpscalerIndex",
    "FfxFGIndex",
    "FGEnabled",
    "FGDLSSGOverrideInterpolationCount",
    "FGDLSSGOverrideForceDMFG",
    "FGDLSSGFramerateTargetDMFG",
    "FGDLSSGForceDMFG",
    "OverrideSharpness",
    "Sharpness",
    "PauseFGInMenu",
)

RESTART_SETTING_KEYS: tuple[str, ...] = (
    "Int8",
    "DeepReuse",
    "WaveSize",
    "QuickFlow",
    "VulkanComputeQueue",
    "FGInput",
    "FGNvngxReplacement",
    "LatencyPacing",
    "SceneChange",
    "MaxGeneratedFrames",
    "SpoofingDxgi",
    "SpoofingVulkan",
    "HelixSRDlss",
    "OverlayMenu",
    "ShowFps",
)

PRESETS: dict[str, dict[str, str | int]] = {
    "deck_balanced": {
        "Dx12Upscaler": "ffx",
        "FfxUpscalerIndex": 0,
        "Int8": "auto",
        "DeepReuse": "1:2",
        "QuickFlow": "fast",
        "OverrideSharpness": "true",
        "Sharpness": "0.35",
        "FGEnabled": "false",
    },
    "deck_quality": {
        "Dx12Upscaler": "dlss",
        "HelixSRDlss": "true",
        "Int8": "auto",
        "DeepReuse": "exact",
        "OverrideSharpness": "true",
        "Sharpness": "0.25",
        "FGEnabled": "false",
    },
    "smooth_fg": {
        "Dx12Upscaler": "ffx",
        "FfxUpscalerIndex": 0,
        "Int8": "auto",
        "DeepReuse": "1:2",
        "FGEnabled": "true",
        "FGInput": "nvngxfg",
        "FGNvngxReplacement": "HelixSR-FG",
        "FGDLSSGOverrideInterpolationCount": "2",
        "LatencyPacing": "on",
        "SceneChange": "on",
        "QuickFlow": "fast",
    },
}
