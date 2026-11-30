# Changelog

All notable changes to **HelixSR-Decky** are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.0.1] - 2026-11-29

### Fixed
- **QAM Dropdown Reopen Loop:** Added `GuardedDropdownItem` (`src/components/GuardedDropdownItem.tsx` + `src/utils/dropdownGuard.ts`) with a 400ms post-selection reopen lockout (`onMenuWillOpen` gate + capture-phase input guard) and held-`A` (`is_repeat`) suppression across all plugin dropdowns (`Upscaler Model`, `Sharpener`, `Game`, `Executable Folder`, `Proxy DLL`) without disabling controls or shifting gamepad focus.
- **Plugin Version Metadata:** Updated plugin version metadata (`package.json`, `package-lock.json`, `pyproject.toml`) to `1.0.1` so Decky Loader displays `1.0.1`.

## [1.0.0] - 2026-11-28

### Added
- **RE Engine REFramework Support:** Added verified PE32+ x86-64 `dinput8.dll` downloader, GitHub release integration, SHA-256 archive and file validation (`verify_pe_x64_dll`), and safe installation/removal (`install_reframework`, `remove_reframework`) via QAM and Python backend RPCs.
- **Dual-Callsite ASI Hook & OptiScaler/plugins/ Deployment:** Updated `HelixSRDeckyBridge.asi` to target dual `RenderMenu` callsites (`0x44726d` + `0x448971`), deployed ASI under `OptiScaler/plugins/` with automatic cleanup of legacy paths, and implemented buffered `Apply Changes` QAM settings UI.
- **RDR2, DX11 & Compatibility Profiles:** Added automatic `preferred_proxy_dll` default (`winmm.dll`) for Red Dead Redemption 2, DX11 upscaler profile pinning (`Dx11Upscaler=ffx_12`, `FGInput=nofg`), and PE x64 import detection boosting.
- **Launch Option & IPC Hardening:** Expanded Steam launch option parsing and repair (`extraEnvVars`, `SteamDeck=0`, DLL override syntax normalization), plus reliable live ACK polling (`wait_for_live_ack`).

### Changed
- **Upscaling-Focused QAM UI:** Streamlined QAM controls by removing Frame Generation game toggles, the `Smooth FG` preset, the `Show FPS Overlay` toggle, and the `Configure Steam Input` button.
- **Opt-In Frame Generation Builds:** Defaulted HelixSR Core builds to skip Frame Generation (`--no-fg`) with an opt-in `Build Frame Generation` toggle, and defaulted per-game patching to `fg_on=False`.

### Fixed
- **Live In-Game Model Switching:** Fixed `OptiScaler.dll` v2.3.1 `State::api` (`0x640`) and `scChanged` (`0x43b`) offsets in `HelixSRDeckyBridge.asi`, and verified live ACK confirmation in `update_game_settings`.
- **QAM Dropdown Behavior:** Fixed the upscaler model dropdown menu reopening on selection by keying on `dropdownSyncEpoch` and pausing live polling while a dropdown is open.
- **Steam Inspection & Process Checks:** Fixed PE32+ x64 Import Table parsing (offset `120` + bounded file seeking for `d3d12.dll`), `is_game_running_or_updating` (`steamapps/` ACF path + exact null-delimited `/proc` `SteamAppId` matching), `GAME_COMPAT_PROFILES` key lookup (`note`/`launch_env`, restoring RDR2 `SteamDeck=0`), and live recomputation of `unmanaged_proxy_warning` / `fsr_install_upscaler` on cached inspection.

## [0.1.0] - 2026-11-27

### Added
- **HelixSR Core Manager:** Stable `lonewolf0622/HelixSR` release checker, verified TLS CA bundle resolution (`ssl_utils.py`), `SHA256SUMS.txt` verification, Proton auto-discovery, background `helixsr-setup.sh` execution with progress events and cancellation, and persisted build option toggles.
- **Steam & Non-Steam Shortcut Discovery:** Fast cached library scanner (`list_steam_apps_fast`) and deep per-game inspector (`inspect_game_cached`) with Unreal/Unity executable ranking, upscaler detection (`DLSS`, `FSR 3.1`, `XeSS`, `FSR 2`), and anti-cheat warnings.
- **Game Patching (Methods `s`, `f`, `r`):** One-tap Method `s` (`HelixSR-Scaler`), Method `f` (`FSR 3.1` Drop-in), Method `r` (`Remove`), automatic `WINEDLLOVERRIDES` Steam launch option management, and **Copy Launch Options** clipboard helper.
- **Live QAM Scaler Bridge (`HelixSRDeckyBridge.asi`):** Cross-compiled Windows x64 ASI plugin verifying `OptiScaler.dll` v2.3.1 PE headers and `RenderMenu` callsite to apply upscaler, Frame Generation, DMFG, sharpness, and overlay toggle commands in real time, backed by comment-preserving round-trip INI sync.
- **QAM Persistence & Lifecycle:** `alwaysRender: true` with `useQuickAccessVisible()` polling guards, module-level + backend-persisted game selection (`set_selected_game`) with race-epoch protection, and focus-highlighted tab navigation.
- **Repository & AI Agent Support:** Full GPL-3.0 `LICENSE`, GitHub Actions CI & Release workflows, `scripts/verify_zip.py`, `decky.pyi`, `AGENTS.md`, `CLAUDE.md`, Copilot/Cursor rules, and `.agents/skills/` runbooks.
