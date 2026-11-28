# Changelog

All notable changes to **HelixSR-Decky** are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.1.0] - 2026-11-27

### Added
- **HelixSR Core Manager:** Stable `lonewolf0622/HelixSR` release checker, verified TLS CA bundle resolution (`ssl_utils.py`), `SHA256SUMS.txt` verification, Proton auto-discovery, background `helixsr-setup.sh` execution with progress events and cancellation, and persisted build option toggles.
- **Steam & Non-Steam Shortcut Discovery:** Fast cached library scanner (`list_steam_apps_fast`) and deep per-game inspector (`inspect_game_cached`) with Unreal/Unity executable ranking, upscaler detection (`DLSS`, `FSR 3.1`, `XeSS`, `FSR 2`), and anti-cheat warnings.
- **Game Patching (Methods `s`, `f`, `r`):** One-tap Method `s` (`HelixSR-Scaler`), Method `f` (`FSR 3.1` Drop-in), Method `r` (`Remove`), automatic `WINEDLLOVERRIDES` Steam launch option management, and **Copy Launch Options** clipboard helper.
- **Live QAM Scaler Bridge (`HelixSRDeckyBridge.asi`):** Cross-compiled Windows x64 ASI plugin verifying `OptiScaler.dll` v2.3.1 PE headers and `RenderMenu` callsite to apply upscaler, Frame Generation, DMFG, sharpness, and overlay toggle commands in real time, backed by comment-preserving round-trip INI sync.
- **QAM Persistence & Lifecycle:** `alwaysRender: true` with `useQuickAccessVisible()` polling guards, module-level + backend-persisted game selection (`set_selected_game`) with race-epoch protection, and focus-highlighted tab navigation.
- **Repository & AI Agent Support:** Full GPL-3.0 `LICENSE`, GitHub Actions CI & Release workflows, `scripts/verify_zip.py`, `decky.pyi`, `AGENTS.md`, `CLAUDE.md`, Copilot/Cursor rules, and `.agents/skills/` runbooks.
