# HelixSR-Decky

[![CI](https://github.com/ItsUhMeDario/HelixSR-Decky/actions/workflows/ci.yml/badge.svg)](https://github.com/ItsUhMeDario/HelixSR-Decky/actions/workflows/ci.yml)
[![License: GPL v3+](https://img.shields.io/badge/License-GPLv3%2B-blue.svg)](LICENSE)
[![Platform: SteamOS / Decky Loader](https://img.shields.io/badge/Platform-SteamOS%20%7C%20Decky%20Loader-1a9fff.svg)](#installation)

Decky Loader plugin to install, update, apply, and live-configure **HelixSR** and **HelixSR-Scaler** entirely from SteamOS Game Mode.

---

## Features

- **Core Management (Game Mode):** Check for stable [`lonewolf0622/HelixSR`](https://github.com/lonewolf0622/HelixSR) releases, download with verified TLS + `SHA256SUMS.txt` verification, auto-discover Proton (`Proton Experimental`, `Proton 9`, `Proton - Hotfix`, or `compatibilitytools.d`), and run `helixsr-setup.sh` with live stage progress and cancellation.
- **Fast Steam-Only Game Discovery:** Enumerates installed Steam library games (`libraryfolders.vdf`, `appmanifest_*.acf`) and Non-Steam shortcuts already registered in Steam (`userdata/*/config/shortcuts.vdf`) with two-tier disk caching, executable directory ranking (Unreal `*-Win64-Shipping.exe`, Unity `UnityPlayer.dll`), native upscaler detection (`DLSS`, `XeSS`, `FSR2`, `FSR3.1`), and anti-cheat warnings.
- **Per-Game Patching (Method `s` & Method `f`):**
  - **Method `s` (`HelixSR-Scaler`):** Installs HelixSR-Scaler via proxy DLL (`dxgi.dll`, `winmm.dll`, `version.dll`, `dbghelp.dll`), deploys `bin/HelixSRDeckyBridge.asi` into `plugins/`, enables `[Plugins] LoadAsiPlugins=true` in `OptiScaler.ini`, and merges `WINEDLLOVERRIDES="<proxy>=n,b" %command%` into Steam launch options (with a manual **Copy Launch Options** fallback).
  - **Method `f` (`FSR 3.1 Drop-in`):** Replaces native `amd_fidelityfx_*.dll` targets directly (with `.original.dll` backups) and manages `helixsr.ini`.
- **Real-Time QAM Scaler Settings:** Edit `OptiScaler.ini` and companion INIs (`HelixSR/helixsr.ini`, `hlx_fsr4.ini`, `HelixSR-FG/dlssg/helixsr.ini`) without losing comments, BOM, or formatting; apply Deck presets (`Deck Balanced`, `Deck Quality`, `Smooth FG`); and push live-safe settings or overlay toggles (`Insert`) to running games via `HelixSRDeckyBridge.asi`.

---

## Architecture

```mermaid
flowchart LR
  QAM["Decky QAM React UI (src/)"] <-->|Decky RPC & Events| PY["Python Backend (main.py + py_modules/helixsr_decky/)"]
  PY -->|GitHub Releases + SHA256 + Proton| CORE["HelixSR Core (helixsr-setup.sh / helixsr_bridge.py)"]
  PY -->|Read/Write Round-Trip INI| INI["OptiScaler.ini & Companion INIs"]
  PY -->|Command INI & State JSON| ASI["HelixSRDeckyBridge.asi (plugins/)"]
  ASI -->|Verified PE + RenderMenu Hook| SCALER["HelixSR-Scaler (OptiScaler.dll)"]
```

---

## Installation

### Option 1: Decky Developer Mode (URL or Zip)

1. Enable **Developer Mode** in Decky Loader Settings (`gear` icon -> **General** -> **Developer Mode**).
2. Either use **Developer** -> **Install Plugin from URL** with the latest release URL:
   ```text
   https://github.com/ItsUhMeDario/HelixSR-Decky/releases/latest/download/HelixSR-Decky.zip
   ```
   or copy `HelixSR-Decky.zip` to your Steam Deck and choose **Install Plugin from ZIP**.

### Option 2: Manual Installation

Extract `HelixSR-Decky.zip` so the `HelixSR/` directory sits at:

```text
~/homebrew/plugins/HelixSR/
```

Restart `plugin_loader` (or reboot Game Mode).

---

## Game Mode Workflow

1. **Install / Build Core:** Open the **HelixSR Core** tab in the Decky Quick Access Menu, verify Proton detection, choose optional flags (`Build Preset K`, `Skip FrameGen`, `Vulkan`, `Force Rebuild`), and select **Install / Build HelixSR**. Use **Update All Patched Games** after upgrading Core releases.
2. **Patch a Game:** Switch to the **Game** tab, select any Steam game or Non-Steam shortcut, confirm the detected executable folder, and apply **HelixSR Scaler (`s`)** or **FSR 3.1 Drop-in (`f`)**.
3. **Tune Settings Live:** Adjust upscaler backend (`Dx12Upscaler`, `FfxUpscalerIndex`, etc.), Frame Generation, or Sharpness from the QAM. When `HelixSRDeckyBridge.asi` is attached in-game, live-safe keys apply immediately; restart-required keys (`Int8`, `DeepReuse`, `WaveSize`, etc.) persist to INI for the next launch.

---

## Building & Testing from Source

### Prerequisites

- Python 3.11+ (tested on 3.12)
- Node.js 18+ and `npm`
- [Zig 0.13.0+](https://ziglang.org/) (`zig` in `PATH`, `ZIG=/path/to/zig`, or `/tmp/zig/zig`) if modifying `asi/src/*` (if `zig` is absent and `asi/src/*` is unchanged, `asi/build.sh` reuses the prebuilt `bin/HelixSRDeckyBridge.asi`)

### Commands

```bash
# Install frontend dependencies
npm ci

# Build both Windows x64 ASI bridge and frontend bundle
make

# Typecheck and bundle frontend only
npm run typecheck && npm run build

# Run Python unittest suite and Node regression tests
make test

# Build and verify release archive (HelixSR-Decky.zip)
make zip
```

---

## AI Coding Agent Support

This repository ships shared instructions and progressive-disclosure skills for AI coding assistants:

- **[AGENTS.md](AGENTS.md)** — Canonical architecture, Decky/TLS/ABI guardrails, and verification rules (Antigravity, Codex, and general agents).
- **[CLAUDE.md](CLAUDE.md)** — Claude Code entrypoint importing `AGENTS.md`.
- **[.github/copilot-instructions.md](.github/copilot-instructions.md)** — GitHub Copilot repository instructions.
- **[.cursor/rules/helixsr-decky.mdc](.cursor/rules/helixsr-decky.mdc)** — Cursor project rule.
- **[.agents/skills/](.agents/skills/)** — Task-specific skills (`build-verify-package`, `update-scaler-abi`, `add-decky-rpc-or-setting`).

---

## License & Credits

- Licensed under the **GNU General Public License v3.0 or later** ([LICENSE](LICENSE)).
- Upstream projects and inspiration:
  - [lonewolf0622/HelixSR](https://github.com/lonewolf0622/HelixSR)
  - [lonewolf0622/HelixSR-Scaler](https://github.com/lonewolf0622/HelixSR-Scaler)
  - [danielcamilo1/decky-optiscaler](https://github.com/danielcamilo1/decky-optiscaler)
