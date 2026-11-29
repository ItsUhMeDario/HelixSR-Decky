"""Shared constants and presets for HelixSR-Decky."""

from __future__ import annotations

from typing import Any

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

ANTICHEAT_SIGNATURES_MAP: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("EasyAntiCheat", ("easyanticheat", "startprotectedgame", "eaclauncher")),
    ("BattlEye", ("battleye", "beservice", "beclient")),
    ("GameGuard", ("gameguard",)),
    ("XIGNCODE3", ("xigncode",)),
    ("EQU8", ("equ8",)),
    ("AntiCheatExpert", ("anticheatexpert", "acebase")),
    ("EAAntiCheat", ("eaanticheat", "eajavelin", "javelinanticheat", "eaac")),
    ("PunkBuster", ("pnkbstr", "punkbuster", "pbsvc")),
    ("Denuvo Anti-Cheat", ("denuvoanticheat",)),
    ("Vanguard", ("vanguard", "vgk")),
    ("FACEIT", ("faceit",)),
    ("NetEase Anti-Cheat", ("neacsafe", "neac")),
    ("mhyprot", ("mhyprot",)),
)

ANTICHEAT_SIGNATURES: tuple[str, ...] = tuple(
    name for name, _ in ANTICHEAT_SIGNATURES_MAP
)

RE_ENGINE_APP_IDS: dict[int, dict[str, Any]] = {
    3764200: {
        "name": "Resident Evil Requiem",
        "note": (
            "RE Engine game: REFramework (dinput8.dll) is required for HLX FSR 4 "
            "to prevent startup crashes."
        ),
    },
    2246340: {
        "name": "Monster Hunter Wilds",
        "note": (
            "RE Engine game: install REFramework (dinput8.dll) if HLX FSR 4 crashes "
            "at startup."
        ),
    },
    3357650: {
        "name": "PRAGMATA",
        "note": (
            "RE Engine (PRAGMATA): REFramework (dinput8.dll) is required for HLX FSR 4. "
            "Keep Frame Generation Off on Steam Deck to avoid severe flicker and "
            "Fatal D3D error 22."
        ),
    },
    2638890: {
        "name": "Onimusha: Way of the Sword",
        "note": (
            "RE Engine game: REFramework (dinput8.dll) may be required for HLX FSR 4."
        ),
    },
    2054970: {
        "name": "Dragon's Dogma 2",
        "note": (
            "RE Engine (Dragon's Dogma 2): REFramework (dinput8.dll) is required for "
            "HelixSR-Scaler and HLX FSR 4."
        ),
    },
    2050650: {"name": "Resident Evil 4"},
    1196590: {"name": "Resident Evil Village"},
    883710: {"name": "Resident Evil 2"},
    952060: {"name": "Resident Evil 3"},
    418370: {"name": "Resident Evil 7 Biohazard"},
    1364780: {"name": "Street Fighter 6"},
    1446780: {"name": "Monster Hunter Rise"},
    601150: {"name": "Devil May Cry 5"},
}

GAME_COMPAT_PROFILES: dict[int, dict[str, Any]] = {
    1174180: {
        "name": "Red Dead Redemption 2",
        "preferred_proxy_dll": "winmm.dll",
        "launch_env": ("SteamDeck=0",),
        "note": (
            "RDR2 requires winmm.dll proxy and SteamDeck=0 launch variable "
            "(select DX12 in-game)."
        ),
    },
    1593500: {
        "name": "God of War",
        "preferred_exe_rel": "gow.exe",
        "dx11_scaler_bridge": True,
        "note": (
            "DX11 game: uses HelixSR-Scaler FFX-on-DX12 bridge "
            "(Dx11Upscaler=ffx_12) with Frame Generation disabled."
        ),
    },
    1086940: {
        "name": "Baldur's Gate 3",
        "preferred_exe_rel": "bin/bg3_dx11.exe",
        "dx11_scaler_bridge": True,
        "note": (
            "Targets DirectX 11 executable (bin/bg3_dx11.exe) via HelixSR-Scaler "
            "FFX-on-DX12 bridge (Frame Generation disabled)."
        ),
    },
    292030: {
        "name": "The Witcher 3: Wild Hunt",
        "preferred_exe_rel": "bin/x64_dx12/witcher3.exe",
        "note": "Targets DirectX 12 executable (bin/x64_dx12/witcher3.exe).",
    },
}

LIVE_SETTING_KEYS: tuple[str, ...] = (
    "Dx12Upscaler",
    "Dx11Upscaler",
    "VulkanUpscaler",
    "FfxUpscalerIndex",
    "HelixSRDlss",
    "DlssModel",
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
    "OverlayMenu",
    "ShowFps",
    "FpsOverlayType",
    "DisableOverlays",
)

PRESETS: dict[str, dict[str, str | int]] = {
    "deck_balanced": {
        "Dx12Upscaler": "ffx",
        "Dx11Upscaler": "ffx_12",
        "VulkanUpscaler": "ffx_12",
        "FfxUpscalerIndex": 0,
        "DlssModel": "auto",
        "Int8": "auto",
        "DeepReuse": "1:2",
        "QuickFlow": "fast",
        "OverrideSharpness": "true",
        "Sharpness": "0.35",
        "FGEnabled": "false",
    },
    "deck_quality": {
        "Dx12Upscaler": "dlss",
        "Dx11Upscaler": "dlss_12",
        "VulkanUpscaler": "ffx_12",
        "HelixSRDlss": "true",
        "DlssModel": "e",
        "Int8": "auto",
        "DeepReuse": "exact",
        "OverrideSharpness": "true",
        "Sharpness": "0.25",
        "FGEnabled": "false",
    },
}
